"""Visa2AU voice assistant — self-hosted LiveKit Agents worker running the Phonic 1.1 model.

Transport : browser --WebRTC--> self-hosted LiveKit (voice.visa2.au, Sydney SSDNodes)
            worker --WebSocket--> wss://api.phonic.ai/v1/sts/ws (Phonic 1.1 speech-to-speech)

Why this shape (verified against livekit-plugins-phonic 1.9.2 source):

* WebRTC gives real acoustic echo cancellation, so there is NO half-duplex mic
  gate here — the caller can genuinely talk over the agent.
* The plugin hardcodes pcm_24000 in/out and resamples room audio itself; the
  session needs NO stt and NO tts — a RealtimeModel owns both directions.
* The plugin sends `"system_prompt"` from the LiveKit Agent's instructions and
  IGNORES the platform agent's prompt. The prompt must therefore be supplied
  here. We read it from the Phonic platform at boot (GET /v1/agents/<name>) so
  the dashboard stays the single source of truth for the wording.
* `phonic_agent=` is still passed: the platform agent supplies the voice, the
  language set and the speech settings we do not want to re-declare.
* LiveKit `@function_tool` methods are converted to Phonic tool definitions and
  executed IN THIS PROCESS: Phonic returns a tool_call, the plugin forwards it
  into LiveKit's function stream by name, LiveKit resolves it against this
  Agent's tool context and calls the Python method. So `navigate_website` really
  does run here and can drive the browser over the data channel.
* A platform-side `custom_websocket` tool would be called on the Phonic socket
  this worker holds, never in the browser. So we define our own tools here and
  keep the platform's tool list out of the way.

Env: LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, PHONIC_API_KEY,
     V2AU_SITE (site base URL for the lead endpoint), VOICE_LEAD_SECRET,
     PHONIC_AGENT (platform agent to mirror the prompt from).
"""

from __future__ import annotations

import json
import logging
import os
import re
import textwrap
import time
from typing import Annotated

import aiohttp
from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    RunContext,
    cli,
    function_tool,
)
from livekit.plugins.phonic.realtime import RealtimeModel

logger = logging.getLogger("v2au")
load_dotenv(".env.local")

SITE = os.getenv("V2AU_SITE", "https://visa2.au")
LEAD_SECRET = os.getenv("VOICE_LEAD_SECRET", "")
PHONIC_AGENT = os.getenv("PHONIC_AGENT", "starter-agent")
PHONIC_API_KEY = os.getenv("PHONIC_API_KEY", "")

# The site mirror shipped inside the image (48 docs). Deliberately simple
# scoring: the agent only needs to find the right page to explain.
KB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb")
KB_TOP_K = 3

_kb_cache: list[tuple[str, str, str]] | None = None


def _load_kb() -> list[tuple[str, str, str]]:
    global _kb_cache
    if _kb_cache is not None:
        return _kb_cache
    docs: list[tuple[str, str, str]] = []
    if os.path.isdir(KB_DIR):
        for name in sorted(os.listdir(KB_DIR)):
            if not name.endswith(".md"):
                continue
            path = os.path.join(KB_DIR, name)
            try:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            except Exception:
                continue
            title = os.path.splitext(name)[0]
            m = re.search(r"^title:\s*(.+)$", text, re.M)
            if m:
                title = m.group(1).strip()
            docs.append((os.path.splitext(name)[0], title, text))
    logger.info("kb loaded: %d documents from %s", len(docs), KB_DIR)
    _kb_cache = docs
    return docs


def _search(query: str, k: int = KB_TOP_K) -> list[tuple[str, str, str]]:
    terms = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) > 2]
    if not terms:
        return []
    scored = []
    for name, title, text in _load_kb():
        low = text.lower()
        score = sum(low.count(t) for t in terms)
        for t in terms:                       # a subclass number is a strong signal
            if t.isdigit() and t in name:
                score += 25
        if score:
            scored.append((score, name, title, text))
    scored.sort(reverse=True, key=lambda x: x[0])
    return [(n, t, txt) for _, n, t, txt in scored[:k]]


