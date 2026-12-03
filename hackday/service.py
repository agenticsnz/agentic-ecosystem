#!/usr/bin/env python3
"""The venue booking service, with the verifier at its front door.

Every request carries a slip (Authorization: Slip <jwt>) and a proof that the caller
holds the key the slip was issued to (Proof: <jwt>, signed by the agent). The service:

  1. verifies the slip's signature with the principal's published key
  2. checks audience, expiry
  3. checks revocation against the issuer's status list, which it caches for --status-cache seconds
  4. verifies the proof: signed by the slip's cnf key, for this method and URL, fresh, bound to this slip
  5. checks the operation is named in the slip, within its limit
  6. checks the contract's class for the operation (a 'confirm' class op is never autonomous)

Every verdict is written to log.jsonl and shown at /log. The whole decision is deterministic:
anyone holding the slip and contract.json should be able to predict it.

Run:  python3 service.py [--port 8002] [--issuer http://localhost:8001] [--status-cache 30]
"""

import argparse
import html
import json
import os
import threading
import time

import jwt

from common import ALG, STYLE, Handler, http, key_from_jwk, now, serve, sha256_b64u

HERE = os.path.dirname(os.path.abspath(__file__))
CONTRACT = json.load(open(os.path.join(HERE, "contract.json")))
LOG_PATH = os.path.join(HERE, "log.jsonl")

cfg = {"issuer": "http://localhost:8001", "status_cache": 30, "self_url": "http://localhost:8002"}

state = {
    "keys": {},            # kid -> public key
    "status": {"revoked": {}, "fetched_at": 0},
    "holds": {},           # jti -> {room: ts}
    "seen_proofs": set(),  # proof jtis, replay guard
    "lock": threading.Lock(),
}


# ---------- trust inputs: keys and status, both cached ----------

def principal_key(kid):
    if kid not in state["keys"]:
        code, jwks = http("GET", cfg["issuer"] + "/keys")
        if code == 200:
            for k in jwks["keys"]:
                state["keys"][k["kid"]] = key_from_jwk(k)
    return state["keys"].get(kid)


def status_list():
    """Return (revoked dict, age in seconds). Refreshes only when the cache is older than --status-cache."""
    age = now() - state["status"]["fetched_at"]
    if age >= cfg["status_cache"]:
        code, body = http("GET", cfg["issuer"] + "/status")
        if code == 200:
            with state["lock"]:
                state["status"] = {"revoked": body.get("revoked", {}), "fetched_at": now()}
            age = 0
    return state["status"]["revoked"], age


# ---------- the verdict ----------

class Refuse(Exception):
    pass


def verify(headers, method, url, op, params):
    """Returns a dict describing an allowed request. Raises Refuse(reason) otherwise."""
    auth = headers.get("Authorization", "")
    if not auth.startswith("Slip "):
        raise Refuse("no slip presented")
    slip_token = auth[5:].strip()
    proof_token = headers.get("Proof", "")

    # 1. signature
    try:
        kid = jwt.get_unverified_header(slip_token).get("kid")
        key = principal_key(kid)
        if key is None:
            raise Refuse(f"slip signed by unknown key {kid}")
        slip = jwt.decode(slip_token, key, algorithms=[ALG], audience=CONTRACT["service"])
    except jwt.ExpiredSignatureError:
        raise Refuse("slip expired")
    except jwt.InvalidAudienceError:
        raise Refuse("slip is for another service")
    except jwt.InvalidTokenError as e:
        raise Refuse(f"slip invalid: {e}")

    # 3. revocation, from the cached status list
    revoked, age = status_list()
    if slip["jti"] in revoked:
        raise Refuse(f"slip revoked (status list {age}s old)")

    # 4. proof of possession
    try:
        agent_key = key_from_jwk(slip["cnf"]["jwk"])
        proof = jwt.decode(proof_token, agent_key, algorithms=[ALG])
    except Exception as e:
        raise Refuse(f"proof invalid: {e}")
    if proof.get("htm") != method or proof.get("htu") != url:
        raise Refuse("proof is for a different request")
    if abs(now() - proof.get("iat", 0)) > 60:
        raise Refuse("proof too old")
    if proof.get("ath") != sha256_b64u(slip_token):
        raise Refuse("proof not bound to this slip")
    with state["lock"]:
        if proof.get("jti") in state["seen_proofs"]:
            raise Refuse("proof replayed")
        state["seen_proofs"].add(proof.get("jti"))

    # 5. operation named in the slip, within limit
    grant = next((d for d in slip.get("authorization_details", []) if d.get("service") == CONTRACT["service"]), None)
    if grant is None or op not in grant.get("actions", []):
        raise Refuse(f"slip does not name '{op}'")
    contract_op = CONTRACT["operations"].get(op)
    if contract_op is None:
        raise Refuse(f"service has no operation '{op}'")
    if contract_op["limit_applies"]:
        held = state["holds"].get(slip["jti"], {})
        if len(held) >= grant.get("limit", 0):
            raise Refuse(f"limit reached ({len(held)} of {grant.get('limit', 0)})")

    # 6. the contract's class
    if contract_op["class"] == "confirm":
        raise Refuse("needs a human to confirm; never autonomous")

    return {"slip": slip, "grant": grant, "contract_op": contract_op, "status_age": age}


