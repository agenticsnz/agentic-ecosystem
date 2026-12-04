"""Read the demo power account with an issued, key-bound delegate credential."""

import asyncio
import hashlib
import json
import secrets
import sys
import time
from pathlib import Path

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

RESOURCE = "http://127.0.0.1:8120/mcp"


def make_proof(identity, tool, arguments):
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(identity["private_key"]))
    now = int(time.time())
    argument_hash = hashlib.sha256(json.dumps(arguments, sort_keys=True).encode()).hexdigest()
    return jwt.encode({"aud": identity.get("resource", RESOURCE), "tool": tool, "arguments_hash": argument_hash, "iat": now, "exp": now + 30,
                       "jti": secrets.token_urlsafe(), "ath": hashlib.sha256(
                           identity["access_token"].encode()).hexdigest()}, key, algorithm="EdDSA")


async def read(identity, slip_id):
    headers = {"Authorization": "Bearer " + identity["access_token"]}
    async with httpx.AsyncClient(headers=headers, trust_env=False) as client:
        async with streamable_http_client(RESOURCE, http_client=client) as (reader, writer, _):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                arguments = {"slip_id": slip_id}
                result = await session.call_tool("view_account", {
                    **arguments, "proof": make_proof(identity, "view_account", arguments)})
                print(result.content[0].text)
                return int(bool(result.isError))


if __name__ == "__main__":
    sys.exit(asyncio.run(read(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2])))
