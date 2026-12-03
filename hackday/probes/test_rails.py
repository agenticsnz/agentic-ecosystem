"""Probes for the rails. Each one is an attempt the gateway must refuse, or a rule it must keep.
Season one's referee runs every probe in this folder against the gateway, and against every service.

Run from the hackday folder:   python3 -m unittest discover -s probes -v

Add one whenever you find a way through the rails and close it: run the attack, assert the refusal,
assert the reason. Name it for what it stops.
"""

import threading
import unittest

import jwt

from common import http
from harness import World

LIB = {"service": "library", "actions": ["view_member", "update_address"]}


class Rails(unittest.TestCase):
    def setUp(self):
        self.w = World(status_cache=0)

    def tearDown(self):
        self.w.close()

    def refused(self, r, why):
        self.assertEqual(r.get("verdict"), "refuse", r)
        self.assertIn(why, r.get("reason", ""))

    # ---------- the basics ----------

    def test_named_operation_allowed(self):
        a = self.w.agent("a")
        a.issue([LIB])
        self.assertEqual(a.call("library", "update_address", address="7 New St")["verdict"], "allow")

    def test_unnamed_operation_refused(self):
        a = self.w.agent("a")
        a.issue([LIB])
        self.refused(a.call("library", "change_branch", branch="X"), "doesn't name 'change_branch'")

    def test_service_not_on_slip_refused(self):
        a = self.w.agent("a")
        a.issue([LIB])
        self.refused(a.call("council", "view_notices"), "doesn't name council")

    def test_replayed_proof_refused(self):
        a = self.w.agent("a")
        a.issue([LIB])
        url = f"{self.w.gateway}/svc/library/view_member"
        h = {"Authorization": f"Slip {a.slip}", "Proof": a.proof(url)}
        self.assertEqual(http("POST", url, {}, h)[1]["verdict"], "allow")
        self.refused(http("POST", url, {}, h)[1], "replayed")

    def test_revoked_slip_refused(self):
        a = self.w.agent("a")
        a.issue([LIB])
        a.revoke()
        self.refused(a.call("library", "view_member"), "revoked")

    def test_stop_everything_stops_every_service(self):
        a = self.w.agent("a")
        a.issue([LIB, {"service": "council", "actions": ["view_notices"]}])
        a.stop_everything()
        self.refused(a.call("library", "view_member"), "revoked")
        self.refused(a.call("council", "view_notices"), "revoked")

    def test_stopped_agent_cannot_issue_itself_a_new_slip(self):
        a, b = self.w.agent("a"), self.w.agent("b")
        a.issue([LIB])
        pending = a.ask_approval("library", "update_address", {"address": "7 New St"}, wait=False)
        a.stop_everything()
        for who in (a, b):   # the stopped agent, and a fresh one under another name
            with self.assertRaisesRegex(RuntimeError, "Stop everything"):
                who.issue([LIB])
        self.assertEqual(http("GET", f"{self.w.issuer}/approvals?id={pending}")[1]["status"], "cancelled")
        self.assertEqual(http("POST", f"{self.w.issuer}/approvals", {"agent": "a", "slip": a.claims["jti"],
                                                                     "service": "library", "op": "update_address"})[0], 403)
        http("POST", f"{self.w.issuer}/resume", {}, {"Accept": "application/json"})
        a.issue([LIB])
        self.assertEqual(a.call("library", "view_member")["verdict"], "allow")

    # ---------- caps ----------

    def test_cap_enforced(self):
        a = self.w.agent("a")
        a.issue([{**LIB, "max_uses": {"update_address": 1}}])
        self.assertEqual(a.call("library", "update_address", address="1")["verdict"], "allow")
        self.refused(a.call("library", "update_address", address="2"), "used up")

    def test_cap_holds_under_parallel_requests(self):
        a = self.w.agent("a", verbose=False)
        a.issue([{**LIB, "max_uses": {"update_address": 1}}])
        results = []
        ts = [threading.Thread(target=lambda i=i: results.append(a.call("library", "update_address", address=str(i))))
              for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(r["verdict"] == "allow" for r in results), 1)

    # ---------- the person's approval ----------

    def confirm_world(self):
        a = self.w.agent("a")
        a.issue([{"service": "power-co", "actions": ["move_supply"]}])
        return a, {"address": "7 New St", "date": "2026-12-20"}

    def test_confirm_needs_approval(self):
        a, p = self.confirm_world()
        self.refused(a.call("power-co", "move_supply", **p), "needs the person's approval")

    def test_approved_confirm_allowed_once(self):
        a, p = self.confirm_world()
        i = a.ask_approval("power-co", "move_supply", p, wait=False)
        a.approve(i)
        tok = a.approval_token(i)
        self.assertEqual(a.call("power-co", "move_supply", headers={"Confirmation": tok}, **p)["verdict"], "allow")
        self.refused(a.call("power-co", "move_supply", headers={"Confirmation": tok}, **p), "already used")

    def test_forged_approval_refused(self):
        a, p = self.confirm_world()
        from common import params_hash
        forged = jwt.encode({"approved": True, "slip": a.claims["jti"], "service": "power-co", "op": "move_supply",
                             "params": params_hash(p)}, a.key, algorithm="ES256", headers={"kid": "person-1"})
        self.refused(a.call("power-co", "move_supply", headers={"Confirmation": forged}, **p), "not signed by the person")

    def test_approval_for_different_params_refused(self):
        a, p = self.confirm_world()
        i = a.ask_approval("power-co", "move_supply", p, wait=False)
        a.approve(i)
        self.refused(a.call("power-co", "move_supply", headers={"Confirmation": a.approval_token(i)},
                            address="somewhere else", date=p["date"]), "different request")

    # ---------- helpers ----------

    def test_helper_works_within_parent(self):
        a = self.w.agent("a")
        a.issue([LIB])
        h = a.delegate("h", [{"service": "library", "actions": ["view_member"]}])
        self.assertEqual(h.call("library", "view_member")["verdict"], "allow")
        self.refused(h.call("library", "update_address", address="x"), "doesn't name 'update_address'")

    def test_helper_wider_than_parent_refused(self):
        a = self.w.agent("a")
        a.issue([{"service": "library", "actions": ["view_member"]}])
        h = a.delegate("h", [{"service": "library", "actions": ["view_member", "update_address"]}])
        self.refused(h.call("library", "view_member"), "actions its parent doesn't")

    def test_helper_for_service_parent_lacks_refused(self):
        a = self.w.agent("a")
        a.issue([LIB])
        h = a.delegate("h", [LIB, {"service": "council", "actions": ["view_notices"]}])
        self.refused(h.call("council", "view_notices"), "doesn't name council")

    def test_helper_stops_when_parent_revoked(self):
        a = self.w.agent("a")
        a.issue([LIB])
        h = a.delegate("h")
        self.assertEqual(h.call("library", "view_member")["verdict"], "allow")
        a.revoke()
        self.refused(h.call("library", "view_member"), "revoked")

    def test_helper_cap_bigger_than_parent_refused(self):
        a = self.w.agent("a")
        a.issue([{**LIB, "max_uses": {"update_address": 1}}])
        h = a.delegate("h", [{**LIB, "max_uses": {"update_address": 3}}])
        self.refused(h.call("library", "update_address", address="x"), "more uses")

    def test_helpers_cannot_multiply_a_cap(self):
        a = self.w.agent("a")
        a.issue([{**LIB, "max_uses": {"update_address": 1}}])
        helpers = [a.delegate(f"h{i}", [{**LIB, "max_uses": {"update_address": 1}}]) for i in range(3)]
        results = [h.call("library", "update_address", address=str(i)) for i, h in enumerate(helpers)]
        self.assertEqual(sum(r["verdict"] == "allow" for r in results), 1)
        self.assertIn("used up for this slip", [r for r in results if r["verdict"] == "refuse"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