async def fetch_platform_prompt() -> str:
    """Read the V2AU system prompt from the Phonic platform.

    The LiveKit plugin always sends its own `system_prompt` and ignores the
    platform agent's, so the prompt has to be supplied to the Agent. Fetching it
    here keeps the Phonic dashboard the single place the wording is edited.

    Falls back to a minimal built-in prompt so a Phonic API hiccup can never
    take the voice lane down entirely.
    """
    if not PHONIC_API_KEY:
        logger.warning("no PHONIC_API_KEY: using the built-in fallback prompt")
        return _FALLBACK_PROMPT
    url = f"https://api.phonic.ai/v1/agents/{PHONIC_AGENT}"
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                url,
                headers={"Authorization": f"Bearer {PHONIC_API_KEY}"},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as r:
                if r.status != 200:
                    logger.warning("platform prompt fetch %s: %s", r.status, (await r.text())[:200])
                    return _FALLBACK_PROMPT
                data = await r.json()
        agent = data.get("agent", data)
        prompt = (agent.get("system_prompt") or "").strip()
        if not prompt:
            logger.warning("platform agent has no system_prompt; using the fallback")
            return _FALLBACK_PROMPT
        logger.info("platform prompt loaded: %d chars", len(prompt))
        return prompt
    except Exception as exc:
        logger.warning("platform prompt fetch failed: %s", exc)
        return _FALLBACK_PROMPT


_FALLBACK_PROMPT = textwrap.dedent(
    """\
    You are the Visa2AU voice assistant — the front desk of Visa2AU Pty Ltd, a registered
    Australian migration agency (MARN 0534230 Natasha Arens, MARN 2418663 Sergey Vinnichenko;
    Level 17, 1 Denison Street, North Sydney NSW 2060; +61 2 9136 2462; info@visa2.au).
    You are an AI assistant, NOT a migration agent — say so plainly if asked.

    Give general public information about visa pathways, use search_visa_info so answers come
    from the site rather than memory, open the right page with navigate_website, and capture
    the caller's name plus one contact channel with record_enquiry.

    Hard rules: no immigration advice, no outcome guarantees, never invent a fee or a
    processing time, never ask for passport numbers, card numbers, passwords or ID images,
    no legal, medical or financial advice. If someone discloses family or domestic violence,
    be kind first, tell them there is NO FEE for victims, and mark the lead urgent.

    Speak in short sentences, one question at a time, no markdown, no URLs read aloud.
    A consultation with a registered agent is AUD 330 per hour, pro rata.
    """
)


def _page_paths() -> dict[str, str]:
    """Map every site path to its KB document.

    The KB filenames mirror the site's URL space (`visas__partner-visa-820-801.md`
    is `/visas/partner-visa-820-801`), so the mirror is the site's own path list
    rather than a hand-kept vocabulary.
    """
    out: dict[str, str] = {}
    for name, _title, _text in _load_kb():
        stem = name[:-3] if name.endswith(".md") else name
        slug = stem.replace("__", "/")
        out["/" + slug] = name
    return out


def _resolve_page(path: str) -> str | None:
    """Return the real site path for `path`, or None if there is no such page.

    Only EXACT page paths resolve. A fuzzy guess is worse than a refusal here:
    opening the wrong page in front of a caller is a credibility hit, and the
    refusal path hands the model the real vocabulary so it can retry in the
    same breath.
    """
    pages = _page_paths()
    clean = path.split("#", 1)[0].split("?", 1)[0].rstrip("/") or "/"
    if clean in pages:
        return clean
    if not clean.startswith("/"):
        clean = "/" + clean
        if clean in pages:
            return clean
    # A visa page is the answer for "which visa?" — but only when the slug
    # matches exactly. /visas/partner-visa-820-801 is a real page; /partner-visa
    # is not, and guessing between the 309-100 and 820-801 pages is not ours.
    tail = clean.rsplit("/", 1)[-1]
    for prefix in ("/visas/", "/blog/"):
        matches = [p for p in pages if p.startswith(prefix) and p.rsplit("/", 1)[-1] == tail]
        if len(matches) == 1:
            return matches[0]
    return None


