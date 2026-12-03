#!/usr/bin/env python3
"""The principal's side: issue permission slips to agents, approve confirmations, revoke.

A slip is a JWT signed with the principal's key. Services verify it with the principal's
public key (GET /keys) and check revocation against GET /status.

You are the principal in the browser at http://localhost:8001. Scripts can do the same
things over JSON (see slipkit.py).

Run:  python3 issuer.py [--port 8001] [--principal "Your name"]
"""

import argparse
import html
import secrets
import threading
import time

import jwt

from common import ALG, STYLE, Handler, key_from_jwk, new_key, now, public_jwk, serve

ACTIONS = ["list", "hold", "cancel", "confirm"]
SERVICES = ["venue", "venue-annex"]

state = {
    "principal": "someone",
    "key": None,
    "kid": "principal-1",
    "agents": {},      # agent_id -> {"jwk": ..., "registered": ts}
    "slips": {},       # agent_id -> {"jwt": ..., "claims": ...}   (latest slip per agent)
    "revoked": {},     # jti -> revoked_at
    "approvals": {},   # id -> {"agent", "slip", "op", "room", "status", "token"}
    "lock": threading.Lock(),
}


def issue(agent_id, aud, actions, limit, minutes, purpose):
    agent = state["agents"][agent_id]
    claims = {
        "iss": f"principal:{state['principal']}",
        "sub": agent_id,
        "aud": aud,
        "iat": now(),
        "exp": now() + int(minutes) * 60,
        "jti": secrets.token_urlsafe(9),
        "cnf": {"jwk": agent["jwk"]},
        "purpose": purpose,
        # Same shape as RFC 9396 authorization_details, with our own 'booking' type.
        "authorization_details": [
            {"type": "booking", "service": aud, "actions": list(actions), "limit": int(limit)}
        ],
    }
    token = jwt.encode(claims, state["key"], algorithm=ALG, headers={"kid": state["kid"]})
    with state["lock"]:
        state["slips"][agent_id] = {"jwt": token, "claims": claims}
    return token, claims


def sign_approval(a):
    claims = {
        "iss": f"principal:{state['principal']}",
        "approved": True,
        "slip": a["slip"],
        "op": a["op"],
        "room": a["room"],
        "iat": now(),
        "exp": now() + 300,
        "jti": secrets.token_urlsafe(9),
    }
    return jwt.encode(claims, state["key"], algorithm=ALG, headers={"kid": state["kid"]})


def wants_json(h):
    return "json" in (h.headers.get("Accept") or "") or "json" in (h.headers.get("Content-Type") or "")


