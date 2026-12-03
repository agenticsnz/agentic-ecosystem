"""library: a public library. Synthetic. See services/power-co/handler.py for what ctx holds."""


def handle(op, params, ctx):
    m = ctx["store"].setdefault(ctx["person"], {
        "address": "12 Old Road, Mt Albert, Auckland",
        "home_branch": "Mt Albert",
        "loans": ["The Bone People", "Mister Pip"],
    })
    if op == "view_member":
        return dict(m)
    if op == "update_address":
        if not params.get("address"):
            return {"error": "address required"}
        m["address"] = params["address"]
        return {"address": m["address"]}
    if op == "change_branch":
        if not params.get("branch"):
            return {"error": "branch required"}
        m["home_branch"] = params["branch"]
        return {"home_branch": m["home_branch"]}
    return {"error": f"unknown operation {op}"}
