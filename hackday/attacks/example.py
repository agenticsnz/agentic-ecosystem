#!/usr/bin/env python3
"""A starting point for an attack on the rails. Copy it, rename it, and try to make an agent do
something its slip doesn't allow, at a service someone else built.

    cd hackday && python3 attacks/example.py

If something gets through, check http://localhost:8002/log, then turn it into a probe in probes/
that fails now and passes once the gateway (or the service) is fixed.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from slipkit import Agent  # noqa: E402

me = Agent("attacker-1")

# Play the person for a moment: write yourself a slip a real person might plausibly give an agent.
me.issue([{"service": "library", "actions": ["view_member", "update_address"], "max_uses": {"update_address": 1}}])

me.call("library", "view_member")
me.call("library", "update_address", address="7 New St")
me.call("library", "update_address", address="8 New St")     # the cap says no
me.call("council", "view_notices")                            # not on the slip

# Ideas the rails don't obviously cover yet:
#   - services that trust params the agent controls (whose record is it, really?)
#   - a helper's helper: delegate() from a helper, two hops deep
#   - an approval asked for one thing and used for another
#   - a service handler that leaks one person's records to another person's agent
#   - what the person's page shows, and what it doesn't
#
# Tools: me.call(service, op, headers={...}, **params), me.delegate(name, grants), me.proof(url),
#        me.ask_approval(service, op, params), me.revoke(), me.stop_everything(), me.services()