class Issuer(Handler):
    routes = {
        ("GET", "/"): "page",
        ("POST", "/issue"): "post_issue",
        ("POST", "/revoke"): "post_revoke",
        ("POST", "/agents"): "post_agent",
        ("GET", "/slip"): "get_slip",
        ("POST", "/approvals"): "post_approval_request",
        ("GET", "/approvals"): "get_approval",
        ("POST", "/approve"): "post_approve",
        ("GET", "/status"): "get_status",
        ("GET", "/keys"): "get_keys",
    }

    # ---------- the principal's page ----------

    def page(self):
        rows = []
        for aid in state["agents"]:
            slip = state["slips"].get(aid)
            if slip:
                c = slip["claims"]
                ad = c["authorization_details"][0]
                status = "REVOKED" if c["jti"] in state["revoked"] else ("expired" if c["exp"] < now() else "live")
                rows.append(
                    f"<div class=box><b>{html.escape(aid)}</b> holds slip <code>{c['jti']}</code> ({status})<br>"
                    f"may <b>{', '.join(ad['actions'])}</b> at <b>{html.escape(c['aud'])}</b>, limit <b>{ad['limit']}</b>, "
                    f"{max(0, c['exp'] - now())} s left. Purpose: {html.escape(c.get('purpose') or '-')}"
                    f"<form method=post action=/revoke style='margin-top:.5rem'><input type=hidden name=jti value='{c['jti']}'>"
                    f"<button {'disabled' if status != 'live' else ''}>Tear it up (revoke)</button></form></div>"
                )
            else:
                rows.append(f"<div class=box><b>{html.escape(aid)}</b> is registered and has no slip yet.</div>")
        pending = [
            f"<div class=box>Agent <b>{html.escape(a['agent'])}</b> asks to <b>{html.escape(a['op'])}</b> "
            f"room <b>{html.escape(str(a['room']))}</b> under slip <code>{html.escape(a['slip'])}</code>"
            f"<form method=post action=/approve><input type=hidden name=id value='{i}'><button>Approve</button></form></div>"
            for i, a in state["approvals"].items() if a["status"] == "pending"
        ]
        agent_opts = "".join(f"<option>{html.escape(a)}</option>" for a in state["agents"])
        svc_opts = "".join(f"<option>{s}</option>" for s in SERVICES)
        checks = "".join(
            f"<label><input type=checkbox name=actions value={a} {'checked' if a in ('list', 'hold') else ''}> {a}</label>"
            for a in ACTIONS
        )
        self.send_html(f"""<!doctype html><title>Permission slips</title>{STYLE}
<h1>Permission slips</h1>
<p>You are <b>{html.escape(state['principal'])}</b>. Write a slip for an agent: what it may do, where, how much, until when.
The service checks the slip, not you.</p>
{''.join(pending) and '<h3>Waiting for your approval</h3>' + ''.join(pending)}
<h3>Agents</h3>
{''.join(rows) or '<p><i>No agents registered yet. Start agent.py or an attack script.</i></p>'}
<div class=box><h3>Write a slip</h3>
<form method=post action=/issue>
<label>Agent <select name=agent>{agent_opts}</select></label>
<label>Service <select name=aud>{svc_opts}</select></label>
<fieldset><legend>May</legend>{checks}</fieldset>
<label>Limit (rooms held at once) <input type=number name=limit value=2 min=0></label>
<label>Expires in (minutes) <input type=number name=minutes value=60 min=1></label>
<label>Purpose <input name=purpose value="book a room for the December meetup" size=40></label>
<button>Issue slip</button></form></div>
<p><small>Machine endpoints: <a href=/keys>/keys</a> · <a href=/status>/status</a></small></p>
<meta http-equiv=refresh content=4>""")

    # ---------- slips ----------

    def post_issue(self):
        b = self.body
        agent = b.get("agent")
        if agent not in state["agents"]:
            return self.send_json(400, {"error": f"no such agent {agent}"}) if wants_json(self) else self.send_html("<p>No such agent.</p>", 400)
        actions = b.get("actions") if isinstance(b.get("actions"), list) else self.form.get("actions", [])
        actions = [a for a in ACTIONS if a in actions]
        token, claims = issue(agent, b.get("aud", "venue"), actions, b.get("limit", 0), b.get("minutes", 60), b.get("purpose", ""))
        if wants_json(self):
            return self.send_json(200, {"slip": token, "claims": claims})
        self.redirect("/")

    def post_revoke(self):
        jti = self.body.get("jti") or self.query.get("jti")
        with state["lock"]:
            if jti and jti not in state["revoked"]:
                state["revoked"][jti] = round(time.time(), 3)
        if wants_json(self):
            return self.send_json(200, {"revoked": jti, "at": state["revoked"].get(jti)})
        self.redirect("/")

    def post_agent(self):
        aid, jwk = self.body.get("agent_id"), self.body.get("jwk")
        if not aid or not jwk:
            return self.send_json(400, {"error": "agent_id and jwk required"})
        key_from_jwk(jwk)  # validates
        with state["lock"]:
            state["agents"][aid] = {"jwk": jwk, "registered": now()}
        self.send_json(200, {"ok": True})

    def get_slip(self):
        slip = state["slips"].get(self.query.get("agent"))
        if not slip:
            return self.send_json(404, {"error": "no slip yet"})
        self.send_json(200, {"slip": slip["jwt"], "claims": slip["claims"]})

    # ---------- approvals for 'confirm' class operations ----------

    def post_approval_request(self):
        b = self.body
        i = secrets.token_urlsafe(6)
        with state["lock"]:
            state["approvals"][i] = {"agent": b.get("agent"), "slip": b.get("slip"), "op": b.get("op"),
                                     "room": b.get("room"), "status": "pending", "token": None}
        self.send_json(200, {"id": i})

    def get_approval(self):
        a = state["approvals"].get(self.query.get("id"))
        if not a:
            return self.send_json(404, {"error": "no such approval"})
        self.send_json(200, {"status": a["status"], "token": a["token"]})

    def post_approve(self):
        i = self.body.get("id")
        a = state["approvals"].get(i)
        if a and a["status"] == "pending":
            a["token"] = sign_approval(a)
            a["status"] = "approved"
        if wants_json(self):
            return self.send_json(200, {"id": i, "status": a and a["status"]})
        self.redirect("/")

    # ---------- what services read ----------

    def get_status(self):
        # A minimal status list: revoked jtis and when. A standard one is a bitstring; same idea.
        self.send_json(200, {"revoked": state["revoked"], "as_of": now()}, {"Cache-Control": "no-store"})

    def get_keys(self):
        self.send_json(200, {"keys": [public_jwk(state["key"], state["kid"])]})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--principal", default="Marc")
    args = ap.parse_args(argv)
    state["principal"] = args.principal
    state["key"] = new_key()
    serve(Issuer, args.port, f"Issuer (you, the principal) on http://localhost:{args.port}")


if __name__ == "__main__":
    main()
