"""End-to-end fee settlement on disposable SQLite databases, including a cold restart."""

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlparse

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import ElicitResult

from read_as_delegate import make_proof


def csrf(html):
    return re.search('name="csrf" value="([^"]+)"', html)[1]


def login(client, resource, scope, setup=None):
    callback = "http://127.0.0.1:9031/callback"
    registered = client.post("/register", json={"redirect_uris": [callback], "client_name": "Fee demo",
        "token_endpoint_auth_method": "none", "scope": scope}).raise_for_status().json()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe()
    url = client.get("/authorize", params=dict(client_id=registered["client_id"], scope=scope,
        redirect_uri=callback, response_type="code", resource=resource, code_challenge_method="S256",
        code_challenge=challenge, state=state)).headers["location"]
    fields = {"setup": setup} if setup else {"user": "alex", "password": "demo-alex"}
    response = client.post(url, data={**fields, "csrf": csrf(client.get(url).text)})
    if response.status_code == 400 and setup:
        return None
    redirect = response.headers["location"]
    result = parse_qs(urlparse(redirect).query)
    assert result["state"] == [state]
    tokens = client.post("/token", data=dict(client_id=registered["client_id"], code=result["code"][0],
        code_verifier=verifier, redirect_uri=callback, resource=resource,
        grant_type="authorization_code")).raise_for_status().json()
    return (tokens, registered["client_id"]) if setup else tokens["access_token"]


async def call(url, token, tool, args, review=None):
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token}, trust_env=False) as client:
        async with streamable_http_client(url, http_client=client) as (reader, writer, _):
            async with ClientSession(reader, writer, elicitation_callback=review) as session:
                await session.initialize()
                return await session.call_tool(tool, args)


