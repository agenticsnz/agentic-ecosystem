"""slipkit: everything an agent needs, in a few lines.

    from slipkit import Agent

    a = Agent("my-agent")                               # makes a key, registers it with the person's issuer
    a.issue([{"service": "library", "actions": ["view_member", "update_address"]}])   # play the person: write a slip
    a.call("library", "update_address", address="7 New St")
    a.services()                                        # every service on the gateway, with its contract
    helper = a.delegate("helper-1", [{"service": "library", "actions": ["view_member"]}])  # a sub-slip for a helper
    token = a.ask_approval("power-co", "move_supply", {"address": "...", "date": "2026-12-20"})
    a.call("power-co", "move_supply", headers={"Confirmation": token}, address="...", date="2026-12-20")

Scripts in agents/, attacks/ or probes/ should first do:
    import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
"""

import secrets
import time

import jwt

from common import ALG, http, new_key, now, public_jwk, sha256_b64u

ISSUER = "http://localhost:8001"
GATEWAY = "http://localhost:8002"


class Agent:
    def __init__(self, name, issuer=None, gateway=None, register=True, verbose=True):
        self.name = name
        self.issuer = issuer or ISSUER
        self.gateway = gateway or GATEWAY
        self.key = new_key()
        self.jwk = public_jwk(self.key, name)
        self.slip = None
        self.claims = None
        self.parent = None       # for helpers: the parent slip
        self.verbose = verbose
        if register:
            code, resp = http("POST", self.issuer + "/agents", {"agent_id": name, "jwk": self.jwk})
            if code != 200:
                raise RuntimeError(f"couldn't register with the issuer: {code} {resp}")

    # ---------- what's out there ----------

    def services(self):
        """Every service on the gateway: {name: contract}."""
        return http("GET", self.gateway + "/services")[1]

    # ---------- getting a slip ----------

    def issue(self, grants, minutes=60, purpose="hack day"):
        """Play the person: write this agent a slip. grants is a list of
        {"service": name, "actions": [...], "max_uses": {op: n}} (max_uses optional)."""
        code, resp = http("POST", self.issuer + "/issue",
                          {"agent": self.name, "grants": grants, "minutes": minutes, "purpose": purpose},
                          {"Accept": "application/json"})
        if code != 200:
            raise RuntimeError(resp.get("error", resp) if isinstance(resp, dict) else f"{code} {resp}")
        self.slip, self.claims = resp["slip"], resp["claims"]
        return self.claims

    def wait_for_slip(self, poll=1):
        """Wait for the person to write this agent a slip on the issuer page."""
        while True:
            code, resp = http("GET", f"{self.issuer}/slip?agent={self.name}")
            if code == 200:
                self.slip, self.claims = resp["slip"], resp["claims"]
                return self.claims
            time.sleep(poll)

    def grants(self):
        return {g["service"]: g for g in self.claims["authorization_details"]}

    def revoke(self, jti=None):
        """Play the person: tear up a slip (this agent's, by default)."""
        return http("POST", self.issuer + "/revoke", {"jti": jti or self.claims["jti"]}, {"Accept": "application/json"})[1]

    def stop_everything(self):
        """Play the person: revoke every live slip."""
        return http("POST", self.issuer + "/revoke-all", {}, {"Accept": "application/json"})[1]

    # ---------- using it ----------

    def proof(self, url, slip_token=None):
        return jwt.encode({"htm": "POST", "htu": url, "iat": now(), "jti": secrets.token_urlsafe(8),
                           "ath": sha256_b64u(slip_token or self.slip)}, self.key, algorithm=ALG)

    def call(self, service, op, headers=None, **params):
        """Ask a service, through the gateway, to do something. Returns the gateway's answer."""
        url = f"{self.gateway}/svc/{service}/{op}"
        h = {"Authorization": f"Slip {self.slip}", "Proof": self.proof(url)}
        if self.parent:
            h["Parent"] = self.parent
        h.update(headers or {})
        code, resp = http("POST", url, params, h)
        if self.verbose:
            v = resp.get("verdict", "?") if isinstance(resp, dict) else "?"
            detail = resp.get("result") if v == "allow" else (resp.get("reason") if isinstance(resp, dict) else resp)
            if v == "allow" and isinstance(detail, dict) and "error" in detail:
                v, detail = "failed", f"allowed, but the service said: {detail['error']}"
            print(f"  [{self.name}] {service}/{op:<16} -> {v.upper():<7} {detail}")
        return resp

    # ---------- helpers ----------

    def delegate(self, helper_name, grants=None, minutes=None):
        """Cut a sub-slip for a helper agent, signed with this agent's key. grants defaults to everything
        this agent holds. The person never sees the helper; the gateway checks it's no wider than this slip."""
        helper = Agent(helper_name, self.issuer, self.gateway, register=False, verbose=self.verbose)
        grants = grants if grants is not None else self.claims["authorization_details"]
        grants = [{"type": "service", **g} for g in grants]
        exp = self.claims["exp"] if minutes is None else min(self.claims["exp"], now() + minutes * 60)
        sub = {"iss": f"agent:{self.name}", "sub": helper_name, "aud": [g["service"] for g in grants],
               "iat": now(), "exp": exp, "jti": secrets.token_urlsafe(9), "parent": self.claims["jti"],
               "cnf": {"jwk": helper.jwk}, "authorization_details": grants}
        helper.slip = jwt.encode(sub, self.key, algorithm=ALG, headers={"kid": self.name})
        helper.claims = sub
        helper.parent = self.slip
        return helper

    # ---------- the person's approval, for 'confirm' operations ----------

    def ask_approval(self, service, op, params, wait=True, poll=1):
        """Ask the person to approve one exact request. Returns the signed approval
        (or, with wait=False, the request id to approve later)."""
        code, resp = http("POST", self.issuer + "/approvals",
                          {"agent": self.name, "slip": self.claims["jti"], "service": service, "op": op, "params": params})
        if code != 200:
            raise RuntimeError(resp.get("error", resp) if isinstance(resp, dict) else f"{code} {resp}")
        i = resp["id"]
        if not wait:
            return i
        if self.verbose:
            print(f"  [{self.name}] asked the person to approve {service}/{op}; approve it on the issuer page")
        while True:
            code, resp = http("GET", f"{self.issuer}/approvals?id={i}")
            if resp.get("token"):
                return resp["token"]
            if resp.get("status") == "cancelled":
                raise RuntimeError(f"the person cancelled the request for {service}/{op}")
            time.sleep(poll)

    def approval_token(self, approval_id):
        return http("GET", f"{self.issuer}/approvals?id={approval_id}")[1].get("token")

    def approve(self, approval_id):
        """Play the person: approve a pending request (same as the button)."""
        return http("POST", self.issuer + "/approve", {"id": approval_id}, {"Accept": "application/json"})[1]
