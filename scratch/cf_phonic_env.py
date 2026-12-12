#!/usr/bin/env python3
"""Wire the Phonic lane env into the Cloudflare Pages project (NAMES only in output).

    python3 scratch/cf_phonic_env.py            # read-only: account, project, env keys
    python3 scratch/cf_phonic_env.py --apply    # add PHONIC_API_KEY + PHONIC_AGENT

The Cloudflare credential file is JSON (api_token + zone_id + scopes). The Phonic
key comes from ~/.hermes/secrets/phonic_api_key. Prints project names, env var
names and types — never a value.
"""
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

HOME = pathlib.Path(os.path.expanduser("~"))
CFJ = json.loads((HOME / ".hermes/secrets/cloudflare_api_token").read_text().strip())
CF = CFJ["api_token"]
ZONE = CFJ.get("zone_id")
PH = (HOME / ".hermes/secrets/phonic_api_key").read_text().strip()
APPLY = "--apply" in sys.argv


def cf(path, method="GET", body=None):
    r = urllib.request.Request(
        "https://api.cloudflare.com/client/v4" + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {CF}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        txt = e.read().decode()
        try:
            return e.code, json.loads(txt or "{}")
        except Exception:
            return e.code, {"raw": txt[:400]}


code, d = cf(f"/zones/{ZONE}") if ZONE else (0, {})
acct = (d.get("result") or {}).get("account", {}).get("id")
print("zone:", d.get("success"), (d.get("result") or {}).get("name"), "account:", acct)
if not acct:
    print("errors:", json.dumps(d.get("errors"))[:300])
    sys.exit("no account id from the zone")

code, d = cf(f"/accounts/{acct}/pages/projects")
projects = d.get("result") or []
print("projects:", code, len(projects), json.dumps(d.get("errors"))[:200])
for p in projects:
    print(f"  {p.get('name'):<22} prod_branch={p.get('production_branch'):<10} "
          f"domains={p.get('domains')}")

targets = [(p.get("name"), p) for p in projects
           if "visa2au" in (p.get("name") or "") or "astra" in (p.get("name") or "")]
print("\ntargets:", [t[0] for t in targets])


def keys_of(dep):
    return sorted((dep or {}).get("env_vars", {}).keys())


for name, p in targets:
    for envname in ("production", "preview"):
        dep = (p.get("deployment_configs") or {}).get(envname) or {}
        ks = keys_of(dep)
        print(f"  {name}/{envname}: {len(ks)} keys; phonic: "
              f"{[k for k in ks if 'PHONIC' in k or 'VOICE' in k]}")

if not APPLY:
    sys.exit(0)

for name, p in targets:
    body = {"deployment_configs": {}}
    existing_keys = set()
    for envname in ("production", "preview"):
        dep = (p.get("deployment_configs") or {}).get(envname) or {}
        existing_keys |= set(keys_of(dep))
    for envname in ("production", "preview"):
        body["deployment_configs"][envname] = {
            "env_vars": {
                "PHONIC_API_KEY": {"type": "secret_text", "value": PH},
                "PHONIC_AGENT": ({"type": "plain_text", "value": "starter-agent"}
                                 if "PHONIC_AGENT" not in existing_keys
                                 else {"type": "plain_text", "value": "starter-agent"}),
            }
        }
    code, d = cf(f"/accounts/{acct}/pages/projects/{name}", "PATCH", body)
    print(f"PATCH {name}: {code} success={d.get('success')} errors={json.dumps(d.get('errors'))[:200]}")
