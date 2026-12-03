"""Synthetic broadband billing and installation bookings."""

from datetime import date


def handle(op, params, ctx):
    account = ctx["store"].setdefault(ctx["person"], {
        "billing_address": "12 Old Road, Mt Albert, Auckland",
        "installation": None,
    })
    if op == "view_account":
        return dict(account)
    if op not in ("update_billing_address", "book_installation"):
        return {"error": f"unknown operation {op}"}

    address = params.get("address")
    if not isinstance(address, str) or not address.strip():
        return {"error": "address required"}
    if op == "update_billing_address":
        account["billing_address"] = address
        return {"billing_address": address}

    day = params.get("date")
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except (TypeError, ValueError):
        return {"error": "installation date must be YYYY-MM-DD"}
    booking = {"address": address, "date": day, "fee_nzd": 80}
    if account["installation"] not in (None, booking):
        return {"error": "a different installation is already booked"}
    account["installation"] = booking
    return dict(booking)
