#!/usr/bin/env node
/* Headless probe for the Visa2AU Phonic lane — no microphone, no SDK.
 *
 *   node scripts/phonic-ws-probe.mjs ["question"] [--lang en|ru|fr]
 *
 * What it proves, in order:
 *   1. a session token can be minted from the API key (the same call
 *      /api/voice-phonic-token makes),
 *   2. the STS WebSocket accepts it and the `config` message for the agent,
 *   3. the agent speaks its opener (reply audio arrives),
 *   4. the agent HEARS synthesized speech sent as `audio_chunk` frames and
 *      transcribes it (input_text),
 *   5. the agent answers, and
 *   6. a `tool_call` for navigate_website is answered with `tool_call_output`.
 *
 * The question is synthesized locally with macOS `say` at 16 kHz mono PCM, so
 * the test needs no hardware. Audio is streamed only AFTER the greeting has
 * finished: audio sent while the opener plays is consumed by the interruption
 * path and never transcribed, which looks exactly like a broken mic path.
 */
import { execFileSync } from "node:child_process";
import { readFileSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const KEY = readFileSync(join(homedir(), ".hermes/secrets/phonic_api_key"), "utf8").trim();
const AGENT = process.env.PHONIC_AGENT || "starter-agent";
const PROJECT = process.env.PHONIC_PROJECT || "main";
const BASE = process.env.PHONIC_BASE_URL || "https://api.phonic.ai";

const args = process.argv.slice(2);
let lang = "en";
const li = args.indexOf("--lang");
if (li >= 0) { lang = args[li + 1] || "en"; args.splice(li, 2); }
const QUESTION = args[0] ||
  "Hi, I am calling about my partner visa. Can you open the partner visa page for me?";

const GREETING = {
  en: "Hi there! I'm the Visa2AU assistant. What can I do for you?",
  ru: "Здравствуйте! Я ассистент Visa2AU. Чем могу помочь?",
  fr: "Bonjour ! Je suis l'assistant Visa2AU. Comment puis-je vous aider ?"
}[lang] || "Hi there! I'm the Visa2AU assistant. What can I do for you?";

const SAY_VOICE = { en: "Daniel", ru: "Milena", fr: "Thomas" }[lang] || "Daniel";

function wavPcm(path) {
  const buf = readFileSync(path);
  if (buf.toString("ascii", 0, 4) !== "RIFF") throw new Error("not a RIFF file");
  let off = 12;
  while (off < buf.length - 8) {
    const id = buf.toString("ascii", off, off + 4);
    const size = buf.readUInt32LE(off + 4);
    if (id === "data") return buf.subarray(off + 8, Math.min(off + 8 + size, buf.length));
    off += 8 + size + (size % 2);
  }
  throw new Error("no data chunk");
}

function synth(text, out) {
  execFileSync("say", ["-v", SAY_VOICE, "-o", out, "--data-format=LEI16@16000", text], { stdio: "ignore" });
  return wavPcm(out);
}

const tmp = "/tmp/v2au-phonic-probe.wav";
const pcm = synth(QUESTION, tmp);
const FRAME = 320; // 20 ms at 16 kHz — the server rejects chunks over 40 ms
console.log(`synth: ${pcm.length} bytes (${(pcm.length / 32000).toFixed(2)}s), probe agent ${AGENT}/${PROJECT}, lang ${lang}`);

const mint = await fetch(`${BASE}/v1/auth/session_token`, {
  method: "POST",
  headers: { Authorization: `Bearer ${KEY}`, "Content-Type": "application/json" },
  body: JSON.stringify({ ttl_seconds: 600 }),
});
if (!mint.ok) {
  console.error(`mint failed: ${mint.status} ${(await mint.text()).slice(0, 200)}`);
  process.exit(1);
}
const { session_token } = await mint.json();
console.log(`mint: ok (${session_token.slice(0, 11)}…, ${String(session_token).length} chars)`);

const url = `wss://api.phonic.ai/v1/sts/ws?session_token=${encodeURIComponent(session_token)}`;
const ws = new WebSocket(url);
let ready = false, greeted = false, sentAudio = false, toolCalls = 0, replyBytes = 0;
let userText = "", assistantText = "", errors = [], closed = null;
let ticker = null, silenceUntil = 0, convId = null;

const done = (code) => {
  if (ticker) clearInterval(ticker);
  clearTimeout(guard);
  try { ws.close(1000); } catch {}
  setTimeout(() => {
    console.log("\n=== result ===");
    console.log(`  ready            ${ready}`);
    console.log(`  greeting audio   ${greeted ? "received" : "MISSING"}`);
    console.log(`  reply audio      ${replyBytes} bytes`);
    console.log(`  user transcript  ${userText ? JSON.stringify(userText) : "MISSING"}`);
    console.log(`  agent transcript ${assistantText ? JSON.stringify(assistantText.slice(0, 200)) : "(none)"}`);
    console.log(`  tool calls       ${toolCalls}`);
    console.log(`  conversation     ${convId || "(none)"}`);
    console.log(`  errors           ${errors.length ? errors.join(" | ") : "none"}`);
    console.log(`  close            ${closed || "(open)"}`);
    process.exit(code);
  }, 300);
};

const guard = setTimeout(() => { errors.push("timeout"); done(2); }, 75000);

ws.onopen = () => {
  console.log("ws: open, sending config");
  ws.send(JSON.stringify({
    type: "config",
    agent: AGENT,
    project: PROJECT,
    input_format: "pcm_16000",
    output_format: "pcm_24000",
    welcome_message: GREETING,
    generate_welcome_message: false,
    is_welcome_message_interruptible: true
  }));
};

function streamQuestion() {
  if (sentAudio) return;
  sentAudio = true;
  console.log("probe: streaming synthesized speech as audio_chunk frames");
  let off = 0;
  const silence = Buffer.alloc(FRAME * 2).toString("base64");
  ticker = setInterval(() => {
    if (!ready || ws.readyState !== 1) return;
    if (Date.now() < silenceUntil) {
      ws.send(JSON.stringify({ type: "audio_chunk", audio: silence }));
      return;
    }
    if (off >= pcm.length) {
      // ~2 s of trailing silence closes the turn; a stalled stream is closed
      // with 4506 after websocket_timeout_sec.
      silenceUntil = Date.now() + 2500;
      off = pcm.length + 1;
      return;
    }
    const frame = pcm.subarray(off, off + FRAME * 2);
    off += FRAME * 2;
    ws.send(JSON.stringify({ type: "audio_chunk", audio: frame.toString("base64") }));
  }, 20);
}

ws.onmessage = (ev) => {
  let m;
  try { m = JSON.parse(ev.data); } catch { return; }
  switch (m.type) {
    case "ready_to_start_conversation":
      ready = true;
      console.log("event: ready_to_start_conversation");
      break;
    case "conversation_created":
      convId = m.conversation_id || (m.conversation && m.conversation.id) || null;
      console.log(`event: conversation_created ${convId || ""}`);
      break;
    case "audio_chunk": {
      if (m.audio) replyBytes += Math.floor((m.audio.length * 3) / 4);
      if (m.text) assistantText += m.text;
      if (!greeted) {
        greeted = true;
        console.log("event: greeting audio arriving");
      }
      break;
    }
    case "assistant_started_speaking":
      console.log("event: assistant_started_speaking");
      break;
    case "assistant_finished_speaking":
      console.log("event: assistant_finished_speaking");
      // ~10 s after connect, once the opener has finished.
      if (ready && !sentAudio) setTimeout(streamQuestion, 800);
      break;
    case "user_started_speaking":
      console.log("event: user_started_speaking");
      break;
    case "input_text":
      userText = `${userText} ${m.text || ""}`.trim();
      console.log(`event: input_text ${JSON.stringify(m.text)}`);
      break;
    case "tool_call": {
      toolCalls += 1;
      console.log(`event: tool_call ${m.tool_name} ${JSON.stringify(m.parameters)}`);
      ws.send(JSON.stringify({
        type: "tool_call_output",
        tool_call_id: m.tool_call_id,
        output: { ok: true, path: (m.parameters || {}).path || "/", note: "probe: page opened" }
      }));
      break;
    }
    case "tool_call_output_processed":
      console.log("event: tool_call_output_processed");
      break;
    case "interrupted_response":
      console.log("event: interrupted_response");
      break;
    case "assistant_ended_conversation":
      console.log("event: assistant_ended_conversation");
      break;
    case "error":
      errors.push((m.error && m.error.message) || m.message || "error");
      console.log(`event: error ${errors[errors.length - 1]}`);
      done(3);
      break;
    case "warning":
      errors.push(`warning: ${m.message}`);
      console.log(`event: warning ${m.message}`);
      break;
    default:
      console.log(`event: ${m.type}`);
  }
  // Finish once the answer has arrived and the turn closed.
  if (userText && replyBytes > 0 && Date.now() > silenceUntil + 1500 && silenceUntil > 0) done(0);
};

ws.onclose = (e) => {
  closed = `${e.code} ${e.reason || ""}`.trim();
  console.log(`ws: closed ${closed}`);
  done(errors.length ? 4 : 0);
};
ws.onerror = (e) => {
  errors.push("ws error");
  console.log(`ws: error ${e && e.message ? e.message : ""}`);
};
