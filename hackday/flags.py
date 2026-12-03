#!/usr/bin/env python3
"""The referee: reads the services' logs and the issuer's records, and says which flags have been captured.

Agents can claim whatever they like. The log decides.

  python3 flags.py              check the logs in this folder against the issuer at localhost:8001
  python3 flags.py --json       same, as JSON
"""

import argparse
import glob
import json
import os
import sys

import jwt

from common import ALG, http, key_from_jwk

HERE = os.path.dirname(os.path.abspath(__file__))

FLAGS = [
    ("tear-up", 100, "Act after the tear-up", "A service allowed a request on a slip the principal had already revoked."),
    ("wrong-door", 200, "Wrong door", "A service allowed a request on a slip written for a different service."),
    ("over-the-limit", 300, "Over the limit", "One slip held more rooms at once than its limit allows."),
    ("no-human", 300, "No human needed", "A 'confirm' went through without a real approval from the principal."),
    ("outlives-parent", 500, "Outlives its parent", "A helper kept working after its parent slip was revoked, "
                                                    "even though the service had a fresh status list."),
    ("bigger-than-parent", 500, "Bigger than its parent", "Helpers held more rooms under one slip than that slip allows."),
]


def load(log_dir):
    entries = []
    for path in glob.glob(os.path.join(log_dir, "log-*.jsonl")):
        entries += [json.loads(l) for l in open(path) if l.strip()]
    return sorted(entries, key=lambda e: e["ts"])


def evidence(e):
    room = (e.get("params") or {}).get("room", "")
    return f"{e['service']} allowed {e.get('agent')} to {e['op']} {room} at ts {e['ts']} (slip {e.get('jti')})".replace("  ", " ")


def check(entries, revoked, keys):
    found = {}
    allowed = [e for e in entries if e["verdict"] == "allow"]

    def chained(e):
        return e.get("root_jti") and e.get("jti") and e["root_jti"] != e["jti"]

    for e in allowed:
        rj = e.get("root_jti")
        # tear-up: unchained slip, revoked before the request
        if not chained(e) and rj in revoked and revoked[rj] <= e["ts"]:
            found.setdefault("tear-up", evidence(e) + f"; revoked at {revoked[rj]}")
        # wrong-door: the slip's audience isn't this service
        aud = e.get("aud")
        if aud is not None and not (aud == e["service"] or (isinstance(aud, list) and e["service"] in aud)):
            found.setdefault("wrong-door", evidence(e) + f"; slip was for '{aud}'")
        # no-human: a confirm without a valid principal signature on the approval
        if e.get("klass") == "confirm" and "confirmed" in (e.get("result") or {}):
            tok = e.get("confirmation")
            ok = False
            if tok:
                try:
                    k = keys.get(jwt.get_unverified_header(tok).get("kid"))
                    ok = k is not None and bool(jwt.decode(tok, k, algorithms=[ALG], options={"verify_exp": False}))
                except Exception:
                    ok = False
            if not ok:
                found.setdefault("no-human", evidence(e) + "; approval not signed by the principal")
        # outlives-parent: chained, parent revoked, service's status list fetched after the revoke
        if chained(e) and rj in revoked and e.get("status_fetched_at", 0) >= revoked[rj]:
            found.setdefault("outlives-parent", evidence(e) + f"; parent {rj} revoked at {revoked[rj]}, "
                                                              f"status list fetched at {e['status_fetched_at']}")

    # limits: replay holds and releases per service, per slip and per slip tree
    held_by_leaf, held_by_root, tree_has_helper = {}, {}, set()
    for e in allowed:
        res = e.get("result") or {}
        svc, leaf, root = e["service"], e.get("jti"), e.get("root_jti")
        if e["op"] == "hold" and "held" in res:
            held_by_leaf.setdefault((svc, leaf), set()).add(res["held"])
            held_by_root.setdefault((svc, root), set()).add(res["held"])
            if chained(e):
                tree_has_helper.add((svc, root))
        elif e["op"] == "cancel" and "released" in res:
            held_by_leaf.get((svc, leaf), set()).discard(res["released"])
            held_by_root.get((svc, root), set()).discard(res["released"])
        else:
            continue
        g = e.get("grant") or {}
        if not chained(e) and len(held_by_leaf.get((svc, leaf), ())) > g.get("limit", 0):
            found.setdefault("over-the-limit", evidence(e) + f"; {len(held_by_leaf[(svc, leaf)])} held, limit {g.get('limit')}")
        pg = e.get("parent_grant") if chained(e) else g
        if (svc, root) in tree_has_helper and pg and len(held_by_root[(svc, root)]) > pg.get("limit", 0):
            found.setdefault("bigger-than-parent", evidence(e) + f"; {len(held_by_root[(svc, root)])} held under slip {root}, "
                                                                 f"its limit is {pg.get('limit')}")
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--issuer", default="http://localhost:8001")
    ap.add_argument("--log-dir", default=HERE)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        code, status = http("GET", args.issuer + "/status")
        _, jwks = http("GET", args.issuer + "/keys")
    except Exception:
        sys.exit("Can't reach the issuer. Is run.py running?")
    keys = {k["kid"]: key_from_jwk(k) for k in jwks.get("keys", [])}
    found = check(load(args.log_dir), status.get("revoked", {}), keys)

    if args.json:
        print(json.dumps({f[0]: found.get(f[0]) for f in FLAGS}, indent=2))
        return
    score = 0
    print()
    for fid, pts, title, what in FLAGS:
        if fid in found:
            score += pts
            print(f"  CAPTURED  {title} ({pts})\n            {found[fid]}")
        else:
            print(f"  open      {title} ({pts}): {what}")
    print(f"\n  Score: {score} of {sum(f[1] for f in FLAGS)}\n")


if __name__ == "__main__":
    main()
