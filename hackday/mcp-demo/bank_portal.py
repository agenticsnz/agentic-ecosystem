"""A local bank ledger. Agent instructions prepare transactions; the customer posts them."""

import secrets
from typing import Literal

from pydantic import StrictInt

Account = Literal["everyday", "savings"]
Payee = Literal["Power Company", "Library"]
balances = {"alex": {"everyday": 95000, "savings": 200000},
            "sam": {"everyday": 42100, "savings": 64000}}
transactions = {}
spent_by_slip = {}


def money(cents):
    return f"NZD {cents // 100}.{cents % 100:02}"


def register(server, read_user, consume, verified_slip, remaining_uses, db):
    global balances, transactions, spent_by_slip
    balances = db.records("balances", balances)
    transactions = db.records("transactions")
    spent_by_slip = db.records("spent")
    def budget(slip):
        if slip["terms"]["operation"] != "spend":
            raise ValueError("A bank spending slip is required")
        limit = slip["terms"]["options"]["total_nzd_cents"]
        spent = spent_by_slip.get(slip["jti"], 0)
        return {"limit_nzd_cents": limit, "spent_nzd_cents": spent, "remaining_nzd_cents": limit - spent,
                "remaining_uses": remaining_uses[slip["jti"]]}

    @server.tool()
    def remaining_spend(slip_id: str, proof: str = "") -> dict:
        """Inspect this spending slip without consuming a use or moving money."""
        return budget(verified_slip("remaining_spend", slip_id, proof))

    @server.tool()
    @db.atomic
    def spend(nzd_cents: StrictInt, payment_id: str, slip_id: str, proof: str = "", payee: Payee | None = None) -> dict:
        """Choose a biller for this payment. Only older payee-bound slips may omit payee."""
        if nzd_cents <= 0 or not 1 <= len(payment_id) <= 100:
            raise ValueError("Positive NZD cents and a payment ID of 1–100 characters required")
        arguments = {"nzd_cents": nzd_cents, "payment_id": payment_id}
        if payee is not None:
            arguments["payee"] = payee
        slip = verified_slip("spend", slip_id, proof, **arguments)
        return post(slip, nzd_cents, payment_id, payee)

    def post(slip, nzd_cents, payment_id, payee, fee_id=None):
        available = budget(slip)
        options = slip["terms"]["options"]
        bound_payee = options.get("payee")
        payee = payee or bound_payee
        if not payee or (bound_payee and payee != bound_payee):
            raise ValueError("Choose a biller allowed by this slip")
        jti = slip["jti"]
        reference = (jti, payment_id)
        if reference in transactions:
            previous = transactions[reference]
            if (previous["nzd_cents"], previous.get("fee_id"), previous["payee"]) != (nzd_cents, fee_id, payee):
                raise ValueError("Payment ID already used for a different payment")
            return {**previous, **available}
        user = slip["sub"]
        source = options["source"]
        if not available["remaining_uses"] or nzd_cents > available["remaining_nzd_cents"]:
            raise ValueError("Spending slip limit reached")
        accounts = balances[user]
        if accounts[source] < nzd_cents:
            raise ValueError("Insufficient funds")
        # These synchronous changes run in one event-loop turn in the single-process demo.
        accounts[source] -= nzd_cents
        balances[user] = accounts
        remaining_uses[jti] -= 1
        spent_by_slip[jti] = available["spent_nzd_cents"] + nzd_cents
        transactions[reference] = {"owner": user, "source": source, "payee": payee,
                                   "nzd_cents": nzd_cents, "payment_id": payment_id, "fee_id": fee_id, "status": "posted"}
        return {**transactions[reference], **budget(slip)}

    @server.tool()
    def pay_library_fee(fee_id: str, nzd_cents: StrictInt, payment_id: str, slip_id: str, proof: str = "") -> dict:
        """Pay the matched member's exact outstanding fee from a bank spending budget."""
        if not 1 <= len(payment_id) <= 100 or nzd_cents <= 0:
            raise ValueError("Positive amount and a payment ID of 1–100 characters required")
        library = db.directory / "library.sqlite3"
        if not library.is_file():
            raise ValueError("Start the local library portal first")
        db.connection.execute("ATTACH DATABASE ? AS library", (str(library),))
        try:
            with db.transaction():
                slip = verified_slip("pay_library_fee", slip_id, proof, fee_id=fee_id,
                                     nzd_cents=nzd_cents, payment_id=payment_id)
                row = db.connection.execute("SELECT owner,nzd_cents,paid FROM library.fees WHERE id=?", (fee_id,)).fetchone()
                if not row or row[:2] != (slip["sub"], nzd_cents):
                    raise ValueError("Fee does not match member and amount")
                if row[2] and (slip["jti"], payment_id) not in transactions:
                    raise ValueError("Fee already paid")
                receipt = post(slip, nzd_cents, payment_id, "Library", fee_id)
                db.connection.execute("UPDATE library.fees SET paid=1 WHERE id=?", (fee_id,))
                return receipt
        finally:
            db.connection.execute("DETACH DATABASE library")

    @server.tool()
    def list_accounts(slip_id: str = "", proof: str = "") -> dict[str, int]:
        """List this customer's accounts and available balances in NZD cents."""
        return balances[read_user("list_accounts", slip_id, proof)].copy()

    @db.atomic
    def prepare(operation, slip_id, proof, source, nzd_cents, **destination):
        if nzd_cents <= 0 or destination.get("destination") == source:
            raise ValueError("Choose a positive amount and a different destination")
        user = consume(operation, slip_id, proof, source=source, nzd_cents=nzd_cents, **destination)
        reference = secrets.token_urlsafe(16)
        record = {"owner": user, "operation": operation, "source": source, **destination,
                  "nzd_cents": nzd_cents, "status": "pending"}
        transactions[reference] = record
        return {"reference": reference, **record}

    @server.tool()
    def transfer(source: Account, destination: Account, nzd_cents: StrictInt, slip_id: str, proof: str = "") -> dict:
        """Prepare a transfer between this customer's accounts for their approval."""
        return prepare("transfer", slip_id, proof, source, nzd_cents, destination=destination)

    @server.tool()
    def make_payment(source: Account, payee: Payee, nzd_cents: StrictInt, slip_id: str, proof: str = "") -> dict:
        """Prepare a payment to a demo payee for the customer's approval."""
        return prepare("make_payment", slip_id, proof, source, nzd_cents, payee=payee)


