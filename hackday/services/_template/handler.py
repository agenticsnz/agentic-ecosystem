"""Copy this folder to services/<your-service-name>/, rename the contract's "name" to match, and fill in handle().

The gateway has already checked the slip, the proof, the use cap and any approval before handle() runs.
ctx["person"]  who the agent is acting for
ctx["agent"]   which agent (or helper) is asking
ctx["slip"]    the slip ID
ctx["store"]   a dict that lives as long as the gateway; keep your records in it
Return a dict. Return {"error": "..."} if you can't do it (an error doesn't use up a capped operation).

params holds only what the agent sent. The moving-house agent knows three names and sends only those your
contract lists: "address" (the new address), "date" (YYYY-MM-DD) and "branch" (a branch or site name). Use
those names where they fit. Anything else, it won't send: use params.get(), and write the gap in your PR.
"""


def handle(op, params, ctx):
    rec = ctx["store"].setdefault(ctx["person"], {"address": "12 Old Road, Mt Albert, Auckland"})
    if op == "view_something":
        return dict(rec)
    if op == "update_address":
        if not params.get("address"):
            return {"error": "no address given"}
        rec["address"] = params["address"]
        return {"address": rec["address"]}
    if op == "something_final":
        return {"done": True, "on": params.get("date")}
    return {"error": f"unknown operation {op}"}
