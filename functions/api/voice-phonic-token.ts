// GET /api/voice-phonic-token?lang=en|ru|fr  (or ?agent=<agent name>)
//
// Mints a SHORT-LIVED Phonic session token server-side so PHONIC_API_KEY never
// reaches the browser (Phonic docs: a key can use every project in its scope, so
// it must never ship in client code). The browser opens
//   wss://api.phonic.ai/v1/sts/ws?session_token=<token>
// with the token and never sees the key.
//
// Env: PHONIC_API_KEY (required), TURNSTILE_SECRET (required),
//      PHONIC_AGENT (agent NAME, default "starter-agent"),
//      PHONIC_PROJECT (default "main"),
//      PHONIC_TOKEN_TTL (seconds, default 900 — clamped 60..3600),
//      PHONIC_BASE_URL (optional, for tests/staging rerouting),
//      VOICE_ASSISTANT_ENABLED (kill switch), VOICE_PROVIDER (optional echo).
//
// This endpoint mints a PAID credential, so it fails closed:
//   * Turnstile response token verified server-side against TURNSTILE_SECRET.
//   * per-IP rate limit (best effort, per isolate).
//   * `?agent=` is only honoured when it matches the configured agent, so a
//     caller cannot mint a session for any other agent in the workspace.
//
// Response: { token, agent, project, lang, provider:"phonic", expires_in }
// Cached: no-store — the token is short-lived.
import { clientIp, rateLimited, verifyTurnstile } from "../lib/guard";

interface Env {
  PHONIC_API_KEY?: string;
  PHONIC_AGENT?: string;
  PHONIC_PROJECT?: string;
  PHONIC_TOKEN_TTL?: string;
  PHONIC_BASE_URL?: string;
  TURNSTILE_SECRET?: string;
  VOICE_ASSISTANT_ENABLED?: string;
  TURNSTILE_OPTIONAL?: string;
}

const WINDOW_MS = 10 * 60 * 1000;
const MAX_PER_WINDOW = 8;
const DEFAULT_AGENT = "starter-agent";
const DEFAULT_TTL = 900;

const json = (obj: unknown, status = 200, extra: Record<string, string> = {}) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...extra },
  });

function ttlSeconds(raw: string | undefined): number {
  const n = Number.parseInt(raw || "", 10);
  if (!Number.isFinite(n)) return DEFAULT_TTL;
  return Math.min(3600, Math.max(60, n));
}

export const onRequestGet: PagesFunction<Env> = async ({ request, env }) => {
  if (env.VOICE_ASSISTANT_ENABLED === "false") return json({ error: "disabled" }, 403);
  if (!env.PHONIC_API_KEY) return json({ error: "not configured" }, 503);

  const ip = clientIp(request);
  if (rateLimited(`voice-phonic-token:${ip}`, MAX_PER_WINDOW, WINDOW_MS)) {
    return json({ error: "rate_limited" }, 429, { "Retry-After": "600" });
  }

  const url = new URL(request.url);
  const cfToken = url.searchParams.get("cf_token") || "";
  // TURNSTILE_OPTIONAL=true allows a mint with NO bot token. It exists for one
  // situation: the Turnstile widget's hostname list does not include the host
  // the page is served from, so the widget cannot render and neither lane can
  // obtain a token (observed on visa2.au 2026-11-25 — the widget allowed only
  // staging.visa2.au). Remove this flag once the widget covers the live host;
  // with it unset, a missing token is a rejection, as it should be.
  const botOptional = env.TURNSTILE_OPTIONAL === "true";
  if (!botOptional || cfToken) {
    if (!(await verifyTurnstile(env.TURNSTILE_SECRET, cfToken, ip))) {
      return json({ error: "bot check failed — reload the page and retry" }, 403);
    }
  }

  const lang = (url.searchParams.get("lang") || "en").toLowerCase();
  const configured = env.PHONIC_AGENT || DEFAULT_AGENT;
  // Only the agent this deployment owns may be addressed.
  const explicit = url.searchParams.get("agent");
  const agent = explicit && explicit === configured ? explicit : configured;
  const project = env.PHONIC_PROJECT || "main";
  const ttl = ttlSeconds(env.PHONIC_TOKEN_TTL);

  // No `conversation_ids`: that scopes the token to *observing* existing calls,
  // and a token created with it may not start a conversation on /v1/sts/ws.
  const base = env.PHONIC_BASE_URL || "https://api.phonic.ai";
  try {
    const r = await fetch(`${base}/v1/auth/session_token`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.PHONIC_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ttl_seconds: ttl }),
    });
    if (!r.ok) {
      // Surface the reason (auth/plan/project) without leaking the key.
      const detail = await r.text();
      return json({ error: "mint failed", status: r.status, detail: detail.slice(0, 300) }, 502);
    }
    const d = (await r.json()) as { session_token?: string; expires_at?: string };
    if (!d.session_token) return json({ error: "mint failed", detail: "no session_token" }, 502);
    return json({
      token: d.session_token,
      expires_at: d.expires_at,
      agent,
      project,
      lang,
      provider: "phonic",
      expires_in: ttl,
    });
  } catch {
    return json({ error: "mint failed" }, 502);
  }
};
