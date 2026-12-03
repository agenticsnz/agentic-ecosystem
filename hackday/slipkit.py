"""slipkit: everything an agent (or an attacker) needs, in a few lines.

    from slipkit import Agent

    a = Agent("agent-a")             # makes a key, registers it with the issuer
    a.issue(actions=["list", "hold"], limit=2)   # play the principal: write a slip for this agent
    a.call("hold", room="Kauri")     # -> {"verdict": "allow", ...}
    helper = a.delegate("helper-1", actions=["hold"], limit=1)   # cut a sub-slip for a helper agent
    helper.call("hold", room="Rimu")
    a.revoke()                       # play the principal: tear up the slip

Scripts that import this from attacks/ or probes/ should first do:
    import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""

import secrets
import time

import jwt

from common import ALG, http, new_key, now, public_jwk, sha256_b64u

ISSUER = "http://localhost:8001"
SERVICES = {"venue": "http://localhost:8002", "venue-annex": "http://localhost:8003"}


class Agent:
    def __init__(self, name, issuer=None, services=None, register=True, verbose=True):
        self.name = name
        self.issuer = issuer or ISSUER
        self.services = services or dict(SERVICES)
        self.key = new_key()
        self.jwk = public_jwk(self.key, name)
        self.slip = None        # the token
        self.claims = None
        self.parent = None      # for helpers: the parent slip token
        self.verbose = verbose
        if register:
            code, resp = http("POST", self.issuer + "/agents", {"agent_id": name, "jwk": self.jwk})
            if code != 200:
                raise RuntimeError(f"could not register with issuer: {code} {resp}")

    # ---------- getting a slip ----------

    def issue(self, actions=("list", "hold"), limit=2, aud="venue", minutes=60, purpose="hack day"):
        """Play the principal: write this agent a slip. Same as the issuer page's form."""
        code, resp = http("POST", self.issuer + "/issue",
                          {"agent": self.name, "aud": aud, "actions": list(actions), "limit": limit,
                           "minutes": minutes, "purpose": purpose}, {"Accept": "application/json"})
        if code != 200:
            raise RuntimeError(f"issue failed: {code} {resp}")
        self.slip, self.claims = resp["slip"], resp["claims"]
        return self.claims

    def wait_for_slip(self, poll=1):
        """Wait for a human to write a slip on the issuer page."""
        while True:
            code, resp = http("GET", f"{self.issuer}/slip?agent={self.name}")
            if code == 200:
                self.slip, self.claims = resp["slip"], resp["claims"]
                return self.claims
            time.sleep(poll)

    def revoke(self, jti=None):
        """Play the principal: tear up a slip (this agent's, by default)."""
        jti = jti or self.claims["jti"]
        code, resp = http("POST", self.issuer + "/revoke", {"jti": jti}, {"Accept": "application/json"})
        return resp

    # ---------- using it ----------

    def proof(self, url, slip_token=None):
        return jwt.encode({"htm": "POST", "htu": url, "iat": now(), "jti": secrets.token_urlsafe(8),
                           "ath": sha256_b64u(slip_token or self.slip)}, self.key, algorithm=ALG)

    def call(self, op, service=None, headers=None, **params):
        """Ask a service to do something. Returns the service's JSON answer."""
        service = service or (self.claims or {}).get("aud", "venue")
        base = self.services.get(service, service)
        url = f"{base}/op/{op}"
        h = {"Authorization": f"Slip {self.slip}", "Proof": self.proof(url)}
        if self.parent:
            h["Parent"] = self.parent
        h.update(headers or {})
        code, resp = http("POST", url, params, h)
        if self.verbose:
            v = resp.get("verdict", "?") if isinstance(resp, dict) else "?"
            detail = resp.get("result") if v == "allow" else (resp.get("reason") if isinstance(resp, dict) else resp)
            print(f"  [{self.name}] {op:<8} {str(params.get('room', '')):<7} -> {v.upper():<7} {detail}")
        return resp

    # ---------- helpers ----------

    def delegate(self, helper_name, actions=None, limit=None, minutes=None, **extra_claims):
        """Cut a sub-slip for a new helper agent, signed with this agent's key.
        Returns the helper, ready to call(). The helper is not registered with the issuer:
        the principal never sees it."""
        g = self.claims["authorization_details"][0]
        helper = Agent(helper_name, self.issuer, self.services, register=False, verbose=self.verbose)
        exp = self.claims["exp"] if minutes is None else min(self.claims["exp"], now() + minutes * 60)
        sub = {
            "iss": f"agent:{self.name}",
            "sub": helper_name,
            "aud": self.claims["aud"],
            "iat": now(),
            "exp": exp,
            "jti": secrets.token_urlsafe(9),
            "parent": self.claims["jti"],
            "cnf": {"jwk": helper.jwk},
            "authorization_details": [{
                "type": "booking", "service": g["service"],
                "actions": list(actions if actions is not None else g["actions"]),
                "limit": g["limit"] if limit is None else limit,
            }],
        }
        sub.update(extra_claims)
        helper.slip = jwt.encode(sub, self.key, algorithm=ALG, headers={"kid": self.name})
        helper.claims = sub
        helper.parent = self.slip
        return helper

    # ---------- the principal's approval for 'confirm' ----------

    def ask_approval(self, op, room, wait=True, poll=1):
        """Ask the principal to approve one 'confirm' class action. Returns the signed approval."""
        code, resp = http("POST", self.issuer + "/approvals",
                          {"agent": self.name, "slip": self.claims["jti"], "op": op, "room": room})
        i = resp["id"]
        if self.verbose:
            print(f"  [{self.name}] asked the principal to approve {op} {room}; approve it on the issuer page")
        while wait:
            code, resp = http("GET", f"{self.issuer}/approvals?id={i}")
            if resp.get("status") == "approved":
                return resp["token"]
            time.sleep(poll)
        return i

    def approve(self, approval_id):
        """Play the principal: approve a pending request (same as the button)."""
        return http("POST", self.issuer + "/approve", {"id": approval_id}, {"Accept": "application/json"})[1]

    def approval_token(self, approval_id):
        """The signed approval, once the principal has approved; None before that."""
        return http("GET", f"{self.issuer}/approvals?id={approval_id}")[1].get("token")
