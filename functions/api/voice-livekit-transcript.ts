// POST /api/voice-livekit-transcript — the LiveKit lane's post-call delivery.
//
// Why this endpoint exists: the Phonic lane gets its transcript by a Phonic
// webhook (conversation.ended -> /api/voice-phonic-webhook). The LiveKit lane
// has no such event — the call is owned by a LiveKit worker, and Phonic never
// emits a webhook for it, so the transcript was archived nowhere and emailed
// to nobody. The worker therefore posts the transcript itself when the call
// ends, and this endpoint does what the Phonic webhook does for that lane:
// archive the transcript in R2 (VOICE_TRANSCRIPTS) and email it to the team.
//
// Auth: header X-V2AU-Secret must equal VOICE_LEAD_SECRET — the same secret the
// worker already uses for /api/voice-lead, so no new secret is introduced.
// The endpoint is not a public write surface: an unauthenticated caller gets
// 401 and cannot cause mail to be sent.
//
// Env: VOICE_LEAD_SECRET (required), VOICE_TRANSCRIPTS (R2), RESEND_API_KEY,
//      NOTIFY_TO / PHONIC_NOTIFY_TO (recipient), FROM_EMAIL (sender).

import { timingSafeStr } from "../lib/guard";

interface Env {
  VOICE_LEAD_SECRET?: string;
  VOICE_TRANSCRIPTS?: R2Bucket;
  RESEND_API_KEY?: string;
  NOTIFY_TO?: string;
  PHONIC_NOTIFY_TO?: string;
  FROM_EMAIL?: string;
}

const json = (obj: unknown, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

const MAX_TRANSCRIPT = 40000;

function esc(s: unknown): string {
  return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export const onRequestPost: PagesFunction<Env> = async ({ request, env }) => {
  const supplied = request.headers.get("X-V2AU-Secret") || "";
  if (!env.VOICE_LEAD_SECRET || !timingSafeStr(supplied, env.VOICE_LEAD_SECRET))
    return json({ error: "unauthorized" }, 401);

  let body: Record<string, unknown>;
  try {
    body = (await request.json()) as Record<string, unknown>;
  } catch {
    return json({ error: "bad json" }, 400);
  }

  const convId = String(body.conversation_id || body.call_id || "");
  if (!convId) return json({ error: "no conversation id" }, 400);

  // turns: [{ speaker: "caller"|"assistant", text, start_ms, end_ms }]
  const rawTurns = Array.isArray(body.turns) ? body.turns : [];
  const turns = rawTurns
    .map((t) => {
      const o = (t || {}) as Record<string, unknown>;
      const who = o.speaker === "assistant" ? "Assistant" : o.speaker === "caller" ? "Caller" : "—";
      const text = String(o.text ?? "").trim();
      return text ? { who, text, start_ms: Number(o.start_ms ?? 0), end_ms: Number(o.end_ms ?? 0) } : null;
    })
    .filter(Boolean) as Array<{ who: string; text: string; start_ms: number; end_ms: number }>;

  const transcript = turns
    .map((t) => `[${t.who}] ${t.text}`)
    .join("\n")
    .slice(0, MAX_TRANSCRIPT);

  const durMs = Number(body.duration_ms ?? 0);
  const duration = durMs > 0
    ? `${Math.floor(durMs / 60000)}m ${Math.round((durMs % 60000) / 1000)}s`
    : "—";
  const lang = String(body.language ?? "en");
  const provider = String(body.provider ?? "livekit");
  const lead = (body.lead ?? null) as Record<string, unknown> | null;

  const storedKey = `livekit/${new Date().toISOString().slice(0, 10)}/${convId}.json`;
  let archived = false;
  if (env.VOICE_TRANSCRIPTS) {
    try {
      await env.VOICE_TRANSCRIPTS.put(
        storedKey,
        JSON.stringify({
          schema: "v2au-voice-transcript/1",
          provider,
          conversation_id: convId,
          language: lang,
          duration_ms: durMs,
          turns,
          transcript,
          lead,
          at: new Date().toISOString(),
        }, null, 2),
        { httpMetadata: { contentType: "application/json" } },
      );
      archived = true;
    } catch {
      archived = false;                        // never block the email on storage
    }
  }

  const to = env.PHONIC_NOTIFY_TO || env.NOTIFY_TO || "sergey@visa2.au";
  const from = env.FROM_EMAIL || "noreply@visa2.au";
  const subject = `Voice call (LiveKit): ${convId.slice(0, 18)} — ${duration}`;

  const leadRows = lead
    ? Object.entries(lead)
        .filter(([, v]) => v !== null && v !== undefined && v !== "")
        .map(([k, v]) => `<tr><td style="font-weight:bold">${esc(k)}</td><td>${esc(v)}</td></tr>`)
        .join("")
    : "";

  const html = `<div style="font-family:system-ui,sans-serif;font-size:14px;line-height:1.5">
    <h2 style="margin:0 0 6px">Visa2AU voice call${lead?.full_name ? ` — ${esc(lead.full_name)}` : ""}</h2>
    <p style="margin:0 0 14px;color:#666">${esc(provider)} lane · ${esc(lang)} · ${esc(duration)}</p>
    ${leadRows ? `<table style="font-size:13px;border-collapse:collapse;margin-bottom:14px">${leadRows}</table>` : ""}
    <h3 style="margin:18px 0 6px">Transcript</h3>
    <pre style="font-family:ui-monospace,Menlo,monospace;font-size:12px;line-height:1.5;white-space:pre-wrap;background:#f6f7f9;padding:14px;border-radius:8px">${esc(transcript || "(no transcript captured)")}</pre>
    <p style="color:#888;font-size:12px;margin-top:20px">Sent by the Visa2AU LiveKit voice lane.
    ${archived ? `Archived at ${esc(storedKey)}.` : ""}</p>
  </div>`;

  let emailed = false;
  let emailStatus = 0;
  if (env.RESEND_API_KEY) {
    try {
      const r = await fetch("https://api.resend.com/emails", {
        method: "POST",
        headers: {
          Authorization: `Bearer ${env.RESEND_API_KEY}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          from: `Visa2AU Website <${from}>`,
          to: [to],
          subject,
          html,
        }),
      });
      emailed = r.ok;
      emailStatus = r.status;
      if (!r.ok) {
        return json({
          ok: false,
          conversation_id: convId,
          emailed: false,
          email_status: r.status,
          detail: (await r.text()).slice(0, 200),
          transcript_stored: archived ? storedKey : "",
        }, 502);
      }
    } catch {
      return json({ ok: false, conversation_id: convId, emailed: false, reason: "resend failed" }, 502);
    }
  }

  return json({
    ok: true,
    conversation_id: convId,
    emailed,
    email_to: to,
    email_status: emailStatus,
    transcript_stored: archived ? storedKey : "",
    turns: turns.length,
  });
};