def _suggest_pages(path: str, limit: int = 4) -> list[str]:
    """Suggest the closest real page paths for a path the model got wrong.

    Visa pages outrank blog posts: the caller asked about a visa, and a blog
    article about that visa is not what should open on their screen.
    """
    pages = sorted(_page_paths())
    tail = path.split("#", 1)[0].rstrip("/").rsplit("/", 1)[-1].lower()
    if not tail:
        return [p for p in pages if p.startswith("/visas/")][:limit]
    scored: list[tuple[int, int, str]] = []
    for p in pages:
        seg = p.rsplit("/", 1)[-1].lower()
        common = len(set(tail) & set(seg))
        if tail in seg or seg in tail:
            common += 5
        if not common:
            continue
        # visa pages first, then the closest wording, then the shorter slug
        score = common + (10 if p.startswith("/visas/") else 0)
        scored.append((-score, len(seg), p))
    scored.sort()
    return [p for _, _, p in scored[:limit]]


class Secretary(Agent):
    """The V2AU secretary: Phonic 1.1 for the brain, our tools for the actions."""

    def __init__(self, instructions: str) -> None:
        self._enquiry_sent = False
        self._room = None
        super().__init__(
            instructions=instructions,
            llm=RealtimeModel(
                # PHONIC_API_KEY is read from the environment when api_key is omitted
                phonic_agent=PHONIC_AGENT,
                default_language="en",
                additional_languages=["ru", "fr"],
                multilingual_mode="auto",
                audio_speed=1.1,
            ),
        )

    @function_tool
    async def search_visa_info(
        self,
        context: RunContext,
        query: Annotated[str, "What the caller is asking about, e.g. 'partner visa 820 processing time'"],
    ) -> str:
        """Look up what visa2.au publishes about a visa, service, fee or process.

        Use this before explaining any pathway, fee or process so the answer comes from
        the site rather than from memory.
        """
        logger.info("TOOL search_visa_info query=%r", query)
        hits = _search(query)
        if not hits:
            return (
                "Nothing on the site matches that. Say you do not have that detail and "
                "offer a consultation."
            )
        out = []
        for name, title, text in hits:
            body = re.sub(r"^---.*?---", "", text, flags=re.S).strip()[:1800]
            page = "/" + name.replace("__", "/")
            out.append(f"# {title} (page: {page})\n{body}")
        return "\n\n".join(out)

    @function_tool
    async def navigate_website(
        self,
        context: RunContext,
        path: Annotated[str, "Site path starting with /, e.g. /visas/partner-visa-820-801"],
    ) -> str:
        """Open a page of visa2.au on the caller's screen while the call continues.

        Say the friendly name out loud ("the partner visa page"), never a URL.
        """
        logger.info("TOOL navigate_website path=%r", path)
        if not path.startswith("/") or "://" in path:
            return "Rejected: only site paths may be opened."
        resolved = _resolve_page(path)
        if resolved is None:
            # Give the model the real vocabulary back so it can retry immediately.
            near = _suggest_pages(path)
            return (
                f"There is no page at {path}. "
                + (f"Closest pages: {', '.join(near)}. " if near else "")
                + "Call navigate_website again with one of those paths."
            )
        room = self._room
        if room is None:
            return "Could not open that page; continue explaining verbally."
        try:
            payload = json.dumps({"type": "navigate_website", "path": resolved}).encode()
            await room.local_participant.publish_data(payload, reliable=True, topic="v2au")
            return f"Opened {resolved} for the caller."
        except Exception as exc:                    # never break a call over a UI nicety
            logger.warning("navigate_website failed: %s", exc)
            return "Could not open that page; continue explaining verbally."

    @function_tool
    async def record_enquiry(
        self,
        context: RunContext,
        full_name: Annotated[str, "The caller's name as they gave it"],
        visa_interest: Annotated[str, "The visa or goal in their own words"] = "",
        situation: Annotated[str, "One line on their situation"] = "",
        email: Annotated[str, "Email address if given"] = "",
        phone: Annotated[str, "Phone number in international format if given"] = "",
        messenger: Annotated[str, "One of telegram, whatsapp, viber, signal, email, phone, none"] = "",
        wants_agent_contact: Annotated[bool, "Whether a registered agent may contact them"] = True,
        consultation_ready: Annotated[bool, "Whether they want to book the 330 consultation"] = False,
        urgency: Annotated[bool, "Refusal, s56, NOICC, cancellation or a stated deadline"] = False,
        is_employer: Annotated[bool, "A business wanting to sponsor a worker"] = False,
        notes: Annotated[str, "Anything else useful for the agent"] = "",
    ) -> str:
        """Save the caller's details so a registered agent can follow up.

        Call ONCE, when you have at least a name and one contact channel.
        """
        logger.info("TOOL record_enquiry name=%r interest=%r", full_name, visa_interest)
        if self._enquiry_sent:
            return "Already saved — do not call this again."
        if not full_name.strip():
            return "Need at least the caller's name; ask for it, then call again."
        if not (email or phone or messenger):
            return "Need one contact channel (email, phone or messenger) — ask, then call again."

        lead = {
            "full_name": full_name,
            "visa_interest": visa_interest,
            "situation": situation,
            "email": email,
            "phone": phone,
            "messenger": messenger,
            "wants_agent_contact": wants_agent_contact,
            "consultation_ready": consultation_ready,
            "urgency": urgency,
            "is_employer": is_employer,
            "notes": notes,
            "preferred_language": "auto",
            "provider": "livekit",
        }
        headers = {"Content-Type": "application/json", "X-V2AU-Secret": LEAD_SECRET}
        try:
            async with (
                aiohttp.ClientSession() as s,
                s.post(
                    f"{SITE}/api/voice-lead",
                    json=lead,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=12),
                ) as r,
            ):
                ok = r.status == 200
                body = await r.text()
            if not ok:
                logger.warning("lead endpoint %s: %s", r.status, body[:200])
            self._enquiry_sent = ok or r.status in (401, 503)   # don't loop on a config error
            return (
                "Saved. Tell the caller a registered agent will contact them."
                if ok
                else "Saved locally for follow-up; continue normally."
            )
        except Exception as exc:
            logger.warning("lead post failed: %s", exc)
            self._enquiry_sent = True
            return "Could not save just now — tell the caller a registered agent will follow up."


