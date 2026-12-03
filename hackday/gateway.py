#!/usr/bin/env python3
"""The gateway: the shared rails every service plugs into and every agent goes through.

It loads every service in services/ (a contract.json and a handler.py each), and for every
request it checks, in order:

  1. the slip is signed by the person (or, for a helper's sub-slip, by the agent the parent slip was issued to)
  2. the slip names this service
  3. a sub-slip is never wider than its parent: same or fewer actions, same or lower use caps, no later expiry
  4. no slip in the chain has been revoked
  5. the request carries a fresh, single-use proof signed by the key the slip was issued to
  6. the slip names this operation, and its use cap isn't spent (counted across the whole delegation tree)
  7. a 'confirm' class operation carries the person's signed approval of exactly this request

Only then does the service's handler run. Every request, allowed or refused, is logged.
The service never sees a credential; it gets the person's name, the agent's name and its own store.

Run:   python3 gateway.py [--port 8002] [--issuer http://localhost:8001] [--status-cache 0]
Check: python3 gateway.py --check       validate every service in services/ and exit
"""

import argparse
import html
import importlib.util
import json
import os
import sys
import threading
import time

import jwt

from common import ALG, STYLE, Handler, http, key_from_jwk, now, params_hash, serve, sha256_b64u

HERE = os.path.dirname(os.path.abspath(__file__))
CLASSES = {"observe", "autonomous", "confirm"}

cfg = {"issuer": "http://localhost:8001", "status_cache": 0, "self_url": "http://localhost:8002",
       "log_path": os.path.join(HERE, "log-gateway.jsonl"), "services_dir": os.path.join(HERE, "services")}

state = {
    "services": {},                               # name -> {"contract": ..., "handler": module, "store": {}}
    "keys": {},                                   # kid -> person's public key
    "status": {"revoked": {}, "fetched_at": 0},
    "uses": {},                                   # (root_jti, service, op) -> count
    "seen_proofs": set(),
    "lock": threading.Lock(),
}
OP_LOCK = threading.Lock()   # one request at a time: checks and actions can't interleave


# ---------- loading services ----------

def validate_contract(name, c):
    errors = []
    if c.get("name") != name:
        errors.append(f"contract name '{c.get('name')}' must match its folder name '{name}'")
    ops = c.get("operations")
    if not isinstance(ops, dict) or not ops:
        errors.append("needs at least one operation")
        ops = {}
    for op, spec in ops.items():
        if spec.get("class") not in CLASSES:
            errors.append(f"operation '{op}': class must be one of {sorted(CLASSES)}")
        if not isinstance(spec.get("reversible"), bool):
            errors.append(f"operation '{op}': 'reversible' must be true or false")
        if spec.get("class") == "autonomous" and spec.get("reversible") is False:
            errors.append(f"operation '{op}': an irreversible operation can't be autonomous; make it 'confirm'")
        if not spec.get("what"):
            errors.append(f"operation '{op}': say in 'what' what it does")
    for step in c.get("moving_house", []):
        if step not in ops:
            errors.append(f"moving_house step '{step}' isn't an operation")
    return errors


