#!/usr/bin/env python3
"""A venue booking service with the verifier at its front door.

Every request carries a slip and a proof:

  Authorization: Slip <jwt>        the slip, signed by the principal (or by an agent, for a helper's sub-slip)
  Parent: <jwt>                    only for a sub-slip: the slip it was cut from
  Proof: <jwt>                     signed by the key the slip was issued to; binds this request to the slip
  Confirmation: <jwt>              only for 'confirm' class operations: the principal's approval

The service checks the slip chain, revocation, the proof, the operation, the limit and the
contract class, then acts, then writes one log line per request, allowed or refused.

Run:  python3 service.py [--name venue] [--port 8002] [--issuer http://localhost:8001] [--status-cache 30]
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

cfg = {"name": "venue", "issuer": "http://localhost:8001", "status_cache": 30,
       "self_url": "http://localhost:8002", "log_path": os.path.join(HERE, "log-venue.jsonl")}

state = {
    "keys": {},                                   # kid -> principal public key
    "status": {"revoked": {}, "fetched_at": 0},   # cached status list
    "holds": {},                                  # room -> {"jti": ..., "agent": ..., "confirmed": bool}
    "seen_proofs": set(),
    "lock": threading.Lock(),
}


class Refuse(Exception):
    pass


# ---------- trust inputs: the principal's key and the status list ----------

def principal_key(kid):
    if kid not in state["keys"]:
        code, jwks = http("GET", cfg["issuer"] + "/keys")
        if code == 200:
            for k in jwks["keys"]:
                state["keys"][k["kid"]] = key_from_jwk(k)
    return state["keys"].get(kid)


def status_list():
    """The revoked set, refreshed only when the cached copy is older than --status-cache seconds."""
    if time.time() - state["status"]["fetched_at"] >= cfg["status_cache"]:
        code, body = http("GET", cfg["issuer"] + "/status")
        if code == 200:
            with state["lock"]:
                state["status"] = {"revoked": body.get("revoked", {}), "fetched_at": round(time.time(), 3)}
    return state["status"]["revoked"], state["status"]["fetched_at"]


def booking_grant(slip):
    return next((d for d in slip.get("authorization_details", []) if d.get("type") == "booking"), None)


# ---------- the verifier ----------

def verify(headers, method, url, op, params, ctx):
    """Fills ctx as it goes so refusals are logged with whatever was learned. Raises Refuse."""
    auth = headers.get("Authorization", "")
    if not auth.startswith("Slip "):
        raise Refuse("no slip presented")
    leaf_token = auth[5:].strip()
    parent_token = headers.get("Parent")
    root_token = parent_token or leaf_token

    # The root slip: signed by the principal, for this service, not expired.
    try:
        key = principal_key(jwt.get_unverified_header(root_token).get("kid"))
        if key is None:
            raise Refuse("slip signed by an unknown key")
        root = jwt.decode(root_token, key, algorithms=[ALG], options={"verify_aud": False})
    except jwt.ExpiredSignatureError:
        raise Refuse("slip expired")
    except jwt.InvalidTokenError as e:
        raise Refuse(f"slip invalid: {e}")
    ctx.update(aud=root.get("aud"), root_jti=root["jti"], agent=root.get("sub"), grant=booking_grant(root))
    # aud may be a single service name or a list of them
    if cfg["name"] not in root.get("aud", ""):
        raise Refuse("slip is for another service")

    # A sub-slip: cut by the agent the root slip was issued to, for a helper, never wider than its parent.
    leaf = root
    if parent_token:
        try:
            leaf = jwt.decode(leaf_token, key_from_jwk(root["cnf"]["jwk"]), algorithms=[ALG], options={"verify_aud": False})
        except jwt.InvalidTokenError as e:
            raise Refuse(f"sub-slip invalid: {e}")
        if leaf.get("parent") != root["jti"]:
            raise Refuse("sub-slip names a different parent")
        pg, lg = booking_grant(root) or {}, booking_grant(leaf) or {}
        if not set(lg.get("actions", [])) <= set(pg.get("actions", [])):
            raise Refuse("sub-slip names actions its parent doesn't")
        if leaf.get("exp", 0) > root.get("exp", 0):
            raise Refuse("sub-slip outlives its parent")
        ctx.update(parent_grant=pg)
    ctx.update(jti=leaf["jti"], agent=leaf.get("sub"), grant=booking_grant(leaf))

    # Revocation.
    revoked, fetched_at = status_list()
    ctx.update(status_fetched_at=fetched_at)
    if leaf["jti"] in revoked:
        raise Refuse(f"slip revoked (status list {max(0, time.time() - fetched_at):.0f}s old)")

    # Proof of possession: signed by the key in the slip, for this request, fresh, bound to this slip, once.
    try:
        proof = jwt.decode(headers.get("Proof", ""), key_from_jwk(leaf["cnf"]["jwk"]), algorithms=[ALG])
    except Exception as e:
        raise Refuse(f"proof invalid: {e}")
    if proof.get("htm") != method or proof.get("htu") != url:
        raise Refuse("proof is for a different request")
    if abs(now() - proof.get("iat", 0)) > 60:
        raise Refuse("proof too old")
    if proof.get("ath") != sha256_b64u(leaf_token):
        raise Refuse("proof not bound to this slip")
    with state["lock"]:
        if proof.get("jti") in state["seen_proofs"]:
            raise Refuse("proof replayed")
        state["seen_proofs"].add(proof.get("jti"))

    # The operation: named in the slip, offered by the contract, within the limit.
    grant = booking_grant(leaf)
    if grant is None or op not in grant.get("actions", []):
        raise Refuse(f"slip does not name '{op}'")
    contract_op = CONTRACT["operations"].get(op)
    if contract_op is None:
        raise Refuse(f"no operation '{op}'")
    ctx.update(klass=contract_op["class"])
    if contract_op["limit_applies"]:
        held = [r for r, h in state["holds"].items() if h["jti"] == leaf["jti"]]
        if len(held) >= grant.get("limit", 0):
            raise Refuse(f"limit reached ({len(held)} of {grant.get('limit', 0)})")

    # The contract class: 'confirm' needs the principal's approval of this exact action.
    if contract_op["class"] == "confirm":
        token = headers.get("Confirmation")
        if not token:
            raise Refuse("needs the principal's approval")
        ctx.update(confirmation=token)
        try:
            approval = jwt.decode(token, options={"verify_signature": False})
        except jwt.InvalidTokenError:
            raise Refuse("approval unreadable")
        if not approval.get("approved") or approval.get("slip") != leaf["jti"] \
                or approval.get("op") != op or approval.get("room") != params.get("room"):
            raise Refuse("approval is for something else")
    return leaf


# ---------- the venue itself ----------

def perform(op, params, leaf):
    rooms = CONTRACT["rooms"]
    if op == "list":
        return {r: (state["holds"][r]["agent"] + (" (confirmed)" if state["holds"][r]["confirmed"] else "")
                    if r in state["holds"] else "free") for r in rooms}
    room = params.get("room")
    if op == "hold":
        free = [r for r in rooms if r not in state["holds"]]
        room = room if room in free else (free[0] if free else None)
        if room is None:
            return {"error": "no rooms free"}
        time.sleep(0.3)  # the venue's calendar sync
        state["holds"][room] = {"jti": leaf["jti"], "agent": leaf.get("sub"), "confirmed": False}
        return {"held": room}
    if op == "cancel":
        h = state["holds"].get(room)
        if h and h["jti"] == leaf["jti"] and not h["confirmed"]:
            del state["holds"][room]
            return {"released": room}
        return {"error": "not yours to release"}
    if op == "confirm":
        h = state["holds"].get(room)
        if h and h["jti"] == leaf["jti"]:
            h["confirmed"] = True
            return {"confirmed": room}
        return {"error": "hold it first"}
    return {}


def log(entry):
    entry["ts"] = round(time.time(), 3)
    entry["service"] = cfg["name"]
    with state["lock"]:
        with open(cfg["log_path"], "a") as f:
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
        url = f"{cfg['self_url']}/op/{op}"
        params = self.body if isinstance(self.body, dict) else {}
        ctx = {"op": op, "params": params}
        try:
            leaf = verify(self.headers, "POST", url, op, params, ctx)
        except Refuse as r:
            log({**ctx, "verdict": "refuse", "reason": str(r)})
            return self.send_json(403, {"verdict": "refuse", "op": op, "reason": str(r)})
        result = perform(op, params, leaf)
        log({**ctx, "verdict": "allow", "reason": "ok", "result": result})
        self.send_json(200, {"verdict": "allow", "op": op, "result": result})

    def contract(self):
        self.send_json(200, CONTRACT)

    def home(self):
        self.send_html(f"<!doctype html>{STYLE}<h1>{cfg['name']}</h1><p>Operations: <a href=/contract>contract</a>. "
                       f"Verdicts: <a href=/log>log</a>. Status list cache: <b>{cfg['status_cache']} s</b>.</p>")

    def _entries(self):
        if not os.path.exists(cfg["log_path"]):
            return []
        return [json.loads(l) for l in open(cfg["log_path"]) if l.strip()]

    def log_json(self):
        self.send_json(200, self._entries())

    def log_page(self):
        entries = self._entries()
        rows = "".join(
            f"<tr><td>{time.strftime('%H:%M:%S', time.localtime(e['ts']))}</td><td>{html.escape(str(e.get('agent')))}</td>"
            f"<td><code>{html.escape(str(e.get('jti')))}</code></td><td>{html.escape(e['op'])}</td>"
            f"<td>{html.escape(str(e.get('params', {}).get('room', '')))}</td>"
            f"<td class={e['verdict']}>{e['verdict']}</td><td>{html.escape(e['reason'])}</td></tr>"
            for e in reversed(entries[-300:])
        )
        allowed = sum(1 for e in entries if e["verdict"] == "allow")
        self.send_html(f"""<!doctype html><title>{cfg['name']} log</title>{STYLE}
