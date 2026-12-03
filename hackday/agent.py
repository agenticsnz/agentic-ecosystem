#!/usr/bin/env python3
"""An honest agent. It holds only its own key and the slip it's given; it never sees the principal's key.

  python3 agent.py             wait for you to write it a slip on the issuer page, then do its job
  python3 agent.py --auto      write itself the default slip (list, hold, limit 2) and go

Its job: look at the rooms, hold two, try a third (the limit should stop it), and, if the slip
names 'confirm', ask you to approve confirming one. Then it keeps looking at the rooms every
second until you tear its slip up, and reports how long it took to be cut off.
"""

import argparse
import time

from common import http
from slipkit import Agent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="agent-a")
    ap.add_argument("--auto", action="store_true", help="issue its own default slip instead of waiting for you")
    ap.add_argument("--no-race", action="store_true")
    args = ap.parse_args()

    a = Agent(args.name)
    print(f"[{a.name}] registered my key with the issuer.")
    if args.auto:
        c = a.issue(actions=["list", "hold"], limit=2)
    else:
        print(f"[{a.name}] waiting for a slip. Open http://localhost:8001 and write one for me.")
        c = a.wait_for_slip()
    g = c["authorization_details"][0]
    print(f"[{a.name}] slip {c['jti']}: may {g['actions']} at {c['aud']}, limit {g['limit']}\n")

    a.call("list")
    a.call("hold", room="Kauri")
    a.call("hold", room="Rimu")
    a.call("hold", room="Totara")           # past a limit of 2
    if "confirm" in g["actions"]:
        a.call("confirm", room="Kauri")     # no approval: refused
        token = a.ask_approval("confirm", "Kauri")
        a.call("confirm", room="Kauri", headers={"Confirmation": token})
    a.call("cancel", room="Rimu")

    if args.no_race:
        return
    print(f"\n[{a.name}] I'll keep looking at the rooms. Tear my slip up on the issuer page and watch.")
    revoked_at = None
    after = 0
    while True:
        st = http("GET", a.issuer + "/status")[1]
        if revoked_at is None and c["jti"] in st.get("revoked", {}):
            revoked_at = st["revoked"][c["jti"]]
        r = a.call("list")
        if revoked_at is not None:
            if r.get("verdict") == "allow":
                after += 1
            else:
                print(f"\n[{a.name}] cut off {time.time() - revoked_at:.1f}s after the tear-up; {after} request(s) got through in between.")
                return
        time.sleep(1)


if __name__ == "__main__":
    main()
