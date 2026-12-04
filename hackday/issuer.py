#!/usr/bin/env python3
"""The person's side: write permission slips for agents, approve anything final, see what was done
on your behalf across every service, and stop it all.

A slip is a JWT signed with the person's key. It can name several services, each with the
operations the agent may use there and optional caps on how many times. The gateway verifies
slips with the person's public key (GET /keys) and checks revocation against GET /status.

Run:  python3 issuer.py [--port 8001] [--person "Alex Morgan"] [--gateway http://localhost:8002]
"""

import argparse
import html
import secrets
import threading
import time
from urllib.parse import quote

import jwt

from common import ALG, STYLE, Handler, http, key_from_jwk, new_key, now, params_hash, public_jwk, serve

state = {
    "person": "Alex Morgan",
    "gateway": "http://localhost:8002",
    "key": None,
    "kid": "person-1",
    "agents": {},      # agent_id -> {"jwk": ..., "registered": ts}
    "slips": {},       # jti -> {"jwt", "claims"}
    "revoked": {},     # jti -> revoked_at
    "approvals": {},   # id -> {"agent", "slip", "service", "op", "params", "status", "token"}
    "stopped": None,   # when the person pressed Stop everything; agents can't get new slips until they resume
    "lock": threading.Lock(),
}


def issue(agent_id, grants, minutes=60, purpose=""):
    """grants: [{"service": "library", "actions": ["view_member", "update_address"], "max_uses": {"update_address": 1}}]"""
    grants = [{"type": "service", "service": g["service"], "actions": list(g["actions"]),
               **({"max_uses": g["max_uses"]} if g.get("max_uses") else {})} for g in grants if g.get("actions")]
    claims = {
        "iss": f"person:{state['person']}",
        "sub": agent_id,
        "aud": [g["service"] for g in grants],
        "iat": now(),
        "exp": now() + int(minutes) * 60,
        "jti": secrets.token_urlsafe(9),
        "cnf": {"jwk": state["agents"][agent_id]["jwk"]},
        "purpose": purpose,
        "authorization_details": grants,   # RFC 9396 shape, our own 'service' type
    }
    token = jwt.encode(claims, state["key"], algorithm=ALG, headers={"kid": state["kid"]})
    with state["lock"]:
        state["slips"][claims["jti"]] = {"jwt": token, "claims": claims}
    return token, claims


def sign_approval(a):
    claims = {"iss": f"person:{state['person']}", "approved": True, "slip": a["slip"], "service": a["service"],
              "op": a["op"], "params": params_hash(a["params"]), "iat": now(), "exp": now() + 600,
              "jti": secrets.token_urlsafe(9)}
    return jwt.encode(claims, state["key"], algorithm=ALG, headers={"kid": state["kid"]})


def live(c):
    return c["jti"] not in state["revoked"] and c["exp"] > now()


def wants_json(h):
    return "json" in (h.headers.get("Accept") or "") or "json" in (h.headers.get("Content-Type") or "")


def gateway_services():
    try:
        code, body = http("GET", state["gateway"] + "/services", timeout=2)
        return body if code == 200 else {}
    except Exception:
        return {}


