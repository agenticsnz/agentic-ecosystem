"""Run one synthetic organisation as an independent HTTP MCP server."""

import argparse
import os
import secrets
import sys
from importlib import import_module
from pathlib import Path
from typing import Annotated

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from pydantic import Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PORTS = {"library": 8111, "power-co": 8112}


class DemoAccount:
    """A previously connected synthetic account. There is no login or token issuer."""

    def __init__(self, token, resource, reviewer_token):
        self.token = token
        self.resource = resource
        self.reviewer_token = reviewer_token

    async def verify_token(self, token):
        scopes = ["account"]
        if self.reviewer_token and secrets.compare_digest(token.encode(), self.reviewer_token.encode()):
            scopes.append("approve_payment")
        elif not secrets.compare_digest(token.encode(), self.token.encode()):
            return None
        return AccessToken(token=token, client_id="reviewer" if "approve_payment" in scopes else "movehouse",
                           subject="Alex Morgan", scopes=scopes, resource=self.resource)


def serve(name, port, token, reviewer_token=None):
    if reviewer_token == token:
        raise ValueError("Reviewer and agent need separate credentials")
    origin = f"http://127.0.0.1:{port}"
    resource = origin + "/mcp"
    server = FastMCP(
        name, host="127.0.0.1", port=port, stateless_http=True, json_response=True, log_level="WARNING",
        auth=AuthSettings(issuer_url=origin, resource_server_url=resource,
                          validate_token_resource=True, required_scopes=["account"]),
        token_verifier=DemoAccount(token, resource, reviewer_token),
    )
    handle = import_module(f"services.{name}.handler").handle
    # The fixture token represents this one account, not a person named by the caller.
    context = {"person": "Alex Morgan", "agent": "movehouse", "store": {}}

    @server.tool()
    def update_address(address: str) -> str:
        """Update the library membership address or the power account's postal address."""
        if not address.strip():
            raise ValueError("An address is required")
        result = handle("update_address", {"address": address}, context)
        if name == "library":
            return f"Library membership address changed to {result['address']}."
        return f"Billing address changed to {result['postal_address']}. Supply has not moved."

    if name == "library":
        @server.tool()
        def change_branch(branch: str) -> str:
            """Change the library branch where the member collects holds."""
            if not branch.strip():
                raise ValueError("A branch is required")
            result = handle("change_branch", {"branch": branch}, context)
            return f"Collection branch changed to {result['home_branch']}."
    else:
        payments = {}

        @server.tool()
        def view_account() -> dict:
            """See the billing address, supply address, plan and balance."""
            return handle("view_account", {}, context)

        @server.tool()
        def draft_payment(amount_cents: Annotated[int, Field(gt=0)]) -> dict[str, str | int]:
            """Prepare a synthetic NZD payment to this power company. Nothing is sent."""
            draft_id = secrets.token_urlsafe(12)
            payments[draft_id] = {
                "id": draft_id, "from": context["person"], "payee": "Power company",
                "amount_cents": amount_cents, "currency": "NZD", "status": "pending",
            }
            return dict(payments[draft_id])

        @server.tool()
        def view_payment(draft_id: str) -> dict[str, str | int]:
            """Read the provider's stored payment details and current status."""
            if draft_id not in payments:
                raise ValueError("Unknown payment")
            return dict(payments[draft_id])

        @server.tool()
        def approve_payment(draft_id: str) -> dict[str, str | int]:
            """Release this immutable draft once. Requires the person's separate credential."""
            if "approve_payment" not in get_access_token().scopes:
                raise ValueError("Only the human reviewer may release a payment")
            if draft_id not in payments:
                raise ValueError("Unknown payment")
            # No edit operation: the ID always refers to the reviewed terms.
            # Re-approving the ID returns the same simulated payment.
            payments[draft_id]["status"] = "released (simulated)"
            return dict(payments[draft_id])

    server.run(transport="streamable-http")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organisation", choices=PORTS)
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    token = os.environ.get("DEMO_ACCOUNT_TOKEN")
    if not token:
        parser.error("Set DEMO_ACCOUNT_TOKEN to the synthetic account's bearer token")
    serve(args.organisation, args.port or PORTS[args.organisation], token, os.environ.get("DEMO_REVIEW_TOKEN"))