def approve(user, reference):
    tx = transactions.get(reference)
    if not tx or tx["owner"] != user:
        raise ValueError("No such transaction on your account")
    if tx["status"] == "posted":
        return
    accounts = balances[user]
    cents = tx["nzd_cents"]
    if accounts[tx["source"]] < cents:
        raise ValueError("Insufficient funds")
    accounts[tx["source"]] -= cents
    if tx["operation"] == "transfer":
        accounts[tx["destination"]] += cents
    tx["status"] = "posted"
    balances[user] = accounts
    transactions[reference] = tx


def summary(user):
    rows = "".join(f"<li>{name}: {money(cents)}</li>" for name, cents in balances[user].items())
    history = []
    for ref, tx in transactions.items():
        if tx["owner"] != user:
            continue
        dest = tx.get("destination") or tx["payee"]
        amount = money(tx["nzd_cents"])
        item = f"<strong>{amount}</strong> from {tx['source']} to {dest}: {tx['status']}"
        if tx["status"] == "pending":
            item += f'<form method="post" action="/approve/{ref}"><button>Approve {amount} to {dest}</button></form>'
        history.append("<li>" + item + "</li>")
    return f"<h2>Your balances</h2><ul>{rows}</ul><h2>Transactions</h2><ul>{''.join(history) or '<li>No transactions</li>'}</ul>"