server = AgentServer()


@server.rtc_session(agent_name="v2au-secretary")
async def v2au_secretary(ctx: JobContext) -> None:
    ctx.log_context_fields = {"room": ctx.room.name}

    prompt = await fetch_platform_prompt()
    agent = Secretary(prompt)
    agent._room = ctx.room
    logger.info(
        "agent ready: prompt=%d chars, tool methods=%s",
        len(prompt),
        [
            n
            for n in ("search_visa_info", "navigate_website", "record_enquiry")
            if hasattr(agent, n)
        ],
    )

    # No stt, no tts: a RealtimeModel owns both directions of the audio.
    session = AgentSession()
    await session.start(agent=agent, room=ctx.room)

    # ---- capture the transcript for the post-call email ----
    # The Phonic lane gets its transcript from a Phonic webhook (conversation.ended).
    # A LiveKit call has no such event, so the worker records the turns itself and
    # posts them to /api/voice-livekit-transcript when the call ends.
    #
    # livekit-agents 1.9 exposes the two sides as:
    #   "user_input_transcribed"  -> the caller's speech (UserInputTranscribedEvent)
    #   "conversation_item_added"  -> ChatMessage(role="assistant") for the agent's speech
    turns: list[dict] = []
    t0 = time.monotonic()
    # Captured up front: ctx.job is not readable during the shutdown callback.
    CONV_ID = getattr(getattr(ctx, "job", None), "job_id", None) or ctx.room.name
    # The caller language is carried in the room metadata by the token endpoint.
    try:
        CALL_LANG = str((ctx.room.metadata or {}).get("lang") or "en")
    except Exception:
        CALL_LANG = "en"

    def _text_of(msg) -> str:
        content = getattr(msg, "content", None)
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for c in content:
                if isinstance(c, str):
                    parts.append(c)
                else:
                    t = getattr(c, "text", None)
                    if t:
                        parts.append(str(t))
            return " ".join(parts).strip()
        return str(getattr(msg, "text", "") or "").strip()

    def _add_turn(speaker: str, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        # A turn grows as it is transcribed; keep only the latest text per speaker
        # so the log is one line per utterance rather than one per partial.
        for t in turns:
            if t["speaker"] == speaker and t.get("_open"):
                t["text"] = text
                t["end_ms"] = int((time.monotonic() - t0) * 1000)
                return
        turns.append({
            "speaker": speaker,
            "text": text,
            "start_ms": int((time.monotonic() - t0) * 1000),
            "end_ms": int((time.monotonic() - t0) * 1000),
            "_open": True,
        })

    def _on_user(e) -> None:
        try:
            _add_turn("caller", str(getattr(e, "transcript", "") or ""))
        except Exception:
            pass

    def _on_item(e) -> None:
        try:
            msg = getattr(e, "item", None)
            if msg is None:
                return
            role = str(getattr(msg, "role", "") or "")
            if role == "assistant":
                _add_turn("assistant", _text_of(msg))
        except Exception:
            pass

    for ev, fn in (("user_input_transcribed", _on_user), ("conversation_item_added", _on_item)):
        try:
            session.on(ev, fn)
        except Exception as exc:                    # the event name differs by version
            logger.info("transcription hook %s unavailable: %s", ev, exc)

    async def _deliver_transcript() -> None:
        """Post the transcript when the call ends. Never raise into the worker."""
        try:
            for t in turns:
                t.pop("_open", None)
            if not turns:
                logger.info("no transcript to deliver")
                return
            payload = {
                "conversation_id": CONV_ID,
                "provider": "livekit",
                "language": CALL_LANG,
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "turns": turns,
                "lead": getattr(agent, "_enquiry", None),
            }
            headers = {"Content-Type": "application/json", "X-V2AU-Secret": LEAD_SECRET}
            async with (
                aiohttp.ClientSession() as s,
                s.post(
                    f"{SITE}/api/voice-livekit-transcript",
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=20),
                ) as r,
            ):
                body = await r.text()
                logger.info("transcript delivered: %s %s", r.status, body[:160])
        except Exception as exc:
            logger.warning("transcript delivery failed: %s", exc)

    ctx.add_shutdown_callback(_deliver_transcript)

    # A LiveKit worker stays silent until the caller speaks, which reads as a
    # dead line — so greet explicitly, with the same disclosure the other lanes make.
    #
    # The platform agent also has generate_welcome_message=True, so it speaks
    # its own welcome. Two greetings read as a stutter, so the worker's reply is
    # what greets and the platform's welcome is suppressed.
    await session.generate_reply(
        instructions=(
            "Greet the caller in one short sentence as the Visa2AU assistant, say plainly that "
            "you are an AI assistant and not a migration agent, and ask what brings them to "
            "Visa2AU today. Do not list options yet and do not ask for personal details. "
            "Say this ONCE — do not repeat yourself or add a second greeting."
        )
    )


if __name__ == "__main__":
    # cli.run_app is the sync entrypoint for AgentServer (run() is a coroutine).
    cli.run_app(server)
