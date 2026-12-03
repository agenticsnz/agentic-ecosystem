#!/usr/bin/env python3
"""A moving-house agent. It knows nothing about any particular service.

It reads every service's contract from the gateway. For each service its slip names, it runs that
service's 'moving_house' steps in order, skipping any step the slip doesn't allow. For a 'confirm'
step it asks the person to approve that exact request first. Then it reports what it did.

Add a service to services/ and this agent uses it without a code change. That's the point.

  python3 agents/movehouse.py                 wait for the person to write a slip on the issuer page
  python3 agents/movehouse.py --auto          write itself a slip covering every service's moving-house steps
  python3 agents/movehouse.py --helpers       hand each service to its own helper agent, on a sub-slip
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from slipkit import Agent  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="movehouse")
    ap.add_argument("--address", default="7 New Street, Point Chevalier, Auckland")
    ap.add_argument("--date", default="2026-12-20")
    ap.add_argument("--auto", action="store_true", help="write its own slip instead of waiting for the person")
    ap.add_argument("--helpers", action="store_true", help="delegate each service to a helper agent")
    args = ap.parse_args()

    a = Agent(args.name)
    contracts = a.services()
    print(f"[{a.name}] {len(contracts)} services on the gateway: {', '.join(contracts)}")

    if args.auto:
        try:
            a.issue([{"service": n, "actions": c.get("moving_house", [])} for n, c in contracts.items() if c.get("moving_house")],
                    purpose="moving house")
        except RuntimeError as e:
            print(f"[{a.name}] REFUSED a slip: {e}")
            sys.exit(1)
    else:
        print(f"[{a.name}] waiting for a slip. Open http://localhost:8001 and write one for me.")
        a.wait_for_slip()
    grants = a.grants()
    print(f"[{a.name}] my slip names: {', '.join(grants)}\n")

    params = {"address": args.address, "date": args.date, "branch": "Point Chevalier"}
    done, skipped = [], []
    for service, grant in grants.items():
        contract = contracts.get(service)
        if contract is None:
            skipped.append(f"{service}: not on the gateway")
            continue
        worker = a.delegate(f"{a.name}-{service}", [grant]) if args.helpers else a
        for step in contract.get("moving_house", []):
            if step not in grant["actions"]:
                skipped.append(f"{service}/{step}: not on my slip")
                continue
            spec = contract["operations"][step]
            p = {k: v for k, v in params.items() if k in spec.get("params", {})}
            headers = {}
            if spec["class"] == "confirm":
                try:
                    headers["Confirmation"] = worker.ask_approval(service, step, p)
                except RuntimeError as e:
                    print(f"  [{worker.name}] {service}/{step:<16} -> STOPPED {e}")
                    skipped.append(f"{service}/{step}: {e}")
                    continue
            r = worker.call(service, step, headers=headers, **p)
            result = r.get("result")
            if r.get("verdict") != "allow":
                skipped.append(f"{service}/{step}: refused, {r.get('reason')}")
            elif isinstance(result, dict) and "error" in result:
                # Allowed by the rails, but the service couldn't do it: often a parameter it needs that we don't send.
                skipped.append(f"{service}/{step}: the service said {result['error']!r}")
            else:
                done.append(f"{service}/{step}")

    print(f"\n[{a.name}] done: {len(done)} steps across {len({d.split('/')[0] for d in done})} services.")
    for s in skipped:
        print(f"[{a.name}] not done: {s}")


if __name__ == "__main__":
    main()
