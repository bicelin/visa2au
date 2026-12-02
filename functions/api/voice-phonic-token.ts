// GET /api/voice-phonic-token?lang=en|ru|fr  (or ?agent=<agent name>)
//
// Mints a short-lived Phonic session token server-side so PHONIC_API_KEY never
// reaches the browser (a Phonic credential can use every project in its scope).
// The browser opens
//   wss://api.phonic.ai/v1/sts/ws?session_token=…
// and mints again for every call — tokens default to 300 s.
//
// NEVER pass `conversation_ids`: a token minted with them is scoped to OBSERVING
// those live calls, so the socket opens and no conversation ever starts.
//
// Env: PHONIC_API_KEY (required), PHONIC_AGENT (one agent serves en/ru/fr),
//      PHONIC_PROJECT (default "main"), VOICE_ASSISTANT_ENABLED.
//
// Response: { url, agent, project, provider:"phonic", lang, expires_in }
// Cached: no-store — the token is single-use and short-lived.

interface Env {
  PHONIC_API_KEY?: string;
  PHONIC_AGENT?: string;
  PHONIC_PROJECT?: string;
  VOICE_ASSISTANT_ENABLED?: string;
}

const json = (obj: unknown, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const onRequestGet: PagesFunction<Env> = async ({ request, env }) => {
  if (env.VOICE_ASSISTANT_ENABLED === "false") return json({ error: "disabled" }, 403);
  if (!env.PHONIC_API_KEY) return json({ error: "not configured" }, 503);

  const agent = env.PHONIC_AGENT;
  if (!agent) return json({ error: "no agent configured" }, 404);

  // An explicit ?agent= is honoured only when it IS the configured agent: the
  // credential can reach other agents in the workspace, so echoing an arbitrary
  // name would let a caller drive a different one.
  const requested = new URL(request.url).searchParams.get("agent");
  if (requested && requested !== agent) {
    return json({ error: "unknown agent" }, 404);
  }

  const project = env.PHONIC_PROJECT || "main";
  const ttl = 300; // the socket mints again per call; 60–3600 is the API's range

  try {
    const r = await fetch("https://api.phonic.ai/v1/auth/session_token", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.PHONIC_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ttl_seconds: ttl }),
    });
    if (!r.ok) {
      // Name the reason (credential/plan) without leaking the key.
      const detail = await r.text();
      return json({ error: "mint failed", status: r.status, detail: detail.slice(0, 300) }, 502);
    }
    const d = (await r.json()) as { session_token?: string; expires_at?: string };
    if (!d.session_token) return json({ error: "mint failed", detail: "no session_token" }, 502);

    return json({
      // The socket speaks the wire protocol directly, so hand it the whole URL.
      url: "wss://api.phonic.ai/v1/sts/ws?session_token=" + encodeURIComponent(d.session_token),
      agent,
      project,
      provider: "phonic",
      lang: (new URL(request.url).searchParams.get("lang") || "en").toLowerCase(),
      expires_in: ttl,
      expires_at: d.expires_at,
    });
  } catch {
    return json({ error: "mint failed" }, 502);
  }
};
