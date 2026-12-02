#!/usr/bin/env node
// Phonic lane probe — no microphone, no SDK. Proves the agent answers: config,
// ready, the opener audio, and (optionally) a spoken turn.
//
//   node scripts/phonic-ws-probe.mjs                 # connect + opener only
//   node scripts/phonic-ws-probe.mjs --say "hello"    # also stream a spoken turn
//
// The key is read from ~/.hermes/secrets/phonic_api_key and never printed.

import { readFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import { homedir } from 'node:os';

const KEY_FILE = `${homedir()}/.hermes/secrets/phonic_api_key`;
const API = 'https://api.phonic.ai';
const argSay = process.argv.includes('--say')
  ? process.argv[process.argv.indexOf('--say') + 1]
  : null;

const key = (await readFile(KEY_FILE, 'utf8')).trim();
const hdr = { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' };

const tok = await (await fetch(`${API}/v1/auth/session_token`, {
  method: 'POST', headers: hdr, body: JSON.stringify({ ttl_seconds: 300 }),
})).json();
if (!tok.session_token) {
  console.log(`  token FAILED: ${JSON.stringify(Object.keys(tok))}`);
  process.exit(1);
}

const agents = await (await fetch(`${API}/v1/agents`, { headers: hdr })).json();
const agent = (agents.agents || [])[0];
console.log(`  agent: ${agent.name} | languages ${agent.languages.join('/')} | cap ${agent.max_conversation_duration_sec}s`);

const t0 = Date.now();
const ms = () => String(Date.now() - t0).padStart(5);
const ws = new WebSocket(`wss://api.phonic.ai/v1/sts/ws?session_token=${encodeURIComponent(tok.session_token)}`);
let ready = false, greeting = false, text = '', bytes = 0, toolCalls = 0, closed = false, errors = [];

ws.onopen = () => {
  console.log(`  [${ms()}] open`);
  ws.send(JSON.stringify({
    type: 'config',
    agent: agent.name,
    project: 'main',
    input_format: 'pcm_16000',
    output_format: 'pcm_24000',
    generate_welcome_message: false,
    welcome_message: 'Hello, this is the Visa2AU assistant. How can I help?',
    is_welcome_message_interruptible: true,
  }));
};
ws.onmessage = (m) => {
  let ev; try { ev = JSON.parse(m.data); } catch { return; }
  const t = ev.type;
  if (t === 'ready_to_start_conversation') { ready = true; console.log(`  [${ms()}] ready`); }
  else if (t === 'conversation_created') console.log(`  [${ms()}] conversation ${ev.conversation_id || (ev.conversation||{}).id || ''}`);
  else if (t === 'audio_chunk') {
    bytes += (ev.audio || '').length;
    text += ev.text || '';
    if (!greeting && bytes > 0) { greeting = true; console.log(`  [${ms()}] first audio`); }
  } else if (t === 'assistant_started_speaking') console.log(`  [${ms()}] speaking`);
  else if (t === 'assistant_finished_speaking') console.log(`  [${ms()}] finished: ${JSON.stringify(text.trim().slice(0, 120))}`);
  else if (t === 'input_text') console.log(`  [${ms()}] heard: ${JSON.stringify(String(ev.text||'').slice(0, 90))}`);
  else if (t === 'tool_call') { toolCalls++; console.log(`  [${ms()}] tool ${ev.tool_name} ${JSON.stringify(ev.parameters||{}).slice(0,90)}`); }
  else if (t === 'error') { errors.push(ev); console.log(`  [${ms()}] error ${JSON.stringify(ev).slice(0, 140)}`); }
  else if (!['user_started_speaking','user_finished_speaking','assistant_chunk','ping'].includes(t)) console.log(`  [${ms()}] ${t}`);
};
ws.onclose = (e) => { closed = true; console.log(`  [${ms()}] CLOSE code=${e.code} reason=${JSON.stringify(e.reason||'')}`); };
ws.onerror = () => console.log(`  [${ms()}] socket error`);

// stream a spoken question as 20 ms frames, after the opener has finished
async function sayTurn(question) {
  const wav = '/tmp/phonic-probe.wav';
  execFileSync('/usr/bin/say', ['-v', 'Daniel', '-o', wav, '--data-format=LEI16@16000', question]);
  const raw = await readFile(wav);
  const pcm = raw.subarray(44);                       // strip the 44-byte RIFF header
  const FRAME = 320 * 2;                              // 320 samples = 20 ms @16 kHz
  for (let i = 0; i < pcm.length; i += FRAME) {
    const slice = pcm.subarray(i, i + FRAME);
    ws.send(JSON.stringify({ type: 'audio_chunk', audio: slice.toString('base64') }));
    await new Promise((r) => setTimeout(r, 20));
  }
  const silence = Buffer.alloc(FRAME).toString('base64');
  for (let i = 0; i < 100; i++) {                       // ~2 s of silence closes the turn
    ws.send(JSON.stringify({ type: 'audio_chunk', audio: silence }));
    await new Promise((r) => setTimeout(r, 20));
  }
}

const waitFor = async (pred, ms_) => { const s = Date.now(); while (!pred() && Date.now() - s < ms_) await new Promise(r => setTimeout(r, 50)); };
await waitFor(() => ready, 15000);
if (argSay && ready) {
  await waitFor(() => greeting, 20000);
  await new Promise((r) => setTimeout(r, 700));
  console.log(`  [${ms()}] streaming "${argSay}"`);
  await sayTurn(argSay);
  await waitFor(() => closed || text.length > 0, 25000);
}
await new Promise((r) => setTimeout(r, 1200));
console.log(`  ---- ready=${ready} greeting=${greeting} replyBytes=${bytes} toolCalls=${toolCalls} errors=${errors.length}`);
try { ws.close(1000); } catch {}
process.exit(0);
