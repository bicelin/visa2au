// GET /api/_envprobe — TEMPORARY diagnostic. Lists the ENV VAR NAMES the
// Pages Functions runtime can see (never the values) and whether the voice
// lane's expected variables are present. Delete once the lane is wired.
export const onRequestGet: PagesFunction<Record<string, string>> = ({ env }) => {
  const names = Object.keys(env).sort();
  const expected = [
    "VOICE_PROVIDER",
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "LIVEKIT_AGENT_NAME",
    "TURNSTILE_SECRET",
    "TURNSTILE_OPTIONAL",
    "PHONIC_API_KEY",
    "PHONIC_AGENT",
  ];
  const present = {};
  for (const n of expected) {
    const v = (env as Record<string, string>)[n];
    present[n] = v === undefined ? "absent" : v === "" ? "empty" : "set";
  }
  return new Response(
    JSON.stringify({ env_names: names, present, commit: env.CF_PAGES_COMMIT_SHA || null }, null, 1),
    { headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } },
  );
};
