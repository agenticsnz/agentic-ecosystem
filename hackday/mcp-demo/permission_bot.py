"""Local MCP tool for a bot: keep the linked agent key outside the conversation."""

import json
import os
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ElicitRequestURLParams, ElicitResult

from read_as_delegate import make_proof

server = FastMCP("Agent permissions")


@server.tool()
async def request_permission(operation: str, options: dict, max_uses: int, expires_at: int, ctx: Context) -> dict:
    """Request a provider slip. For bank spend use source and total_nzd_cents (1–25000).
    expires_at is a UTC Unix timestamp. The person reviews the exact terms at the provider."""
    terms = dict(operation=operation, options=options, max_uses=max_uses, expires_at=expires_at)

    async def show_review(_context, params):
        if not isinstance(params, ElicitRequestURLParams):
            return ElicitResult(action="decline")
        response = await ctx.elicit_url(params.message, params.url, params.elicitationId)
        return ElicitResult(action=response.action)

    return await provider_call("request_permission", {"terms": terms}, terms, show_review)


async def provider_call(tool, arguments, signed_arguments, callback=None):
    identity = json.loads(Path(os.environ["DEMO_AGENT_IDENTITY"]).read_text())
    resource = identity["resource"]
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + identity["access_token"]},
                                 trust_env=False) as client:
        async with streamable_http_client(resource, http_client=client) as (reader, writer, _):
            async with ClientSession(reader, writer, elicitation_callback=callback) as session:
                await session.initialize()
                result = await session.call_tool(tool, {
                    **arguments, "proof": make_proof(identity, tool, signed_arguments)})
                if result.isError:
                    raise ValueError(result.content[0].text)
                return json.loads(result.content[0].text)


@server.tool()
async def describe_slip(slip_id: str) -> dict:
    """Ask the issuing provider for the description of this agent's opaque slip."""
    args = {"slip_id": slip_id}
    return await provider_call("describe_slip", args, args)


@server.tool()
async def remaining_spend(slip_id: str) -> dict:
    """Ask the bank how much remains on an opaque spending slip, without consuming a use."""
    args = {"slip_id": slip_id}
    return await provider_call("remaining_spend", args, args)


@server.tool()
async def spend(slip_id: str, nzd_cents: int, payment_id: str, payee: str | None = None) -> dict:
    """Post a bank payment within an approved budget. Keep payment_id stable across retries."""
    args = {"slip_id": slip_id, "nzd_cents": nzd_cents, "payment_id": payment_id}
    if payee is not None:
        args["payee"] = payee
    return await provider_call("spend", args, args)


@server.tool()
async def pay_library_fee(fee_id: str, nzd_cents: int, payment_id: str, slip_id: str) -> dict:
    """Settle a specific library fee with a bank spending slip; reuse payment_id on retry."""
    args = dict(fee_id=fee_id, nzd_cents=nzd_cents, payment_id=payment_id, slip_id=slip_id)
    return await provider_call("pay_library_fee", args, args)


if __name__ == "__main__":
    server.run()
