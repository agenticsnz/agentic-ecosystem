"""Compare two provider account grants with one narrower instruction from Alex."""

import argparse
import asyncio
import os
import secrets
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from organisation import PORTS


@dataclass
class MovePermission:
    address: str
    remaining: set[str]
    expires: float
    stopped: bool = field(default=False, init=False)

    def consume(self, organisation, action, address):
        """Check the intended effect before handing anything to a provider adapter."""
        if self.stopped or monotonic() >= self.expires:
            return "permission stopped or expired"
        if action != "change postal address" or address != self.address:
            return "outside Alex's instruction"
        if organisation not in self.remaining:
            return "no address change remaining for this organisation"
        # Reserve before dispatch. An unknown delivery outcome is not safe to retry.
        self.remaining.remove(organisation)
        return None


async def stop_server(process):
    if process.returncode is None:
        process.terminate()
    await process.wait()


async def open_session(stack, url, client):
    read, write, _ = await stack.enter_async_context(streamable_http_client(url, http_client=client))
    session = await stack.enter_async_context(ClientSession(read, write))
    await session.initialize()
    return session


async def connect(stack, name, port, reviewer_token=""):
    token = secrets.token_urlsafe(32)
    process = await asyncio.create_subprocess_exec(
        sys.executable, str(Path(__file__).with_name("organisation.py")), name, "--port", str(port),
        env={**os.environ, "DEMO_ACCOUNT_TOKEN": token, "DEMO_REVIEW_TOKEN": reviewer_token},
    )
    stack.push_async_callback(stop_server, process)
    url = f"http://127.0.0.1:{port}/mcp"
    client = await stack.enter_async_context(httpx.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}, trust_env=False,
    ))
    # Wait for the *new* authenticated server before opening an MCP session.
    deadline = monotonic() + 10
    while monotonic() < deadline and process.returncode is None:
        try:
            async with client.stream("GET", url, headers={"Accept": "text/event-stream"}) as response:
                if response.status_code == 200:
                    break
        except httpx.ConnectError:
            pass
        await asyncio.sleep(0.1)
    else:
        raise RuntimeError(f"Could not start {name} at {url}; check its output and port.")
    session = await open_session(stack, url, client)
    tools = await session.list_tools()
    print(f"{name} at {url} offers: {', '.join(tool.name for tool in tools.tools)}")
    return session


async def payment_demo():
    port = PORTS["power-co"]
    reviewer_token = secrets.token_urlsafe(32)
    async with AsyncExitStack() as stack:
        agent = await connect(stack, "power-co", port, reviewer_token)
        draft = await agent.call_tool("draft_payment", {"amount_cents": 8420})
        if draft.isError:
            raise RuntimeError(draft.content)
        reference = {"draft_id": draft.structuredContent["id"]}

        # A negative control: the provider must refuse even if the agent calls directly.
        refused = await agent.call_tool("approve_payment", reference)
        if not refused.isError:
            raise RuntimeError("Provider unexpectedly allowed the agent to release the draft")
        print("Provider refused release with the agent credential.")

        client = await stack.enter_async_context(httpx.AsyncClient(
            headers={"Authorization": f"Bearer {reviewer_token}"}, trust_env=False,
        ))
        reviewer = await open_session(stack, f"http://127.0.0.1:{port}/mcp", client)
        review = await reviewer.call_tool("view_payment", reference)
        if review.isError:
            raise RuntimeError(review.content)
        terms = review.structuredContent
        cents = terms["amount_cents"]
        print(f"Provider's draft {terms['id']} ({terms['status']}): {terms['from']} → "
              f"{terms['payee']}, {terms['currency']} {cents // 100}.{cents % 100:02d}.")
        try:
            decision = input("As Alex, type APPROVE to release this simulated payment: ")
        except EOFError:
            decision = ""
        if decision != "APPROVE":
            print("Not approved. No payment released.")
            return
        released = await reviewer.call_tool("approve_payment", reference)
        if released.isError:
            raise RuntimeError(released.content)
        print(f"Provider: {released.structuredContent['status']}.")


async def main(stop_after_library):
    address = "7 New Street, Point Chevalier, Auckland"
    permission = MovePermission(address, set(PORTS), monotonic() + 300)
    async with AsyncExitStack() as stack:
        sessions = {name: await connect(stack, name, port) for name, port in PORTS.items()}
        print(f"\nAlex: Change my library and power billing addresses to {address}, once each.")

        async def request(name, action, value=None):
            reason = permission.consume(name, action, value)
            if reason:
                print(f"  {name}: {action} → not sent: {reason}")
                return
            result = await sessions[name].call_tool("update_address", {"address": value})
            if result.isError:
                raise RuntimeError(f"{name} refused the update: {result.content}")
            print(f"  {name} replied: {result.content[0].text}")

        # Scripted agent proposals. Only the executor above has provider connections.
        await request("library", "change postal address", address)
        await request("library", "change postal address", address)
        await request("power-co", "view account")
        if stop_after_library:
            print("Alex: Stop the move.")
            permission.stopped = True
        await request("power-co", "change postal address", address)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--stop-after-library", action="store_true")
    modes.add_argument("--payment-draft", action="store_true")
    args = parser.parse_args()
    asyncio.run(payment_demo() if args.payment_draft else main(args.stop_after_library))
