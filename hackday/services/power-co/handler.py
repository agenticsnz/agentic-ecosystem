"""power-co: an electricity retailer. Synthetic.

The gateway has already checked the slip, the proof, the cap and any approval before handle() runs.
ctx gives you: ctx["person"] (who the agent acts for), ctx["agent"], ctx["slip"], and ctx["store"],
a dict that lives as long as the gateway does. Return a dict. Return {"error": "..."} if you can't do it.
"""


def account(ctx):
    return ctx["store"].setdefault(ctx["person"], {
        "supply_address": "12 Old Road, Mt Albert, Auckland",
        "postal_address": "12 Old Road, Mt Albert, Auckland",
        "plan": "Standard user, anytime",
        "balance": -84.20,
        "history": [],
    })


def handle(op, params, ctx):
    a = account(ctx)
    if op == "view_account":
        return {k: v for k, v in a.items() if k != "history"}
    if op == "update_address":
        if not params.get("address"):
            return {"error": "address required"}
        a["postal_address"] = params["address"]
        a["history"].append(("postal address changed", ctx["agent"]))
        return {"postal_address": a["postal_address"]}
    if op == "move_supply":
        if not params.get("address") or not params.get("date"):
            return {"error": "address and date required"}
        old = a["supply_address"]
        a["supply_address"] = params["address"]
        a["history"].append((f"supply moved from {old} on {params['date']}", ctx["agent"]))
        return {"supply_ends": old, "supply_starts": params["address"], "on": params["date"]}
    return {"error": f"unknown operation {op}"}
