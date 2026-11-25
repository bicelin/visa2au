#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Provision the Visa2AU Phonic lane: the `navigate_website` client tool and the
agent's pointer to /voice-assistant.

    python3 scripts/provision_phonic.py [--dry-run] [--only tool,agent,show]

Idempotent and stateful: reads/writes phonic_state.json, and every step is a
create-if-missing / patch-if-changed. The API key is read from
~/.hermes/secrets/phonic_api_key (mode 600) and is never printed — only its
length is reported.

Why this script exists: the reachable agent is edited through the REST API, so
the intent lives in the repo instead of in a dashboard click nobody can review.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_P = os.path.join(ROOT, "phonic_state.json")
KEY_P = os.path.expanduser("~/.hermes/secrets/phonic_api_key")
BASE = "https://api.phonic.ai"
AGENT_NAME = os.environ.get("PHONIC_AGENT", "starter-agent")
PROJECT = os.environ.get("PHONIC_PROJECT", "main")

TOOL_NAME = "navigate_website"
# `derek` — male, Moderate Australian Accent, language_proficiency en=4 ru=3 fr=3
# across 52 languages, so one voice carries all three site languages.
VOICE_ID = os.environ.get("PHONIC_VOICE", "derek")
TOOL = {
    "name": TOOL_NAME,
    "type": "custom_websocket",
    "execution_mode": "sync",
    "description": (
        "Open a page of the Visa2AU website in the caller's browser while the call "
        "stays connected. Use it when you describe a page and the caller should read "
        "it, or when they ask you to show them something. Say the friendly page name "
        "out loud first; never spell a URL. Paths are absolute and language-prefixed: "
        "/visas, /visas/partner-visa-820-801, /visas/skills-in-demand-482, "
        "/visas/parent-visa-103, /visas/parent-visa-870 (via /visas), /pricing, /team, "
        "/employers, /contact, /urgent-visa-help, /blog, /voice-assistant. "
        "For a Russian-speaking caller prefix /ru, French /fr "
        "(e.g. /ru/pricing, /fr/voice-assistant). Anchors are allowed "
        "(e.g. /visas#pathway-finder)."
    ),
    "parameters": [
        {
            "name": "path",
            "type": "string",
            "description": "Absolute site path to open, e.g. /ru/pricing or /visas#pathway-finder",
            "is_required": True,
        },
        {
            "name": "reason",
            "type": "string",
            "description": "Short note for logs: why this page helps the caller",
            "is_required": False,
        },
    ],
    "tool_call_output_timeout_ms": 15000,
    # The caller must HEAR what is about to change on their screen, and the page
    # has to be open before the agent talks about it.
    "require_speech_before_tool_call": True,
    "forbid_speech_after_tool_call": False,
    "allow_tool_chaining": True,
    "uninterruptible": False,
}

# Appended to the agent's system prompt. Kept as a marker-guarded block so
# re-running never duplicates it.
PROMPT_BLOCK = """

## The "how this assistant works" page

The site has a page that explains YOU: what you can and cannot do, the languages,
that calls are recorded as a transcript, and how the consultation works. In English
it is `/voice-assistant`, Russian `/ru/voice-assistant`, French
`/fr/voice-assistant`.

Open it with the `navigate_website` tool when a caller asks how this assistant
works, whether they are talking to a human or a recording, what happens to their
details, or what they should expect from the call. Say "the page about the voice
assistant" out loud — never a URL — then open it and let them read.
"""


def key() -> str:
    with open(KEY_P) as fh:
        return fh.read().strip()


def req(method: str, path: str, body=None, ok=(200, 201, 204)) -> "tuple[int, dict]":
    r = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + key(), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            txt = resp.read().decode()
            payload = json.loads(txt) if txt else {}
            return resp.status, payload if isinstance(payload, dict) else {"data": payload}
    except urllib.error.HTTPError as e:
        txt = e.read().decode()
        try:
            payload = json.loads(txt or "{}")
        except Exception:
            payload = {"raw": txt[:300]}
        return e.code, payload if isinstance(payload, dict) else {"data": payload}


def load_state():
    if os.path.isfile(STATE_P):
        with open(STATE_P) as fh:
            return json.load(fh)
    return {"schema": "v2au-phonic-state/1", "project": PROJECT, "agent": AGENT_NAME}