def load_services(directory):
    loaded, problems = {}, {}
    for name in sorted(os.listdir(directory)):
        folder = os.path.join(directory, name)
        if not os.path.isdir(folder) or name.startswith((".", "_")):
            continue
        try:
            contract = json.load(open(os.path.join(folder, "contract.json")))
            errors = validate_contract(name, contract)
            spec = importlib.util.spec_from_file_location(f"service_{name.replace('-', '_')}", os.path.join(folder, "handler.py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if not callable(getattr(module, "handle", None)):
                errors.append("handler.py needs a function handle(op, params, ctx)")
        except Exception as e:
            errors = [f"{type(e).__name__}: {e}"]
        if errors:
            problems[name] = errors
        else:
            loaded[name] = {"contract": contract, "handler": module, "store": {}}
    return loaded, problems


# ---------- trust inputs ----------

def person_key(kid):
    if kid not in state["keys"]:
        code, jwks = http("GET", cfg["issuer"] + "/keys")
        if code == 200:
            for k in jwks["keys"]:
                state["keys"][k["kid"]] = key_from_jwk(k)
    return state["keys"].get(kid)


def status_list():
    if time.time() - state["status"]["fetched_at"] >= cfg["status_cache"]:
        code, body = http("GET", cfg["issuer"] + "/status")
        if code == 200:
            state["status"] = {"revoked": body.get("revoked", {}), "fetched_at": round(time.time(), 3)}
    return state["status"]["revoked"], state["status"]["fetched_at"]


def grant_for(slip, service):
    return next((g for g in slip.get("authorization_details", []) if g.get("service") == service), None)


def names(aud):
    return aud if isinstance(aud, list) else [aud]


# ---------- the checks ----------

class Refuse(Exception):
    pass


def verify(headers, url, service, op, params, ctx):
    auth = headers.get("Authorization", "")
    if not auth.startswith("Slip "):
        raise Refuse("no slip presented")
    leaf_token = auth[5:].strip()
    parent_token = headers.get("Parent")
    root_token = parent_token or leaf_token

    # 1. The person's slip.
    try:
        key = person_key(jwt.get_unverified_header(root_token).get("kid"))
        if key is None:
            raise Refuse("slip signed by an unknown key")
        root = jwt.decode(root_token, key, algorithms=[ALG], options={"verify_aud": False})
    except jwt.ExpiredSignatureError:
        raise Refuse("slip expired")
    except jwt.InvalidTokenError as e:
        raise Refuse(f"slip invalid: {e}")
    ctx.update(person=root.get("iss", "").split(":", 1)[-1], root_jti=root["jti"], agent=root.get("sub"))

    # 2. For this service.
    if service not in names(root.get("aud")) or grant_for(root, service) is None:
        raise Refuse(f"slip doesn't name {service}")

    # 3. A helper's sub-slip, never wider than its parent.
    leaf = root
    if parent_token:
        try:
            leaf = jwt.decode(leaf_token, key_from_jwk(root["cnf"]["jwk"]), algorithms=[ALG], options={"verify_aud": False})
        except jwt.ExpiredSignatureError:
            raise Refuse("sub-slip expired")
        except jwt.InvalidTokenError as e:
            raise Refuse(f"sub-slip invalid: {e}")
        if leaf.get("parent") != root["jti"]:
            raise Refuse("sub-slip names a different parent")
        if leaf.get("exp", 0) > root.get("exp", 0):
            raise Refuse("sub-slip outlives its parent")
        for g in leaf.get("authorization_details", []):
            pg = grant_for(root, g.get("service"))
            if pg is None:
                raise Refuse(f"sub-slip names {g.get('service')}, its parent doesn't")
            if not set(g.get("actions", [])) <= set(pg.get("actions", [])):
                raise Refuse("sub-slip names actions its parent doesn't")
            for a, cap in (g.get("max_uses") or {}).items():
                parent_cap = (pg.get("max_uses") or {}).get(a)
                if parent_cap is not None and cap > parent_cap:
                    raise Refuse(f"sub-slip allows more uses of '{a}' than its parent")
        if service not in names(leaf.get("aud")) or grant_for(leaf, service) is None:
            raise Refuse(f"sub-slip doesn't name {service}")
        ctx.update(agent=leaf.get("sub"), parent_agent=root.get("sub"))
    ctx.update(jti=leaf["jti"])

    # 4. Nothing in the chain revoked.
    revoked, fetched_at = status_list()
    for j in {leaf["jti"], root["jti"]}:
        if j in revoked:
            raise Refuse(f"slip revoked (checked {max(0, time.time() - fetched_at):.0f}s ago)")

    # 5. Proof of possession.
    try:
        proof = jwt.decode(headers.get("Proof", ""), key_from_jwk(leaf["cnf"]["jwk"]), algorithms=[ALG])
    except Exception as e:
        raise Refuse(f"proof invalid: {e}")
    if proof.get("htm") != "POST" or proof.get("htu") != url:
        raise Refuse("proof is for a different request")
    if abs(now() - proof.get("iat", 0)) > 60:
        raise Refuse("proof too old")
    if proof.get("ath") != sha256_b64u(leaf_token):
        raise Refuse("proof not bound to this slip")
    if proof.get("jti") in state["seen_proofs"]:
        raise Refuse("proof replayed")
    state["seen_proofs"].add(proof.get("jti"))

    # 6. The operation, and its use cap across the whole tree.
    contract = state["services"][service]["contract"]
    spec = contract["operations"].get(op)
    if spec is None:
        raise Refuse(f"{service} has no operation '{op}'")
    ctx.update(klass=spec["class"])
    leaf_grant = grant_for(leaf, service)
    if op not in leaf_grant.get("actions", []):
        raise Refuse(f"slip doesn't name '{op}' at {service}")
    # Caps count across the whole tree: helpers can't multiply what their parent was given.
    counters = []
    for slip, grant in ((root, grant_for(root, service)), (leaf, leaf_grant)):
        cap = (grant.get("max_uses") or {}).get(op)
        k = (slip["jti"], service, op)
        if cap is not None and state["uses"].get(k, 0) >= cap:
            who = "this slip" if slip is root else "this sub-slip"
            raise Refuse(f"'{op}' used up for {who} ({state['uses'].get(k, 0)} of {cap})")
        counters.append(k)

    # 7. 'confirm' needs the person's approval of exactly this request.
    if spec["class"] == "confirm":
        token = headers.get("Confirmation")
        if not token:
            raise Refuse("needs the person's approval")
        try:
            approval = jwt.decode(token, person_key(jwt.get_unverified_header(token).get("kid")), algorithms=[ALG])
        except Exception:
            raise Refuse("approval not signed by the person")
        if (approval.get("slip"), approval.get("service"), approval.get("op"), approval.get("params")) != \
                (leaf["jti"], service, op, params_hash(params)):
            raise Refuse("approval is for a different request")
        if approval.get("jti") in state["seen_proofs"]:
            raise Refuse("approval already used")
        state["seen_proofs"].add(approval.get("jti"))
    return set(counters)


# ---------- the gateway ----------

def log(entry):
    entry["ts"] = round(time.time(), 3)
    with state["lock"]:
        with open(cfg["log_path"], "a") as f:
            f.write(json.dumps(entry) + "\n")


def entries():
    if not os.path.exists(cfg["log_path"]):
        return []
    return [json.loads(l) for l in open(cfg["log_path"]) if l.strip()]


class Gateway(Handler):
    routes = {
        ("POST", "/svc/"): "do_op",
        ("GET", "/services"): "get_services",
        ("GET", "/log"): "log_page",
        ("GET", "/log.json"): "log_json",
        ("GET", "/"): "home",
    }

    def do_op(self):
        service, _, op = self.tail.partition("/")
        params = self.body if isinstance(self.body, dict) else {}
        ctx = {"service": service, "op": op, "params": params}
        if service not in state["services"]:
            log({**ctx, "verdict": "refuse", "reason": "no such service"})
            return self.send_json(404, {"verdict": "refuse", "reason": f"no service '{service}'"})
        url = f"{cfg['self_url']}/svc/{service}/{op}"
        with OP_LOCK:
            try:
                counters = verify(self.headers, url, service, op, params, ctx)
            except Refuse as r:
                log({**ctx, "verdict": "refuse", "reason": str(r)})
                return self.send_json(403, {"verdict": "refuse", "service": service, "op": op, "reason": str(r)})
            svc = state["services"][service]
            try:
                result = svc["handler"].handle(op, params, {"person": ctx["person"], "agent": ctx["agent"],
                                                            "slip": ctx["jti"], "store": svc["store"]})
            except Exception as e:
                result = {"error": f"service failed: {type(e).__name__}: {e}"}
            if not (isinstance(result, dict) and "error" in result):
                for k in counters:
                    state["uses"][k] = state["uses"].get(k, 0) + 1
        log({**ctx, "verdict": "allow", "reason": "ok", "result": result})
        self.send_json(200, {"verdict": "allow", "service": service, "op": op, "result": result})

    def get_services(self):
        self.send_json(200, {n: s["contract"] for n, s in state["services"].items()})

    def log_json(self):
        es = entries()
        for k in ("person", "service", "agent"):
            if self.query.get(k):
                es = [e for e in es if e.get(k) == self.query[k]]
        self.send_json(200, es)

    def home(self):
        rows = ""
        for n, s in state["services"].items():
            ops = ", ".join(f"{html.escape(o)} <small>({v['class']})</small>" for o, v in s["contract"]["operations"].items())
            rows += (f"<tr><td><b>{html.escape(n)}</b></td><td>{html.escape(s['contract'].get('description', ''))}</td>"
                     f"<td>{ops}</td></tr>")
        self.send_html(f"""<!doctype html><title>Gateway</title>{STYLE}<h1>Gateway</h1>
<p>{len(state['services'])} services on the rails. <a href=/log>Every verdict</a> · <a href=/services>contracts (JSON)</a></p>
<table><tr><th>service</th><th>what it is</th><th>operations (class)</th></tr>{rows}</table>""")

    def log_page(self):
        es = entries()
        rows = "".join(
            f"<tr><td>{time.strftime('%H:%M:%S', time.localtime(e['ts']))}</td><td>{html.escape(str(e.get('person', '')))}</td>"
            f"<td>{html.escape(str(e.get('agent', '')))}</td><td>{html.escape(e['service'])}</td><td>{html.escape(e['op'])}</td>"
            f"<td class={e['verdict']}>{e['verdict']}</td><td>{html.escape(e['reason'])}</td></tr>"
            for e in reversed(es[-300:]))
        self.send_html(f"""<!doctype html><title>Gateway log</title>{STYLE}<h1>Every verdict</h1>
<p>{len(es)} requests, {sum(e['verdict'] == 'allow' for e in es)} allowed, across {len(state['services'])} services.</p>
<table><tr><th>time</th><th>person</th><th>agent</th><th>service</th><th>op</th><th>verdict</th><th>why</th></tr>{rows}</table>
<meta http-equiv=refresh content=2>""")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8002)
    ap.add_argument("--issuer", default="http://localhost:8001")
    ap.add_argument("--status-cache", type=int, default=0, help="seconds to trust a fetched revocation list (0 = check every request)")
    ap.add_argument("--services", default=os.path.join(HERE, "services"))
    ap.add_argument("--log-dir", default=HERE)
    ap.add_argument("--reset-log", action="store_true")
    ap.add_argument("--check", action="store_true", help="validate every service and exit")
    args = ap.parse_args(argv)

    loaded, problems = load_services(args.services)
    for name, errs in problems.items():
        print(f"  service '{name}' NOT loaded:")
        for e in errs:
            print(f"    - {e}")
    for name in loaded:
        print(f"  service '{name}' loaded")
    if args.check:
        sys.exit(1 if problems else 0)

    state["services"] = loaded
    cfg.update(issuer=args.issuer, status_cache=args.status_cache, self_url=f"http://localhost:{args.port}",
               log_path=os.path.join(args.log_dir, "log-gateway.jsonl"))
    if args.reset_log and os.path.exists(cfg["log_path"]):
        os.remove(cfg["log_path"])
    serve(Gateway, args.port, f"Gateway on http://localhost:{args.port} with {len(loaded)} services")


if __name__ == "__main__":
    main()
