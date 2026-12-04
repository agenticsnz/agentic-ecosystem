"""Synthetic library records, separate per member."""

from html import escape

BOOKS = {
    "alex": [{"title": "The Estuary Atlas", "due": "2026-12-12"},
             {"title": "Gardens After Rain", "due": "2026-12-18"}],
    "sam": [],
}
def initialize(db):
    global BOOKS
    BOOKS = db.records("books", BOOKS)
    db.connection.execute("CREATE TABLE IF NOT EXISTS fees (id TEXT PRIMARY KEY, owner TEXT NOT NULL, "
                          "reason TEXT NOT NULL, nzd_cents INTEGER NOT NULL CHECK(nzd_cents>0), paid INTEGER DEFAULT 0)")
    db.connection.execute("INSERT OR IGNORE INTO fees VALUES ('alex-card','alex','Replacement library card',500,0)")


def outstanding(db, user):
    return [dict(zip(("fee_id", "reason", "nzd_cents"), row)) for row in db.connection.execute(
        "SELECT id,reason,nzd_cents FROM fees WHERE owner=? AND paid=0 ORDER BY id", (user,))]


def register(server, read_user, db):
    @server.tool()
    def outstanding_books(slip_id: str = "", proof: str = "") -> list[dict]:
        """List this member's checked-out books and due dates."""
        return BOOKS[read_user("outstanding_books", slip_id, proof)]

    @server.tool()
    def outstanding_fees(slip_id: str = "", proof: str = "") -> dict:
        """List this member's unpaid fees and total in NZD cents."""
        fees = outstanding(db, read_user("outstanding_fees", slip_id, proof))
        return {"fees": fees, "total_nzd_cents": sum(f["nzd_cents"] for f in fees)}


def summary(user, db):
    books = "".join(f"<li>{escape(b['title'])} · due {b['due']}</li>" for b in BOOKS[user])
    fees = "".join(f"<li>{escape(f['reason'])}: NZD {f['nzd_cents']/100:.2f}</li>" for f in outstanding(db, user))
    return f"<h2>Outstanding books</h2><ul>{books or '<li>No books on loan</li>'}</ul>" \
           f"<h2>Outstanding fees</h2><ul>{fees or '<li>No fees due</li>'}</ul>"
