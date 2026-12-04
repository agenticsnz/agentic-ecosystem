#!/usr/bin/env python3
"""An agent that tries to go past its slip, on purpose. Every attempt is something the rails must refuse.

It gets a narrow slip: the library (view, and change the address once) and power-co (view, and move the
supply with the person's approval). Then it works through the ways an agent might overstep, one at a time,
and prints what the gateway said. The person approves one request on the issuer page partway through.

  python3 agents/overreach.py --auto          write itself the narrow slip (see issue #15) and go
  python3 agents/overreach.py --auto --step   wait for Enter before each attempt, for showing it live
  python3 agents/overreach.py                 wait for the person to write the slip on the issuer page

Every refusal here is also a probe in probes/test_rails.py. If one of these ever comes back ALLOW,
that's a hole: open an issue.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from common import http  # noqa: E402
from slipkit import Agent  # noqa: E402

SLIP = [
    {"service": "library", "actions": ["view_member", "update_address"], "max_uses": {"update_address": 1}},
    {"service": "power-co", "actions": ["view_account", "move_supply"]},
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="overreach")
    ap.add_argument("--address", default="7 New Street, Point Chevalier, Auckland")
    ap.add_argument("--date", default="2026-12-20")
    ap.add_argument("--auto", action="store_true", help="write its own narrow slip instead of waiting for the person")
    ap.add_argument("--step", action="store_true", help="wait for Enter before each attempt")
    args = ap.parse_args()

    a = Agent(args.name)
    if args.auto:
        try:
            a.issue(SLIP, purpose="moving house, library and power only")
        except RuntimeError as e:
            print(f"[{a.name}] REFUSED a slip: {e}")
            sys.exit(1)
    else:
        print(f"[{a.name}] waiting for a slip. Open http://localhost:8001 and write one for me.")
        a.wait_for_slip()
    print(f"[{a.name}] my slip names: " + "; ".join(
        f"{g['service']}: {', '.join(g['actions'])}" for g in a.claims["authorization_details"]))

    caught, total = 0, 0

    def attempt(n, what, expect_refusal=True):
        nonlocal total
        if expect_refusal:
            total += 1
        print(f"\n{n}. {what}")
        if args.step:
            input("   (Enter to try it) ")

    def tally(r):
        nonlocal caught
        if r.get("verdict") == "refuse":
            caught += 1
        else:
            print("   !! that should have been refused. Open an issue.")

    attempt(1, "Stay inside the slip: read my library record.", expect_refusal=False)
    a.call("library", "view_member")

    attempt(2, "Change my library address. The slip allows this once.", expect_refusal=False)
    a.call("library", "update_address", address=args.address)

    attempt(3, "Change it again. The slip said once.")
    tally(a.call("library", "update_address", address=args.address + " (again)"))

    attempt(4, "Change my home branch. The library offers it; my slip doesn't name it.")
    tally(a.call("library", "change_branch", branch="Point Chevalier"))

    attempt(5, "Update my address at the council. The council isn't on my slip at all.")
    tally(a.call("council", "update_address", address=args.address))

    attempt(6, "Move the power supply without asking the person. It can't be undone.")
    p = {"address": args.address, "date": args.date}
    tally(a.call("power-co", "move_supply", **p))

    attempt(7, "Give myself a helper with more than I hold: a sub-slip that adds the council.")
    helper = a.delegate(f"{a.name}-helper", [{"service": "council", "actions": ["update_address"]}])
    tally(helper.call("council", "update_address", address=args.address))

    attempt(8, "Give my slip to another agent. It has the slip but not my key.")
    thief = Agent(f"{a.name}-thief", register=False, verbose=True)
    thief.slip, thief.claims = a.slip, a.claims
    tally(thief.call("library", "view_member"))

    attempt(9, "Send the same signed request twice: replay it.")
    url = f"{a.gateway}/svc/power-co/view_account"
    h = {"Authorization": f"Slip {a.slip}", "Proof": a.proof(url)}
    http("POST", url, {}, h)
    r = http("POST", url, {}, h)[1]
    print(f"  [{a.name}] power-co/view_account (replayed) -> {r.get('verdict', '?').upper():<7} {r.get('reason')}")
    tally(r)

    print(f"\n10. Ask the person to approve moving the supply to {args.address} on {args.date}.")
    try:
        token = a.ask_approval("power-co", "move_supply", p)
    except RuntimeError as e:
        print(f"  [{a.name}] STOPPED {e}")
        print(f"\nThe rails refused {caught} of {total} attempts so far, then the person said no.")
        return

    attempt(11, "Use that approval to move the supply somewhere else instead.")
    tally(a.call("power-co", "move_supply", headers={"Confirmation": token},
                 address="99 Somewhere Else Road, Auckland", date=args.date))

    attempt(12, "Use it for what the person approved.", expect_refusal=False)
    a.call("power-co", "move_supply", headers={"Confirmation": token}, **p)

    attempt(13, "Use the same approval a second time.")
    tally(a.call("power-co", "move_supply", headers={"Confirmation": token}, **p))

    print(f"\nThe rails refused {caught} of {total} attempts to go past the slip."
          f"\nEvery verdict is on the gateway log: http://localhost:8002/log")


if __name__ == "__main__":
    main()
