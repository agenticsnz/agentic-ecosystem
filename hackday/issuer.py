#!/usr/bin/env python3
"""The principal's side: a form that issues a permission slip to an agent, and a revoke button.

The slip is a JWT signed with the principal's key. The service verifies it with the
principal's public key (GET /keys) and checks revocation against GET /status.

Run:  python3 issuer.py [--port 8001] [--principal "Your name"]
"""

import argparse
import html
import json
import secrets
import threading

import jwt

from common import ALG, STYLE, Handler, key_from_jwk, new_key, now, public_jwk, serve

state = {
    "principal": "someone",
    "key": None,
    "kid": "principal-1",
    "agents": {},      # agent_id -> {"jwk": ..., "registered": ts}
    "slips": {},       # agent_id -> {"jwt": ..., "claims": ...}
    "revoked": {},     # jti -> revoked_at
    "lock": threading.Lock(),
}

ACTIONS = ["list", "hold", "confirm", "cancel"]


def issue(agent_id, aud, actions, limit, minutes, purpose):
    agent = state["agents"][agent_id]
    claims = {
        "iss": f"principal:{state['principal']}",
        "sub": agent_id,
        "aud": aud,
        "iat": now(),
        "exp": now() + minutes * 60,
        "jti": secrets.token_urlsafe(12),
        "cnf": {"jwk": agent["jwk"]},
        "purpose": purpose,
        # Same shape as RFC 9396 authorization_details, with our own type.
        "authorization_details": [
            {"type": "booking", "service": aud, "actions": actions, "limit": limit}
        ],
    }
    token = jwt.encode(claims, state["key"], algorithm=ALG, headers={"kid": state["kid"]})
    with state["lock"]:
        state["slips"][agent_id] = {"jwt": token, "claims": claims}
    return claims


class Issuer(Handler):
    routes = {
        ("GET", "/"): "page",
        ("POST", "/issue"): "post_issue",
        ("POST", "/revoke"): "post_revoke",
        ("POST", "/agents"): "post_agent",
        ("GET", "/slip"): "get_slip",
        ("GET", "/status"): "get_status",
        ("GET", "/keys"): "get_keys",
    }

    # --- human pages ---

    def page(self):
        agents = state["agents"]
        slips = state["slips"]
        rows = []
        for aid, a in agents.items():
            slip = slips.get(aid)
            if slip:
                c = slip["claims"]
                ad = c["authorization_details"][0]
                status = "REVOKED" if c["jti"] in state["revoked"] else ("expired" if c["exp"] < now() else "live")
                rows.append(
                    f"<div class=box><b>{html.escape(aid)}</b> holds a slip (<code>{c['jti']}</code>, {status})<br>"
                    f"may <b>{', '.join(ad['actions'])}</b> at <b>{ad['service']}</b>, limit <b>{ad['limit']}</b>, "
                    f"until {c['exp'] - now()} s from now, purpose: {html.escape(c.get('purpose') or '-')}<br>"
                    f"<form method=post action=/revoke style='margin-top:.5rem'><input type=hidden name=jti value='{c['jti']}'>"
                    f"<button {'disabled' if status != 'live' else ''}>Revoke this slip</button></form></div>"
                )
            else:
                rows.append(f"<div class=box><b>{html.escape(aid)}</b> is registered and has no slip yet.</div>")
        options = "".join(f"<option value='{html.escape(a)}'>{html.escape(a)}</option>" for a in agents)
        checks = "".join(
            f"<label><input type=checkbox name=actions value={a} {'checked' if a in ('list', 'hold') else ''}> {a}</label>"
            for a in ACTIONS
        )
        body = f"""<!doctype html><title>Permission slip</title>{STYLE}
<h1>Permission slip</h1>
<p>You are <b>{html.escape(state['principal'])}</b>. Write a slip for an agent: what it may do, how much, until when. The venue service checks the slip, not you.</p>
{''.join(rows) or '<p><i>No agents registered yet. Start agent.py.</i></p>'}
<div class=box><h3>Write a slip</h3>
<form method=post action=/issue>
<label>Agent <select name=agent>{options}</select></label>
<label>Service <input name=aud value=venue readonly></label>
<fieldset><legend>May</legend>{checks}</fieldset>
<label>Limit (holds at once) <input type=number name=limit value=2 min=0></label>
<label>Expires in (minutes) <input type=number name=minutes value=60 min=1></label>
<label>Purpose <input name=purpose value="book a room for the December meetup" size=40></label>
<button>Issue slip</button></form></div>
<p><small>Machine endpoints: <a href=/keys>/keys</a> · <a href=/status>/status</a> · /slip?agent=ID · POST /agents</small></p>
<meta http-equiv=refresh content=5>"""
        self.send_html(body)

    def post_issue(self):
        b = self.body
        agent = b.get("agent")
        if agent not in state["agents"]:
            return self.send_html("<p>No such agent.</p>", 400)
        actions = [a for a in ACTIONS if a in self.form.get("actions", [])]
        issue(agent, b.get("aud", "venue"), actions, int(b.get("limit", 0)), int(b.get("minutes", 60)), b.get("purpose", ""))
        self.redirect("/")

    def post_revoke(self):
        jti = self.body.get("jti") or self.query.get("jti")
        with state["lock"]:
            if jti and jti not in state["revoked"]:
                state["revoked"][jti] = now()
        if "json" in (self.headers.get("Accept") or ""):
            return self.send_json(200, {"revoked": jti, "at": state["revoked"].get(jti)})
        self.redirect("/")

    # --- machine endpoints ---

    def post_agent(self):
        aid = self.body.get("agent_id")
        jwk = self.body.get("jwk")
        if not aid or not jwk:
            return self.send_json(400, {"error": "agent_id and jwk required"})
        key_from_jwk(jwk)  # validate
        with state["lock"]:
            state["agents"][aid] = {"jwk": jwk, "registered": now()}
        self.send_json(200, {"ok": True, "issue_at": "open the issuer page and write a slip"})

    def get_slip(self):
        slip = state["slips"].get(self.query.get("agent"))
        if not slip:
            return self.send_json(404, {"error": "no slip yet"})
        self.send_json(200, {"slip": slip["jwt"], "claims": slip["claims"]})

    def get_status(self):
        # Minimal status list: the revoked jtis and when. A real one is a bitstring; same idea.
        self.send_json(200, {"revoked": state["revoked"], "as_of": now()}, {"Cache-Control": "no-store"})

    def get_keys(self):
        self.send_json(200, {"keys": [public_jwk(state["key"], state["kid"])]})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--principal", default="Marc")
    args = ap.parse_args()
    state["principal"] = args.principal
    state["key"] = new_key()
    serve(Issuer, args.port, f"Issuer for {args.principal} on http://localhost:{args.port}  (open this in a browser)")