def save_state(state):
    tmp = STATE_P + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, STATE_P)


def find_agent():
    code, d = req("GET", "/v1/agents?project=" + PROJECT)
    assert code == 200, (code, d)
    for a in d.get("agents", []):
        if a.get("name") == AGENT_NAME:
            return a["id"]
    raise SystemExit("agent %r not found in project %r" % (AGENT_NAME, PROJECT))


def ensure_tool(state, dry):
    code, d = req("GET", "/v1/tools?project=" + PROJECT)
    assert code == 200, (code, d)
    existing = next((t for t in d.get("tools", []) if t.get("name") == TOOL_NAME), None)
    if existing:
        print("tool %s: exists (%s, %s)" % (TOOL_NAME, existing["id"], existing.get("type")))
        state["tool_id"] = existing["id"]
        return existing["id"]
    if dry:
        print("tool %s: WOULD CREATE" % TOOL_NAME)
        return None
    code, d = req("POST", "/v1/tools?project=" + PROJECT, TOOL)
    assert code in (200, 201), (code, d)
    tool = d.get("tool", d)
    print("tool %s: created (%s)" % (TOOL_NAME, tool.get("id")))
    state["tool_id"] = tool.get("id")
    return tool.get("id")


def ensure_agent(state, tool_id, dry):
    aid = find_agent()
    code, d = req("GET", "/v1/agents/" + aid)
    assert code == 200, (code, d)
    agent = d.get("agent", d)

    tools = list(agent.get("tools") or [])
    if TOOL_NAME not in tools:
        tools.append(TOOL_NAME)

    prompt = agent.get("system_prompt") or ""
    new_prompt = prompt if "## The \"how this assistant works\" page" in prompt else prompt.rstrip() + PROMPT_BLOCK

    patch = {}
    if tools != (agent.get("tools") or []):
        patch["tools"] = tools
    if new_prompt != prompt:
        patch["system_prompt"] = new_prompt
    # One fixed voice. A second id in `additional_voice_ids` is a voice SET: the
    # conversation gets a RANDOM member of it, so the caller hears a different
    # person on every call.
    if agent.get("voice_id") != VOICE_ID:
        patch["voice_id"] = VOICE_ID
    if agent.get("additional_voice_ids"):
        patch["additional_voice_ids"] = []

    if not patch:
        print("agent %s: already up to date (tools=%s)" % (AGENT_NAME, tools))
        state["agent_id"] = aid
        return aid
    if dry:
        print("agent %s: WOULD PATCH %s" % (AGENT_NAME, sorted(patch)))
        return aid

    code, d = req("PATCH", "/v1/agents/" + aid, patch)
    assert code in (200, 201), (code, d)
    print("agent %s: patched %s (%d -> %d prompt chars)"
          % (AGENT_NAME, sorted(patch), len(prompt), len(new_prompt)))
    state["agent_id"] = aid
    return aid


def show(state):
    aid = state.get("agent_id") or find_agent()
    code, d = req("GET", "/v1/agents/" + aid)
    assert code == 200, (code, d)
    a = d.get("agent", d)
    print("\n=== %s (%s) ===" % (a.get("name"), a.get("id")))
    for k in ("voice_id", "additional_voice_ids", "languages", "multilingual_mode",
              "default_language", "model", "phonic_model", "tools", "mcp_server_ids",
              "max_conversation_duration_sec", "websocket_timeout_sec",
              "is_disabled", "phone_numbers"):
        print("  %-28s %s" % (k, json.dumps(a.get(k))))
    print("  %-28s %d chars" % ("system_prompt", len(a.get("system_prompt") or "")))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="tool,agent,show")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    only = {s.strip() for s in a.only.split(",") if s.strip()}

    state = load_state()
    state["agent"] = AGENT_NAME
    state["project"] = PROJECT

    tool_id = state.get("tool_id")
    if "tool" in only:
        tool_id = ensure_tool(state, a.dry_run) or tool_id
    if "agent" in only:
        ensure_agent(state, tool_id, a.dry_run)
    if not a.dry_run:
        save_state(state)
    if "show" in only:
        show(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
