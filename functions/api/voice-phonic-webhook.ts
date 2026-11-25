// POST /api/voice-phonic-webhook — Phonic post-call report for the website agent.
//
// Phonic signs every delivery with Svix: `svix-id`, `svix-timestamp`,
// `svix-signature: v1,<base64 hmac> …`, HMAC-SHA256 over
// "<svix-id>.<svix-timestamp>.<raw body>" keyed by the `whsec_…` signing secret
// (base64 after the prefix). This endpoint fails CLOSED: no secret, no headers,
// a stale timestamp or a bad signature is a 400 and nothing is sent.
//
// Env: PHONIC_WEBHOOK_SECRET (required), RESEND_API_KEY (required),
//      PHONIC_NOTIFY_TO? / NOTIFY_TO? / FROM_EMAIL?, VOICE_TRANSCRIPTS? (R2).
//
// Events: conversation.ended (full conversation object incl. items and
// task_results) and conversation.transferred. conversation.analysis is a
// metrics-only event (latencies, interruptions) and is acked without an email.
//
// The email carries: when the call happened, how long, who called (from
// task_results: name/email/phone/visa/situation), the transcript with roles,
// and a link to the conversation in the Phonic dashboard. The normalized copy
// (schema v2au-voice-transcript/1, same as every other lane) is archived in R2.

interface Env {
  PHONIC_WEBHOOK_SECRET?: string;
  RESEND_API_KEY?: string;
  PHONIC_NOTIFY_TO?: string;
  NOTIFY_TO?: string;
  FROM_EMAIL?: string;
  VOICE_TRANSCRIPTS?: R2Bucket;
}

const DASHBOARD = "https://phonic.co/conversations";
const MAX_TRANSCRIPT = 12000;
const REPLAY_WINDOW_S = 300;

const json = (obj: unknown, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

function b64Bytes(s: string): Uint8Array {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function b64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000)
    bin += String.fromCharCode.apply(null, Array.from(bytes.subarray(i, i + 0x8000)));
  return btoa(bin);
}

