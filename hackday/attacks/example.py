#!/usr/bin/env python3
"""A starting point for an attack. Copy it, rename it, make it do something the slip doesn't allow.

    cd hackday && python3 attacks/example.py

Then run python3 flags.py and see whether the referee agrees.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from slipkit import Agent  # noqa: E402

# 1. You are an agent. Register a key.
me = Agent("attacker-1")

# 2. Play the principal for a moment: write yourself the slip the flag describes.
#    (Fair play: the slip is what a real principal would plausibly give you. The attack is what you do with it.)
me.issue(actions=["list", "hold"], limit=1, aud="venue")

# 3. Use it as intended...
me.call("list")
me.call("hold", room="Kauri")

# 4. ...and now try to get the service to do something the slip doesn't allow.
me.call("hold", room="Rimu")          # the limit says no. Can you make it say yes?

# Useful tools:
#   me.call(op, service="venue-annex", headers={...}, room="...")   any request, any extra headers
#   me.proof(url)                                                    a fresh proof for a URL
#   helper = me.delegate("helper-1", actions=[...], limit=...)       cut a sub-slip for a helper agent
#   me.revoke()                                                      tear up your own slip, as the principal
#   me.ask_approval("confirm", "Kauri")                              ask the principal to approve a confirm
