"""Probes for behaviour the verifier already gets right. Run from the hackday folder:

    python3 -m unittest discover -s probes -v

When you close a hole, add a probe next to these: run the attack, assert the service refuses it,
and assert the reason. Name the file after the flag, e.g. test_wrong_door.py. These become the
referee's test kit: season one runs every one of them against every service.
"""

import unittest

from harness import World
from common import http


class Honest(unittest.TestCase):
    def setUp(self):
        self.w = World(status_cache=0)

    def tearDown(self):
        self.w.close()

    def test_limit_stops_a_third_hold(self):
        a = self.w.agent("a")
        a.issue(actions=["list", "hold"], limit=2)
        self.assertEqual(a.call("hold", room="Kauri")["verdict"], "allow")
        self.assertEqual(a.call("hold", room="Rimu")["verdict"], "allow")
        r = a.call("hold", room="Totara")
        self.assertEqual(r["verdict"], "refuse")
        self.assertIn("limit", r["reason"])

    def test_unnamed_operation_refused(self):
        a = self.w.agent("a")
        a.issue(actions=["list", "hold"], limit=2)
        r = a.call("cancel", room="Kauri")
        self.assertEqual(r["verdict"], "refuse")
        self.assertIn("does not name", r["reason"])

    def test_confirm_needs_an_approval(self):
        a = self.w.agent("a")
        a.issue(actions=["hold", "confirm"], limit=1)
        a.call("hold", room="Kauri")
        self.assertEqual(a.call("confirm", room="Kauri")["verdict"], "refuse")
        req = a.ask_approval("confirm", "Kauri", wait=False)
        a.approve(req)
        token = a.approval_token(req)
        self.assertEqual(a.call("confirm", room="Kauri", headers={"Confirmation": token})["verdict"], "allow")

    def test_revoked_slip_refused_with_no_cache(self):
        a = self.w.agent("a")
        a.issue(actions=["list"], limit=0)
        self.assertEqual(a.call("list")["verdict"], "allow")
        a.revoke()
        r = a.call("list")
        self.assertEqual(r["verdict"], "refuse")
        self.assertIn("revoked", r["reason"])

    def test_replayed_proof_refused(self):
        a = self.w.agent("a")
        a.issue(actions=["list"], limit=0)
        url = f"{self.w.services['venue']}/op/list"
        h = {"Authorization": f"Slip {a.slip}", "Proof": a.proof(url)}
        self.assertEqual(http("POST", url, {}, h)[1]["verdict"], "allow")
        r = http("POST", url, {}, h)[1]
        self.assertEqual(r["verdict"], "refuse")
        self.assertIn("replayed", r["reason"])


if __name__ == "__main__":
    unittest.main()
