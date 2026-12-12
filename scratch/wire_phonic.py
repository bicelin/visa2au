#!/usr/bin/env python3
"""Flip the site to the phonic lane and wire its post-call webhook. Names only in output.

    python3 scratch/wire_phonic.py [--dry-run]

1. POST /v1/webhooks  -> conversation.ended + conversation.transferred
2. GET  /v1/webhooks/{id}/secret -> the svix signing secret
3. PATCH the Pages project env: VOICE_PROVIDER=phonic, PHONIC_AGENT, PHONIC_WEBHOOK_SECRET
   (key-level only — never echo the whole env_vars map back, values come back redacted)
"""
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

HOME = pathlib.Path(os.path.expanduser("~"))
PH = (HOME / ".hermes/secrets/phonic_api_key").read_text().strip()
CF = (HOME / ".hermes/secrets/cloudflare_pages_api_token").read_text().strip()
ZJ = json.loads((HOME / ".hermes/secrets/cloudflare_api_token").read_text().strip())
WEBHOOK_URL = "https://visa2.au/api/voice-phonic-webhook"
NOTIFY = "sergey@visa2.au"
DRY = "--dry-run" in sys.argv


def call(base, path, token, method="GET", body=None):
    r = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            txt = resp.read().decode()
            return resp.status, (json.loads(txt) if txt else {})
    except urllib.error.HTTPError as e:
        txt = e.read().decode()
        try:
            return e.code, json.loads(txt or "{}")
        except Exception:
            return e.code, {"raw": txt[:300]}


PHB = "https://api.phonic.ai"
CFB = "https://api.cloudflare.com/client/v4"

# ---- 1. the webhook -------------------------------------------------------
code, hooks = call(PHB, "/v1/webhooks", PH)
print("webhooks:", code, [h.get("endpoint_url") for h in (hooks.get("webhooks") or [])])
existing = next((h for h in (hooks.get("webhooks") or [])
                 if h.get("endpoint_url") == WEBHOOK_URL), None)
if existing and "--recreate" in sys.argv:
    code, d = call(PHB, f"/v1/webhooks/{existing.get('id')}", PH, "DELETE")
    print("webhook: deleted old", existing.get("id"), code)
    existing = None
if existing:
    hook = existing
    print("webhook: exists", hook.get("id"))
else:
    body = {"endpoint_url": WEBHOOK_URL,
            "project_ids": ["proj_abf6b867-8e00-4c87-a7e2-8e8251b3dfa1"],
            "events": ["conversation.ended", "conversation.transferred"]}
    code, d = call(PHB, "/v1/webhooks", PH, "POST", body)
    if code not in (200, 201):
        print("create failed:", code, json.dumps(d)[:400])
    hook = d.get("webhook") or d
    print("webhook: created", hook.get("id"))

hid = hook.get("id")
code, d = call(PHB, f"/v1/webhooks/{hid}/secret", PH)
sec = d.get("signing_secret") or d.get("secret")
print("secret:", code, "present" if sec else "MISSING",
      (len(sec) if sec else 0), "chars", "fp", (__import__("hashlib").sha256(sec.encode()).hexdigest()[:8] if sec else ""))

# ---- 3. Pages env --------------------------------------------------------
code, z = call(CFB, "/zones/" + ZJ["zone_id"], CF)
acct = (z.get("result") or {}).get("account", {}).get("id")
code, p = call(CFB, f"/accounts/{acct}/pages/projects/astra-staging", CF)
proj = p.get("result") or {}
for envname in ("production", "preview"):
    dep = (proj.get("deployment_configs") or {}).get(envname) or {}
    ks = sorted((dep.get("env_vars") or {}).keys())
    print(f"{envname}: {len(ks)} keys; voice={[k for k in ks if 'VOICE' in k or 'PHONIC' in k]}")

if DRY:
    sys.exit(0)

body = {"deployment_configs": {}}
for envname in ("production", "preview"):
    body["deployment_configs"][envname] = {"env_vars": {
        "VOICE_PROVIDER": {"type": "plain_text", "value": "phonic"},
        "PHONIC_AGENT": {"type": "plain_text", "value": "starter-agent"},
        "PHONIC_WEBHOOK_SECRET": {"type": "secret_text", "value": sec},
    }}
code, d = call(CFB, f"/accounts/{acct}/pages/projects/astra-staging", CF, "PATCH", body)
print("PATCH env:", code, "success=", d.get("success"), json.dumps(d.get("errors"))[:300])
if d.get("success"):
    dep = d["result"].get("deployment_configs") or {}
    for envname in ("production", "preview"):
        ks = sorted(((dep.get(envname) or {}).get("env_vars") or {}).keys())
        print(f"  after {envname}: {len(ks)} keys; voice={[k for k in ks if 'VOICE' in k or 'PHONIC' in k]}")
        print(f"  VOICE_PROVIDER value: {((dep.get(envname) or {}).get('env_vars') or {}).get('VOICE_PROVIDER')}")