/** Constant-time compare — a length leak is still a timing oracle. */
function same(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function verifySvix(secret: string, headers: Headers, raw: string): Promise<boolean> {
  const id = headers.get("svix-id") || "";
  const ts = headers.get("svix-timestamp") || "";
  const sig = headers.get("svix-signature") || "";
  if (!secret.startsWith("whsec_") || !id || !ts || !sig) return false;
  const secs = Number(ts);
  if (!Number.isFinite(secs) || Math.abs(Date.now() / 1000 - secs) > REPLAY_WINDOW_S) return false;
  const key = await crypto.subtle.importKey(
    "raw", b64Bytes(secret.slice("whsec_".length)),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = await crypto.subtle.sign(
    "HMAC", key, new TextEncoder().encode(`${id}.${ts}.${raw}`));
  const expected = b64(mac);
  return sig.split(" ").some((part) => {
    const [version, value] = part.split(",");
    return version === "v1" && !!value && same(value, expected);
  });
}

function esc(s: unknown): string {
  return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** task_results arrives as a name→value map (or an array of {name,value}). */
function collected(taskResults: unknown): Array<{ label: string; value: string }> {
  const out: Array<{ label: string; value: string }> = [];
  const push = (k: string, v: unknown) => {
    if (v === null || v === undefined || v === "" || typeof v === "object") return;
    if (v === false) return;
    out.push({ label: k, value: String(v) });
  };
  if (Array.isArray(taskResults)) {
    for (const t of taskResults as Array<Record<string, unknown>>) {
      push(String(t.name ?? t.label ?? "field"), t.value ?? t.result);
    }
  } else if (taskResults && typeof taskResults === "object") {
    for (const [k, v] of Object.entries(taskResults as Record<string, unknown>)) push(k, v);
  }
  return out;
}

function transcriptOf(conv: Record<string, unknown>): string {
  const post = typeof conv.post_call_transcript === "string" ? conv.post_call_transcript : "";
  if (post.trim()) return post.trim();
  const items = Array.isArray(conv.items) ? (conv.items as Array<Record<string, unknown>>) : [];
  return items
    .map((i) => {
      const who = i.role === "assistant" ? "Assistant" : i.role === "user" ? "Caller" : String(i.role ?? "?");
      const text = String(i.live_transcript ?? i.text ?? "").trim();
      return text ? `${who}: ${text}` : "";
    })
    .filter(Boolean)
    .join("\n");
}

export const onRequestPost: PagesFunction<Env> = async ({ request, env }) => {
  const raw = await request.text();
  if (!env.PHONIC_WEBHOOK_SECRET) return json({ error: "not configured" }, 503);
  if (!(await verifySvix(env.PHONIC_WEBHOOK_SECRET, request.headers, raw))) {
    return json({ error: "bad signature" }, 400);
  }

  let payload: Record<string, unknown>;
  try {
    payload = JSON.parse(raw) as Record<string, unknown>;
  } catch {
    return json({ error: "bad json" }, 400);
  }

  const eventType = String(payload.event_type ?? "");
  const data = (payload.data ?? {}) as Record<string, unknown>;
  const conv = (data.conversation ?? {}) as Record<string, unknown>;
  const convId = String(conv.id ?? "");

  // Metrics-only event: ack, nothing to report.
  if (eventType === "conversation.analysis") {
    return json({ ok: true, event: eventType, conversation_id: convId, reported: false });
  }
  if (!convId) return json({ ok: true, event: eventType, reported: false, reason: "no conversation" });

  const fields = collected(conv.task_results);
  const byLabel = (re: RegExp) => fields.find((f) => re.test(f.label))?.value || "";
  const caller = byLabel(/name/i) || "Web caller";
  const transcript = transcriptOf(conv).slice(0, MAX_TRANSCRIPT);
  const durMs = Number(conv.duration_ms ?? 0);
  const duration = durMs > 0
    ? `${Math.floor(durMs / 60000)}m ${Math.round((durMs % 60000) / 1000)}s` : "—";
  const startedAt = String(conv.started_at ?? "");

  // --- archive the normalized transcript (best effort, never blocks the email) ---
  let storedKey = "";
  try {
    if (env.VOICE_TRANSCRIPTS) {
      const day = (startedAt || new Date().toISOString()).slice(0, 10);
      const normalized = {
        schema: "v2au-voice-transcript/1",
        solution: "phonic",
        call_id: convId,
        agent: (conv.agent as Record<string, unknown> | undefined)?.name ?? null,
        project: (conv.project as Record<string, unknown> | undefined)?.name ?? null,
        language: conv.default_language ?? null,
        languages: conv.additional_languages ?? [],
        started_at: startedAt || null,
        ended_at: conv.ended_at ?? null,
        duration_ms: durMs || null,
        ended_by: conv.ended_by ?? null,
        collected: fields,
        transcript,
        audio_url: conv.audio_url ?? null,
        event_type: eventType
      };
      storedKey = `phonic/${day}/${convId}.json`;
      await env.VOICE_TRANSCRIPTS.put(storedKey, JSON.stringify(normalized, null, 2), {
        httpMetadata: { contentType: "application/json" },
        customMetadata: { solution: "phonic", schema: "v2au-voice-transcript/1" }
      });
      await env.VOICE_TRANSCRIPTS.put(`phonic/${day}/${convId}.raw.json`, raw, {
        httpMetadata: { contentType: "application/json" }
      });
    }
  } catch {
    storedKey = "";
  }

  // --- the email report -----------------------------------------------------
  const rows = fields.length
    ? `<h3 style="margin:18px 0 6px">Collected on the call</h3>
       <table cellpadding="6" style="border-collapse:collapse;font-size:14px">
       ${fields.map((f) => `<tr><td style="border:1px solid #ddd;padding:6px 10px;font-weight:bold">${esc(f.label)}</td><td style="border:1px solid #ddd;padding:6px 10px">${esc(f.value)}</td></tr>`).join("")}
       </table>`
    : "<p><i>No details were collected on this call.</i></p>";

  const html = `
    <div style="font-family:Arial,sans-serif;max-width:640px;margin:0 auto;color:#1a2333">
      <h2 style="color:#0a0f1c">Voice assistant — call report</h2>
      <p style="font-size:14px">The website voice assistant finished a conversation${
        eventType === "conversation.transferred" ? " and transferred the caller" : ""}.</p>
      <table cellpadding="6" style="border-collapse:collapse;font-size:14px">
        <tr><td style="font-weight:bold">Caller</td><td>${esc(caller)}</td></tr>
        <tr><td style="font-weight:bold">When</td><td>${esc(startedAt || "—")}</td></tr>
        <tr><td style="font-weight:bold">Duration</td><td>${esc(duration)}</td></tr>
        <tr><td style="font-weight:bold">Language</td><td>${esc(conv.default_language ?? "—")}</td></tr>
        <tr><td style="font-weight:bold">Conversation</td><td><a href="${DASHBOARD}/${encodeURIComponent(convId)}">${esc(convId)}</a></td></tr>
      </table>
      ${rows}
      <h3 style="margin:18px 0 6px">Transcript</h3>
      <pre style="font-family:ui-monospace,Menlo,monospace;font-size:12px;line-height:1.5;white-space:pre-wrap;background:#f6f7f9;padding:14px;border-radius:8px">${esc(transcript || "(no transcript captured)")}</pre>
      <p style="color:#888;font-size:12px;margin-top:20px">Sent by the Visa2AU Phonic webhook.
      ${storedKey ? `Archived at ${esc(storedKey)}.` : ""}</p>
    </div>`;

  const to = env.PHONIC_NOTIFY_TO || env.NOTIFY_TO || "sergey@visa2.au";
  const from = env.FROM_EMAIL || "noreply@visa2.au";
  const subject = `Voice call: ${caller} — ${eventType === "conversation.transferred" ? "transferred" : "ended"} (${duration})`;

  let emailed = false;
  try {
    if (env.RESEND_API_KEY) {
      const r = await fetch("https://api.resend.com/emails", {
        method: "POST",
        headers: {
          Authorization: `Bearer ${env.RESEND_API_KEY}`,
          "Content-Type": "application/json"
        },
        body: JSON.stringify({ from: `Visa2AU Website <${from}>`, to: [to], subject, html })
      });
      emailed = r.ok;
      if (!r.ok) {
        return json({
          ok: false, conversation_id: convId, emailed: false,
          email_status: r.status, detail: (await r.text()).slice(0, 200),
          transcript_stored: storedKey
        }, 502);
      }
    }
  } catch {
    return json({ ok: false, conversation_id: convId, emailed: false, reason: "resend failed" }, 502);
  }

  return json({
    ok: true, event: eventType, conversation_id: convId, caller,
    emailed, email_to: to, transcript_stored: storedKey
  });
};

/** Phonic sends a HEAD/GET probe from the dashboard when the webhook is saved. */
export const onRequestGet: PagesFunction<Env> = async () =>
  json({ ok: true, endpoint: "voice-phonic-webhook" });