class FeePayment(unittest.TestCase):
    def test_restart_and_retry(self):
        with tempfile.TemporaryDirectory() as data:
            procs = []
            urls = {}
            admin = secrets.token_urlsafe()

            def stop():
                while procs:
                    process = procs.pop()
                    process.terminate()
                    process.wait(timeout=10)

            def start():
                for org in ("library", "bank", "power"):
                    if org not in urls:
                        with socket.socket() as sock:
                            sock.bind(("127.0.0.1", 0))
                            urls[org] = f"http://127.0.0.1:{sock.getsockname()[1]}"
                    env = dict(os.environ, DEMO_DATA_DIR=data, DEMO_ADMIN_TOKEN=admin,
                               DEMO_PORT=str(urlparse(urls[org]).port))
                    process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("power_portal.py")), org], env=env)
                    procs.append(process)
                    with httpx.Client(base_url=urls[org], trust_env=False) as client:
                        for _ in range(150):
                            try:
                                client.get("/").raise_for_status()
                                break
                            except httpx.ConnectError:
                                if process.poll() is not None:
                                    self.fail(f"{org} failed to start")
                                time.sleep(.1)
                        else:
                            self.fail(f"{org} did not start")

            try:
                start()
                for org, operation in (("power", "view_account"), ("library", "outstanding_fees")):
                    with self.subTest(provider=org):
                        self.check_machine_read(urls[org], operation)
                with httpx.Client(base_url=urls["bank"]) as bank, httpx.Client(base_url=urls["library"]) as library:
                    header = {"Authorization": "Bearer " + admin}
                    topup = dict(user="alex", account="everyday", nzd_cents=2000, request_id="topup-1")
                    fee = dict(user="alex", reason="Lost book", nzd_cents=1250, request_id="fee-1")
                    self.assertEqual(bank.post("/admin/topups", json=topup).status_code, 401)
                    bank.post("/admin/topups", headers=header, json=topup).raise_for_status()
                    fee_id = library.post("/admin/fees", headers=header, json=fee).raise_for_status().json()["fee_id"]
                    url = urls["bank"] + "/mcp"
                    root = login(bank, url, "agent:link account:read")
                    library_read = login(library, urls["library"] + "/mcp", "account:read")
                    key = Ed25519PrivateKey.generate()

                    def rpc(tool, args, token=root, review=None):
                        result = asyncio.run(call(url, token, tool, args, review))
                        self.assertFalse(result.isError, result.content)
                        return json.loads(result.content[0].text)

                    identity = rpc("link_agent", {"public_key_hex": key.public_key().public_bytes_raw().hex()})
                    identity["private_key"] = key.private_bytes_raw().hex()
                    terms = dict(operation="spend", options=dict(source="everyday",
                                 total_nzd_cents=1500), max_uses=2, expires_at=int(time.time()) + 180)

                    async def approve(ctx, params):
                        html = bank.get(params.url).text
                        self.assertIn("NZD 15.00 in total", html)
                        bank.post(params.url, data={"decision": "approve", "csrf": csrf(html)}).raise_for_status()
                        return ElicitResult(action="accept")

                    agent = identity["access_token"]
                    self.assertEqual(rpc("list_linked_agents", {})["actor"], identity["actor"])
                    machine = rpc("create_machine", {"name": "Bill payer"})
                    self.assertEqual(set(machine), {"actor"})
                    setup_page = bank.post(f"/machines/{machine['actor']}/setup",
                                           data={"csrf": csrf(bank.get("/account").text)}).raise_for_status()
                    setup = re.search(r"<code>([^<]+)</code>", setup_page.text)[1]
                    with httpx.Client(base_url=urls["bank"]) as installer:
                        machine_tokens, client_id = login(installer, url, "machine:connect", setup)
                        self.assertIsNone(login(installer, url, "machine:connect", setup))
                        self.assertNotIn("demo_bank_session", installer.cookies)
                    machine_slip = rpc("request_permission", {"actor": machine["actor"], "terms": terms}, root, approve)
                    denied = asyncio.run(call(url, machine_tokens["access_token"], "list_accounts", {}))
                    self.assertTrue(denied.isError)
                    denied = asyncio.run(call(url, machine_tokens["access_token"], "create_machine", {"name": "other"}))
                    self.assertTrue(denied.isError)
                    self.assertEqual(rpc("remaining_spend", machine_slip, machine_tokens["access_token"])["remaining_uses"], 2)
                    owner_issuance = rpc("request_permission", {"actor": identity["actor"], "terms": terms}, root, approve)
                    owner_handle = owner_issuance["slip_id"]
                    described = rpc("describe_slip", {"slip_id": owner_handle, "proof": make_proof(
                        identity, "describe_slip", {"slip_id": owner_handle})}, agent)
                    self.assertEqual(described["agent"], identity["actor"])
                    issued = rpc("request_permission", {"terms": terms, "proof": make_proof(
                        identity, "request_permission", terms)}, agent, approve)
                    self.assertEqual(set(issued), {"slip_id"})
                    slip_id = issued["slip_id"]
                    self.assertRegex(slip_id, r"^slip_[\w-]{43}$")

                    def signed(tool, args):
                        return rpc(tool, {**args, "proof": make_proof(identity, tool, args)}, agent)

                    payment = dict(slip_id=slip_id, fee_id=fee_id, nzd_cents=1250, payment_id="payment-1")
                    description = signed("describe_slip", {"slip_id": slip_id})
                    self.assertEqual(description["terms"], terms)
                    self.assertEqual(description["principal"], "alex")
                    self.assertEqual(description["agent"], identity["actor"])
                    self.assertEqual(description["remaining_uses"], 2)
                    self.assertNotIn(slip_id, json.dumps(description))
                    refused = asyncio.run(call(url, agent, "describe_slip", {"slip_id": slip_id, "proof": ""}))
                    self.assertTrue(refused.isError)
                    wrong = {**payment, "nzd_cents": 1300}
                    refused = asyncio.run(call(url, agent, "pay_library_fee", {
                        **wrong, "proof": make_proof(identity, "pay_library_fee", wrong)}))
                    self.assertTrue(refused.isError)
                    self.assertEqual(signed("remaining_spend", {"slip_id": slip_id})["remaining_uses"], 2)
                    receipt = signed("pay_library_fee", payment)
                    stop()
                    self.assertNotIn(slip_id.encode(), (Path(data) / "bank.sqlite3").read_bytes())
                    start()
                    refresh = dict(grant_type="refresh_token", refresh_token=machine_tokens["refresh_token"],
                                   client_id=client_id, resource=url)
                    renewed = bank.post("/token", data=refresh).raise_for_status().json()
                    self.assertNotEqual(renewed["refresh_token"], refresh["refresh_token"])
                    self.assertEqual(bank.post("/token", data=refresh).status_code, 400)
                    self.assertEqual(rpc("describe_slip", machine_slip, renewed["access_token"])["agent"], machine["actor"])
                    account = bank.get("/account").text
                    revoke = re.search(r'action="(/installations/[^"]+/revoke)"', account)[1]
                    self.assertEqual(bank.post(revoke, data={"csrf": csrf(account)}).status_code, 303)
                    self.assertEqual(bank.post("/token", data={**refresh, "refresh_token": renewed["refresh_token"]}).status_code, 400)
                    self.assertEqual(signed("pay_library_fee", payment), receipt)
                    self.assertEqual(signed("remaining_spend", {"slip_id": slip_id})["remaining_nzd_cents"], 250)
                    self.assertEqual(bank.post("/admin/topups", headers=header, json=topup).status_code, 200)
                    self.assertEqual(library.post("/admin/fees", headers=header, json=fee).json()["fee_id"], fee_id)
                    self.assertEqual(rpc("list_accounts", {})["everyday"], 95750)
                    power = signed("spend", dict(slip_id=slip_id, payee="Power Company", payment_id="power-1", nzd_cents=250))
                    self.assertEqual(power["payee"], "Power Company")
                    self.assertEqual(power["remaining_nzd_cents"], 0)
                    with httpx.Client(base_url=urls["power"]) as power_client:
                        power_url = urls["power"] + "/mcp"
                        power_token = login(power_client, power_url, "account:read")
                        bill = asyncio.run(call(power_url, power_token, "view_account", {}))
                        self.assertEqual(json.loads(bill.content[0].text)["balance_due_nzd"], "81.70")
                        self.assertIn("NZD 81.70 due", power_client.get("/account").text)
                    result = asyncio.run(call(urls["library"] + "/mcp", library_read, "outstanding_fees", {}))
                    self.assertEqual(json.loads(result.content[0].text)["total_nzd_cents"], 500)
            finally:
                stop()

    def check_machine_read(self, origin, operation):
        resource = origin + "/mcp"
        with httpx.Client(base_url=origin) as owner, httpx.Client(base_url=origin) as installer:
            owner.post("/login", data={"user": "alex", "password": "demo-alex", "csrf": csrf(owner.get("/login").text)})
            created = owner.post("/agents", data={"name": "Reader", "csrf": csrf(owner.get("/account").text)})
            self.assertEqual(created.status_code, 303)
            actor = urlparse(created.headers["location"]).fragment
            setup = owner.post(f"/machines/{actor}/setup", data={"csrf": csrf(owner.get("/account").text)})
            code = re.search(r"<code>([^<]+)</code>", setup.raise_for_status().text)[1]
            tokens, client_id = login(installer, resource, "machine:connect", code)
            access = installer.post("/token", data=dict(grant_type="refresh_token", client_id=client_id,
                resource=resource, refresh_token=tokens["refresh_token"])).raise_for_status().json()["access_token"]

            async def approve(ctx, params):
                owner.post(params.url, data={"decision": "approve", "csrf": csrf(owner.get(params.url).text)}).raise_for_status()
                return ElicitResult(action="accept")

            terms = dict(operation=operation, options={}, max_uses=1, expires_at=int(time.time()) + 3600)
            result = asyncio.run(call(resource, access, "request_permission", {"terms": terms}, approve))
            slip = json.loads(result.content[0].text)
            self.assertTrue(asyncio.run(call(resource, access, operation, {})).isError)
            self.assertFalse(asyncio.run(call(resource, access, operation, slip)).isError)
            self.assertTrue(asyncio.run(call(resource, access, operation, slip)).isError)


if __name__ == "__main__":
    unittest.main()
