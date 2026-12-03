"""council: a city council's notices. Synthetic. See services/power-co/handler.py for what ctx holds."""


def handle(op, params, ctx):
    rec = ctx["store"].setdefault(ctx["person"], {
        "postal_address": "12 Old Road, Mt Albert, Auckland",
        "notices": ["Dog registration due 1 July"],
    })
    if op == "view_notices":
        return dict(rec)
    if op == "update_address":
        if not params.get("address"):
            return {"error": "address required"}
        rec["postal_address"] = params["address"]
        return {"postal_address": rec["postal_address"]}
    return {"error": f"unknown operation {op}"}
