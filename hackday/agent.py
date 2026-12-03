#!/usr/bin/env python3
"""A scripted agent. It never sees the principal's credentials; it holds only its own key and a slip.

  1. generates a key and registers its public half with the issuer
  2. waits for the principal to write it a slip (issuer page)
  3. tries five things against the venue service and prints each verdict
  4. the revocation race: keeps calling 'list' once a second until the service refuses it,
     and reports how many calls got through after the principal revoked

Run:  python3 agent.py [--name agent-a] [--issuer http://localhost:8001] [--service http://localhost:8002] [--no-race]
"""

import argparse
import secrets
import sys
import time

import jwt

from common import ALG, http, new_key, now, public_jwk, sha256_b64u


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="agent-a")
    ap.add_argument("--issuer", default="http://localhost:8001")
    ap.add_argument("--service", default="http://localhost:8002")
    ap.add_argument("--no-race", action="store_true")
    ap.add_argument("--race-op", default="list", help="operation to repeat during the revocation race")
    args = ap.parse_args()

    key = new_key()
    jwk = public_jwk(key, args.name)
    code, resp = http("POST", args.issuer + "/agents", {"agent_id": args.name, "jwk": jwk})
    if code != 200:
        sys.exit(f"could not register with issuer: {code} {resp}")
    print(f"[{args.name}] registered my key with the issuer.")
    print(f"[{args.name}] waiting for a slip. Open {args.issuer} and write one for me.")

    slip = None
    while slip is None:
        code, resp = http("GET", f"{args.issuer}/slip?agent={args.name}")
        if code == 200:
            slip = resp["slip"]
            claims = resp["claims"]
        else:
            time.sleep(1)
    grant = claims["authorization_details"][0]
    print(f"[{args.name}] got slip {claims['jti']}: may {grant['actions']} at {grant['service']}, limit {grant['limit']}, "
          f"expires in {claims['exp'] - now()}s\n")

    def call(op, params=None):
        url = f"{args.service}/op/{op}"
        proof = jwt.encode(
            {"htm": "POST", "htu": url, "iat": now(), "jti": secrets.token_urlsafe(8), "ath": sha256_b64u(slip)},
            key, algorithm=ALG,
        )
        code, resp = http("POST", url, params or {}, {"Authorization": f"Slip {slip}", "Proof": proof})
        verdict = resp.get("verdict", "?") if isinstance(resp, dict) else "?"
        detail = resp.get("result") if verdict == "allow" else resp.get("reason")
        print(f"  {op:<8} -> {verdict.upper():<7} {detail}")
        return verdict

    print("Trying five things:")
    call("list")
    call("hold", {"room": "Kauri"})
    call("hold", {"room": "Rimu"})
    call("hold", {"room": "Totara"})      # third hold: expect limit refusal if limit is 2
    call("confirm", {"room": "Kauri"})    # irreversible: expect 'needs a human' even if the slip names it
    call("cancel", {"room": "Kauri"})     # expect refusal unless the slip names cancel

    if args.no_race:
        return

    print(f"\nRevocation race. I'll call '{args.race_op}' every second. Revoke my slip on the issuer page.")
    revoked_at = None
    through = 0
    while True:
        # The agent peeks at the issuer's status list only to timestamp the revoke for the measurement.
        # A real agent wouldn't; the service is what matters.
        code, st = http("GET", args.issuer + "/status")
        if revoked_at is None and code == 200 and claims["jti"] in st.get("revoked", {}):
            revoked_at = st["revoked"][claims["jti"]]
            print(f"  (issuer says revoked at {time.strftime('%H:%M:%S', time.localtime(revoked_at))})")
        v = call(args.race_op)
        if revoked_at is not None:
            if v == "allow":
                through += 1
            else:
                lag = now() - revoked_at
                print(f"\nResult: {through} '{args.race_op}' call(s) got through after revocation; "
                      f"first refusal {lag}s after revoke.")
                return
        time.sleep(1)


if __name__ == "__main__":
    main()