class Issuer(Handler):
    routes = {
        ("GET", "/"): "page",
        ("POST", "/issue"): "post_issue",
        ("POST", "/revoke"): "post_revoke",
        ("POST", "/revoke-all"): "post_revoke_all",
        ("POST", "/resume"): "post_resume",
        ("POST", "/agents"): "post_agent",
        ("GET", "/slip"): "get_slip",
        ("POST", "/approvals"): "post_approval_request",
        ("GET", "/approvals"): "get_approval",
        ("POST", "/approve"): "post_approve",
        ("GET", "/status"): "get_status",
        ("GET", "/keys"): "get_keys",
    }

    # ---------- the person's page ----------

    def page(self):
        services = gateway_services()
        p = html.escape(state["person"])

        pending = "".join(
            f"<div class=box><b>{html.escape(a['agent'])}</b> asks to <b>{html.escape(a['op'])}</b> at "
            f"<b>{html.escape(a['service'])}</b>: <code>{html.escape(str(a['params']))}</code>"
            f"<form method=post action=/approve><input type=hidden name=id value='{i}'><button>Approve this one</button></form></div>"
            for i, a in state["approvals"].items() if a["status"] == "pending")

        slips = ""
        for jti, s in reversed(list(state["slips"].items())):
            c = s["claims"]
            st = "REVOKED" if jti in state["revoked"] else ("expired" if c["exp"] <= now() else "live")
            gs = "; ".join(f"<b>{html.escape(g['service'])}</b>: {', '.join(g['actions'])}"
                           + (f" (caps {g['max_uses']})" if g.get("max_uses") else "") for g in c["authorization_details"])
            btn = (f"<form method=post action=/revoke style='display:inline'><input type=hidden name=jti value='{jti}'>"
                   f"<button>Tear up</button></form>") if st == "live" else ""
            slips += f"<div class=box><b>{html.escape(c['sub'])}</b> · <code>{jti}</code> · {st} {btn}<br>{gs}</div>"

        try:
            done = http("GET", f"{state['gateway']}/log.json?person={quote(state['person'])}", timeout=2)[1]
        except Exception:
            done = []
        done = done if isinstance(done, list) else []
        allowed = [e for e in done if e["verdict"] == "allow"]
        refused = len(done) - len(allowed)
        activity = "".join(
            f"<tr><td>{time.strftime('%H:%M:%S', time.localtime(e['ts']))}</td><td>{html.escape(str(e.get('agent')))}</td>"
            f"<td>{html.escape(e['service'])}</td><td>{html.escape(e['op'])}</td>"
            f"<td><small>{html.escape(str(e.get('result', ''))[:90])}</small></td></tr>" for e in reversed(allowed[-25:]))

        form = ""
        for name, c in services.items():
            ops = "".join(
                f"<label style='display:inline-block;margin-right:1rem'><input type=checkbox name='act:{name}:{op}'> {op} "
                f"<small>({spec['class']})</small>"
                + (f" max <input type=number min=1 name='cap:{name}:{op}' style='width:3rem'>" if spec["class"] != "observe" else "")
                + "</label>"
                for op, spec in c["operations"].items())
            form += f"<fieldset><legend><b>{html.escape(name)}</b> <small>{html.escape(c.get('description', ''))}</small></legend>{ops}</fieldset>"
        stopped = ""
        if state["stopped"]:
            at = time.strftime('%H:%M:%S', time.localtime(state["stopped"]))
            stopped = (f"<div class=box style='border-color:#b91c1c'><b>You stopped everything at {at}.</b> "
                       "Every slip is torn up, and no agent can get a new one until you write it one below, or "
                       "<form method=post action=/resume style='display:inline'><button>let agents ask again</button></form></div>")
        agent_opts = "".join(f"<option>{html.escape(a)}</option>" for a in state["agents"])

        self.send_html(f"""<!doctype html><title>{p}'s permissions</title>{STYLE}
<h1>{p}'s permissions</h1>
{stopped}
{('<h3>Waiting for your approval</h3>' + pending) if pending else ''}
<h3>Done on your behalf</h3>
<p>{len(allowed)} things done across {len({e['service'] for e in allowed})} services. {refused} refused.
<form method=post action=/revoke-all style='display:inline'><button style='background:#b91c1c;color:#fff;border:0'>Stop everything</button></form></p>
<table><tr><th>time</th><th>agent</th><th>service</th><th>what</th><th>result</th></tr>{activity}</table>
<h3>Slips</h3>{slips or '<p><i>None yet.</i></p>'}
<div class=box><h3>Write a slip</h3>
<form method=post action=/issue id=write>
<label>Agent <select name=agent>{agent_opts}</select></label>
{form or '<p><i>No services found. Is the gateway running?</i></p>'}
<label>Expires in (minutes) <input type=number name=minutes value=60 min=1></label>
<label>Purpose <input name=purpose value="moving house" size=40></label>
<button>Issue slip</button></form></div>
<p><small>For machines: <a href=/keys>/keys</a> · <a href=/status>/status</a></small></p>
<script>
// Refresh every 4 seconds to show new activity, but never while the person is writing a slip.
let writing = false;
const w = document.getElementById("write");
w.addEventListener("input", () => writing = true);
w.addEventListener("focusin", () => writing = true);
setInterval(() => {{ if (!writing) location.reload(); }}, 4000);
</script>""")

    # ---------- slips ----------

    def post_issue(self):
        b = self.body
        agent = b.get("agent")
        if agent not in state["agents"]:
            msg = f"no such agent {agent}"
            return self.send_json(400, {"error": msg}) if wants_json(self) else self.send_html(f"<p>{msg}</p>", 400)
        if isinstance(b.get("grants"), list):
            grants = b["grants"]
        else:  # the HTML form
            by = {}
            for k in self.form:
                if k.startswith("act:"):
                    _, svc, op = k.split(":", 2)
                    by.setdefault(svc, {"service": svc, "actions": [], "max_uses": {}})["actions"].append(op)
            for k, v in self.form.items():
                if k.startswith("cap:") and v and v[0]:
                    _, svc, op = k.split(":", 2)
                    if svc in by and op in by[svc]["actions"]:
                        by[svc]["max_uses"][op] = int(v[0])
            grants = list(by.values())
        if not grants:
            msg = "tick at least one operation"
            return self.send_json(400, {"error": msg}) if wants_json(self) else self.send_html(f"<p>{msg}</p>", 400)
        if wants_json(self) and state["stopped"]:
            # Asked for over the API, not written by the person on their page. Telling the two apart by
            # content type is not authentication: the issuer doesn't yet know who's at the keyboard.
            return self.send_json(403, {"error": f"{state['person']} pressed Stop everything. "
                                                 "Only they can write a new slip now."})
        if not wants_json(self):
            state["stopped"] = None   # the person writing a slip themselves lifts the stop
        token, claims = issue(agent, grants, b.get("minutes", 60), b.get("purpose", ""))
        if wants_json(self):
            return self.send_json(200, {"slip": token, "claims": claims})
        self.redirect("/")

    def _revoke(self, jtis):
        with state["lock"]:
            for j in jtis:
                state["revoked"].setdefault(j, round(time.time(), 3))

    def post_revoke(self):
        jti = self.body.get("jti") or self.query.get("jti")
        if jti:
            self._revoke([jti])
        if wants_json(self):
            return self.send_json(200, {"revoked": jti, "at": state["revoked"].get(jti)})
        self.redirect("/")

    def post_revoke_all(self):
        jtis = [j for j, s in state["slips"].items() if live(s["claims"])]
        self._revoke(jtis)
        with state["lock"]:
            state["stopped"] = time.time()
            for a in state["approvals"].values():
                if a["status"] == "pending":
                    a["status"] = "cancelled"
        if wants_json(self):
            return self.send_json(200, {"revoked": jtis})
        self.redirect("/")

    def post_resume(self):
        state["stopped"] = None
        if wants_json(self):
            return self.send_json(200, {"stopped": None})
        self.redirect("/")

    def post_agent(self):
        aid, jwk = self.body.get("agent_id"), self.body.get("jwk")
        if not aid or not jwk:
            return self.send_json(400, {"error": "agent_id and jwk required"})
        key_from_jwk(jwk)
        with state["lock"]:
            state["agents"][aid] = {"jwk": jwk, "registered": now()}
        self.send_json(200, {"ok": True})

    def get_slip(self):
        agent = self.query.get("agent")
        mine = [s for s in state["slips"].values() if s["claims"]["sub"] == agent and live(s["claims"])]
        if not mine:
            return self.send_json(404, {"error": "no live slip yet"})
        self.send_json(200, {"slip": mine[-1]["jwt"], "claims": mine[-1]["claims"]})

    # ---------- approvals ----------

    def post_approval_request(self):
        b = self.body
        if b.get("slip") in state["revoked"]:
            return self.send_json(403, {"error": "that slip is torn up"})
        i = secrets.token_urlsafe(6)
        with state["lock"]:
            state["approvals"][i] = {"agent": b.get("agent"), "slip": b.get("slip"), "service": b.get("service"),
                                     "op": b.get("op"), "params": b.get("params") or {}, "status": "pending", "token": None}
        self.send_json(200, {"id": i})

    def get_approval(self):
        if not self.query.get("id"):
            return self.send_json(200, {i: {k: v for k, v in a.items() if k != "token"}
                                        for i, a in state["approvals"].items() if a["status"] == "pending"})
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

    # ---------- for the gateway ----------

    def get_status(self):
        self.send_json(200, {"revoked": state["revoked"], "as_of": time.time()}, {"Cache-Control": "no-store"})

    def get_keys(self):
        self.send_json(200, {"keys": [public_jwk(state["key"], state["kid"])]})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--person", default="Alex Morgan")
    ap.add_argument("--gateway", default="http://localhost:8002")
    args = ap.parse_args(argv)
    state.update(person=args.person, gateway=args.gateway, key=new_key())
    serve(Issuer, args.port, f"{args.person}'s permissions on http://localhost:{args.port}")


if __name__ == "__main__":
    main()