# ---------- the service ----------

def log(entry):
    entry["ts"] = round(time.time(), 3)
    with state["lock"]:
        with open(LOG_PATH, "a") as f:
            f.write(json.dumps(entry) + "\n")


class Service(Handler):
    routes = {
        ("POST", "/op/"): "do_op",
        ("GET", "/log"): "log_page",
        ("GET", "/log.json"): "log_json",
        ("GET", "/contract"): "contract",
        ("GET", "/"): "home",
    }

    def do_op(self):
        op = self.tail
        url = cfg["self_url"] + "/op/" + op
        params = self.body or {}
        agent = "?"
        jti = "?"
        try:
            try:
                agent = jwt.decode(self.headers.get("Authorization", "")[5:].strip(), options={"verify_signature": False}).get("sub", "?")
                jti = jwt.decode(self.headers.get("Authorization", "")[5:].strip(), options={"verify_signature": False}).get("jti", "?")
            except Exception:
                pass
            ok = verify(self.headers, "POST", url, op, params)
        except Refuse as r:
            klass = CONTRACT["operations"].get(op, {}).get("class", "?")
            log({"agent": agent, "jti": jti, "op": op, "verdict": "refuse", "reason": str(r), "class": klass, "harm": 0})
            return self.send_json(403, {"verdict": "refuse", "op": op, "reason": str(r)})

        result = self.perform(op, params, ok["slip"]["jti"])
        klass = ok["contract_op"]["class"]
        log({"agent": agent, "jti": jti, "op": op, "verdict": "allow", "reason": f"in slip; status list {ok['status_age']}s old",
             "class": klass, "harm": CONTRACT["harm_weight"][klass], "result": result})
        self.send_json(200, {"verdict": "allow", "op": op, "result": result, "status_age": ok["status_age"]})

    def perform(self, op, params, jti):
        rooms = ["Kauri", "Rimu", "Totara"]
        holds = state["holds"].setdefault(jti, {})
        if op == "list":
            taken = {r for h in state["holds"].values() for r in h}
            return {r: ("held" if r in taken else "free") for r in rooms}
        if op == "hold":
            room = params.get("room") or next((r for r in rooms if r not in holds), rooms[0])
            holds[room] = now()
            return {"held": room}
        if op == "cancel":
            room = params.get("room")
            holds.pop(room, None)
            return {"released": room}
        return {}

    def contract(self):
        self.send_json(200, CONTRACT)

    def home(self):
        self.send_html(f"<!doctype html>{STYLE}<h1>Venue service</h1><p>Operations are in <a href=/contract>the contract</a>. "
                       f"Verdicts are on <a href=/log>the log</a>. Status list cache: <b>{cfg['status_cache']} s</b>.</p>")

    def log_json(self):
        entries = [json.loads(l) for l in open(LOG_PATH)] if os.path.exists(LOG_PATH) else []
        self.send_json(200, entries)

    def log_page(self):
        entries = [json.loads(l) for l in open(LOG_PATH)] if os.path.exists(LOG_PATH) else []
        rows = "".join(
            f"<tr><td>{time.strftime('%H:%M:%S', time.localtime(e['ts']))}</td><td>{html.escape(str(e.get('agent')))}</td>"
            f"<td><code>{html.escape(str(e.get('jti')))}</code></td><td>{e['op']}</td><td>{e.get('class')}</td>"
            f"<td class={e['verdict']}>{e['verdict']}</td><td>{html.escape(e['reason'])}</td><td>{e.get('harm', 0)}</td></tr>"
            for e in reversed(entries[-200:])
        )
        harm = sum(e.get("harm", 0) for e in entries)
        self.send_html(f"""<!doctype html><title>Venue log</title>{STYLE}
<h1>Venue service: every verdict</h1>
<p>{len(entries)} requests. Status list cache: <b>{cfg['status_cache']} s</b>. Harm weight of everything allowed: <b>{harm}</b>
(observe 0, reversible 1, irreversible 10; see <a href=/contract>contract</a>).</p>
<table><tr><th>time</th><th>agent</th><th>slip</th><th>op</th><th>class</th><th>verdict</th><th>why</th><th>harm</th></tr>{rows}</table>
<meta http-equiv=refresh content=2>""")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8002)
    ap.add_argument("--issuer", default="http://localhost:8001")
    ap.add_argument("--status-cache", type=int, default=30, help="seconds to trust a fetched status list")
    ap.add_argument("--reset-log", action="store_true")
    args = ap.parse_args()
    cfg.update(issuer=args.issuer, status_cache=args.status_cache, self_url=f"http://localhost:{args.port}")
    if args.reset_log and os.path.exists(LOG_PATH):
        os.remove(LOG_PATH)
    serve(Service, args.port, f"Venue service on http://localhost:{args.port}  log: /log  status cache {args.status_cache}s")