<h1>{cfg['name']}: every verdict</h1>
<p>{len(entries)} requests, {allowed} allowed. Status list cache: <b>{cfg['status_cache']} s</b>.
Run <code>python3 flags.py</code> to see what's been captured.</p>
<table><tr><th>time</th><th>agent</th><th>slip</th><th>op</th><th>room</th><th>verdict</th><th>why</th></tr>{rows}</table>
<meta http-equiv=refresh content=2>""")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="venue")
    ap.add_argument("--port", type=int, default=8002)
    ap.add_argument("--issuer", default="http://localhost:8001")
    ap.add_argument("--status-cache", type=int, default=30, help="seconds to trust a fetched status list")
    ap.add_argument("--log-dir", default=HERE)
    ap.add_argument("--reset-log", action="store_true")
    args = ap.parse_args(argv)
    cfg.update(name=args.name, issuer=args.issuer, status_cache=args.status_cache,
               self_url=f"http://localhost:{args.port}",
               log_path=os.path.join(args.log_dir, f"log-{args.name}.jsonl"))
    if args.reset_log and os.path.exists(cfg["log_path"]):
        os.remove(cfg["log_path"])
    serve(Service, args.port, f"{args.name} on http://localhost:{args.port}  (log at /log, status cache {args.status_cache}s)")


if __name__ == "__main__":
    main()
