"""Standalone local customer portal and OAuth-protected power company MCP server."""

import hmac
import hashlib
import json
import logging
import re
import secrets
import sqlite3
from contextlib import closing
import time
import argparse
import asyncio
import os
from datetime import datetime, timezone
from typing import Literal
from html import escape
from urllib.parse import urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizeError, RefreshToken, RegistrationError, TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.fastmcp import Context, FastMCP
from mcp.shared.auth import OAuthToken, OAuthClientInformationFull
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from starlette.responses import HTMLResponse, RedirectResponse, JSONResponse

from pydantic import model_validator
import bank_portal
import library_portal
from storage import Database

PORTALS = {"power": ("Power Company", 8120), "bank": ("Bank", 8121), "library": ("Library", 8122)}
organisation = "power"
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start a synthetic organisation, its portal and MCP server.")
    parser.add_argument("organisation", choices=PORTALS, nargs="?", default="power")
    organisation = parser.parse_args().organisation
name, port = PORTALS[organisation]
port = int(os.environ.get("DEMO_PORT", port))
db = Database(organisation)
keys = db.records("secrets")
ORIGIN = f"http://127.0.0.1:{port}"
RESOURCE = ORIGIN + "/mcp"
USERS = {
    "alex": ("demo-alex", "Alex Morgan", "12 Old Road", 8420),
    "sam": ("demo-sam", "Sam Taylor", "8 Orchard Lane", 3760),
}
SCOPES = {"account:read": "Read your power account", "address:write": "Change your billing address",
          "agent:link": "Link an agent to your account. This does not grant access to your account details."}
addresses = db.records("addresses", {user: account[2] for user, account in USERS.items()})
if organisation != "power":
    SCOPES.pop("address:write")
    SCOPES["account:read"] = f"Read your {organisation} account"

MACHINE_SCOPE = "machine:connect"
SCOPES[MACHINE_SCOPE] = "Connect as a machine using a one-time setup code"
machines = db.records("machines")
installations = db.records("machine_installations")
setup_codes = db.records("machine_setup_codes")


def digest_secret(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Provider:
    def __init__(self):
        self.clients = db.records("clients", model=OAuthClientInformationFull)
        self.pending = {}
        self.codes = db.records("codes", model=AuthorizationCode)
        self.tokens = db.records("tokens", model=AccessToken)
        self.refresh = db.records("machine_refresh")

    async def register_client(self, client_info):
        for uri in client_info.redirect_uris:
            parsed = urlparse(str(uri))
            if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise RegistrationError("invalid_redirect_uri", "This local demo accepts loopback callbacks only")
        self.clients[client_info.client_id] = client_info

    async def get_client(self, client_id):
        return self.clients.get(client_id)

    async def authorize(self, client, params):
        if params.resource != RESOURCE:
            raise AuthorizeError("invalid_request", "Request this provider's MCP resource")
        # Identity linking is the baseline even for clients registered under the
        # old read default. Registration is not consent to read customer data.
        if params.scopes is None:
            params.scopes = [MACHINE_SCOPE] if client.scope == MACHINE_SCOPE else ["agent:link"]
        if not params.scopes or not set(params.scopes) <= SCOPES.keys():
            raise AuthorizeError("invalid_scope", "Request a supported scope registered for this client")
        if MACHINE_SCOPE in params.scopes and params.scopes != [MACHINE_SCOPE]:
            raise AuthorizeError("invalid_scope", "Connect as either a machine or a customer")
        ticket = secrets.token_urlsafe()
        self.pending[ticket] = (client, params, time.time() + 300)
        return ORIGIN + "/connect/" + ticket

    async def load_authorization_code(self, client, authorization_code):
        return self.codes.get(authorization_code)

    async def exchange_authorization_code(self, client, authorization_code):
        with db.transaction():
            return self.redeem_code(client, authorization_code)

    def redeem_code(self, client, authorization_code):
        if self.codes.pop(authorization_code.code, None) is None:
            raise TokenError("invalid_grant", "Code already used")
        if authorization_code.scopes == [MACHINE_SCOPE]:
            return self.machine_tokens(client.client_id, authorization_code.subject)
        token = secrets.token_urlsafe()
        self.tokens[token] = AccessToken(token=token, client_id=client.client_id,
            subject=authorization_code.subject, scopes=authorization_code.scopes,
            resource=RESOURCE, expires_at=int(time.time()) + 900)
        return OAuthToken(access_token=token, token_type="Bearer", expires_in=900,
                          scope=" ".join(authorization_code.scopes))

    async def load_access_token(self, token):
        access = self.tokens.get(token)
        if access and MACHINE_SCOPE in access.scopes and access.claims["installation"] not in installations:
            return None
        return access

    def machine_tokens(self, client_id, installation):
        installed = installations.get(installation)
        if not installed:
            raise TokenError("invalid_grant", "Machine installation revoked")
        actor = installed["actor"]
        token = secrets.token_urlsafe(32)
        self.tokens[token] = AccessToken(token=token, client_id=client_id, subject=machines[actor]["owner"],
            scopes=[MACHINE_SCOPE], resource=RESOURCE, expires_at=int(time.time()) + 900,
            claims={"actor": actor, "installation": installation})
        refresh = secrets.token_urlsafe(32)
        self.refresh[digest_secret(refresh)] = {"client_id": client_id, "installation": installation}
        return OAuthToken(access_token=token, token_type="Bearer", expires_in=900,
                          refresh_token=refresh, scope=MACHINE_SCOPE)

    async def load_refresh_token(self, client, refresh_token):
        saved = self.refresh.get(digest_secret(refresh_token))
        if saved and saved["client_id"] == client.client_id and saved["installation"] in installations:
            return RefreshToken(token=refresh_token, client_id=client.client_id, subject=saved["installation"],
                                scopes=[MACHINE_SCOPE], resource=RESOURCE)

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        with db.transaction():
            if not self.refresh.pop(digest_secret(refresh_token.token), None) or scopes != [MACHINE_SCOPE]:
                raise TokenError("invalid_grant", "Invalid machine refresh")
            return self.machine_tokens(client.client_id, refresh_token.subject)


provider = Provider()
server = FastMCP(name, host="127.0.0.1", port=port, log_level="WARNING",
    stateless_http=False, json_response=False, auth_server_provider=provider,
    auth=AuthSettings(issuer_url=ORIGIN, resource_server_url=RESOURCE, validate_token_resource=True,
        client_registration_options=ClientRegistrationOptions(enabled=True,
            valid_scopes=list(SCOPES), default_scopes=["agent:link", MACHINE_SCOPE])))


def principal(scope):
    token = get_access_token()
    if not token or scope not in token.scopes:
        raise ValueError(f"Requires {scope}")
    return token.subject


@server.tool()
def create_machine(name: str) -> dict:
    """Create a machine as the customer. Get its setup code on this provider's /account page."""
    return {"actor": register_machine(principal("agent:link"), name)}


def register_machine(owner, name):
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("Choose an agent name of 1–80 characters")
    actor = "machine:" + secrets.token_urlsafe(16)
    machines[actor] = {"name": name, "owner": owner}
    return actor


@server.tool()
def link_agent(public_key_hex: str) -> dict:
    """Link a key to the customer without granting any account operation."""
    user = principal("agent:link")
    key = bytes.fromhex(public_key_hex)
    Ed25519PublicKey.from_public_bytes(key)
    actor = "agent:" + hashlib.sha256(key).hexdigest()
    token = secrets.token_urlsafe(32)
    parent = get_access_token()
    provider.tokens[token] = AccessToken(token=token, client_id=actor, subject=user,
        scopes=["agent:identify"], resource=RESOURCE, expires_at=parent.expires_at,
        claims={"public_key": key.hex()})
    return {"actor": actor, "principal": user, "access_token": token, "expires_at": parent.expires_at, "resource": RESOURCE}


used_proofs = db.records("used_proofs")
active_reviews = {}
remaining_uses = db.records("uses")
issued_slips = db.records("issued_slips")
drafts = db.records("drafts")


class ReadOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PaymentOptions(ReadOptions):
    amount_rule: Literal["exact", "at_most"]
    nzd_cents: StrictInt = Field(gt=0)


OPERATIONS = {"view_account": ReadOptions, "draft_payment": PaymentOptions}


class TransferOptions(PaymentOptions):
    source: bank_portal.Account
    destination: bank_portal.Account

    @model_validator(mode="after")
    def different_accounts(self):
        if self.source == self.destination:
            raise ValueError("Transfer requires two different accounts")
        return self


class BankPaymentOptions(PaymentOptions):
    source: bank_portal.Account
    payee: bank_portal.Payee


class SpendingOptions(ReadOptions):
    source: bank_portal.Account
    total_nzd_cents: StrictInt = Field(gt=0, le=25000, description="Cumulative spending limit in NZD cents")


if organisation == "bank":
    OPERATIONS = {"list_accounts": ReadOptions, "transfer": TransferOptions, "make_payment": BankPaymentOptions,
                  "spend": SpendingOptions}
elif organisation == "library":
    OPERATIONS = {"outstanding_books": ReadOptions, "outstanding_fees": ReadOptions}


@server.tool()
def permission_options(operation: str) -> dict:
    """Discover this provider's constraints for a named operation."""
    if operation not in OPERATIONS:
        raise ValueError(f"Supported operations: {', '.join(OPERATIONS)}")
    return OPERATIONS[operation].model_json_schema()


def verify_agent(tool, arguments, proof):
    principal("agent:identify")
    token = get_access_token()
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(token.claims["public_key"]))
    claims = jwt.decode(proof, key, algorithms=["EdDSA"], audience=RESOURCE,
                        options={"require": ["exp", "iat", "jti"]})
    now = time.time()
    argument_hash = hashlib.sha256(json.dumps(arguments, sort_keys=True).encode()).hexdigest()
    if (claims.get("tool") != tool or claims.get("arguments_hash") != argument_hash
            or claims.get("ath") != hashlib.sha256(token.token.encode()).hexdigest()
            or claims["exp"] > now + 60 or claims["iat"] < now - 60):
        raise ValueError("Invalid agent proof")
    for k in [k for k, expiry in used_proofs.items() if expiry <= now]:
        del used_proofs[k]
    replay_key = (token.token, claims["jti"])
    if replay_key in used_proofs:
        raise ValueError("Proof already used")
    used_proofs[replay_key] = claims["exp"]
    return token


class Terms(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: str
    options: dict
    max_uses: StrictInt = Field(gt=0)
    expires_at: StrictInt


def linked_agents(user):
    agents = {actor: None for actor, machine in machines.items() if machine["owner"] == user}
    now = time.time()
    for token in provider.tokens.values():
        if token.subject == user and "agent:identify" in token.scopes and token.expires_at > now:
            agents[token.client_id] = max(agents.get(token.client_id, 0), token.expires_at)
    return agents


@server.tool()
def list_linked_agents() -> list[dict]:
    """List your active machine IDs and credential expiries, without returning credentials."""
    return [{"actor": actor, "expires_at": expiry, **({"name": machines[actor]["name"]} if actor in machines else {})}
            for actor, expiry in linked_agents(principal("agent:link")).items()]


@server.tool()
async def request_permission(terms: Terms, ctx: Context, actor: str = "", proof: str = "") -> dict:
    """On a machine OAuth connection, pass only terms to request a slip for yourself.
    Customers pass the linked actor ID; legacy key-linked agents pass proof. All require customer approval."""
    requested = terms.model_dump()
    if actor:
        user = principal("agent:link")
        linked = linked_agents(user)
        if actor not in linked:
            raise ValueError("Choose an active machine from list_linked_agents")
        expiry = linked[actor]
    elif MACHINE_SCOPE in get_access_token().scopes:
        token = get_access_token()
        if token.claims["installation"] not in installations:
            raise ValueError("Agent installation disconnected")
        user, actor, expiry = token.subject, token.claims["actor"], None
    else:
        if not proof:
            raise ValueError("Choose a machine from list_linked_agents and pass its actor ID")
        token = verify_agent("request_permission", requested, proof)
        user, actor, expiry = token.subject, token.client_id, token.expires_at
    if terms.expires_at <= time.time() or (expiry is not None and terms.expires_at > expiry):
        raise ValueError("Expiry must be in the future and within this identity session")
    if terms.operation not in OPERATIONS:
        raise ValueError("Unsupported operation")
    OPERATIONS[terms.operation].model_validate(terms.options)
    ref = secrets.token_urlsafe()
    decision = asyncio.get_running_loop().create_future()
    active_reviews[ref] = (user, actor, requested, decision)

    async def review():
        navigation = await ctx.elicit_url("Review this permission at your provider.",
                                          f"{ORIGIN}/permissions/{ref}", ref)
        if navigation.action != "accept" or not await decision:
            raise ValueError("Permission was not granted")

    try:
        await asyncio.wait_for(review(), timeout=min(300, terms.expires_at - time.time()))
        if terms.expires_at <= time.time():
            raise ValueError("Permission expired during review")
        handle = "slip_" + secrets.token_urlsafe(32)
        digest = hashlib.sha256(handle.encode()).hexdigest()
        with db.transaction():
            issued_slips[digest] = {"sub": user, "act": {"sub": actor},
                                    "terms": requested, "jti": digest}
            remaining_uses[digest] = terms.max_uses
        await ctx.session.send_elicit_complete(ref)
        return {"slip_id": handle}
    finally:
        active_reviews.pop(ref, None)


def permission_limits(options):
    details = []
    if "total_nzd_cents" in options:
        biller = escape(options.get("payee", "any supported biller"))
        details.append(f"Payments to {biller} without further approval, up to "
                       f"{bank_portal.money(options['total_nzd_cents'])} in total across all uses.")
    if "nzd_cents" in options:
        rule = "Exactly" if options["amount_rule"] == "exact" else "At most"
        details.append(f"{rule} {bank_portal.money(options['nzd_cents'])} per use")
    for field in ("source", "destination", "payee"):
        if field in options:
            details.append(f"{field.title()}: {escape(options[field])}")
    return "<br>".join(details)


def permission_review(ref, actor, terms):
    expires = datetime.fromtimestamp(terms["expires_at"], timezone.utc)
    action = escape(terms["operation"].replace("_", " "))
    return (f"<h2>{action.title()}</h2><p>Agent: <code>{escape(actor)}</code></p>"
            f"<p>{permission_limits(terms['options'])}</p><p>Uses: {terms['max_uses']} · Expires: {expires:%Y-%m-%d %H:%M:%S UTC}</p>"
            f'<form method="post" action="/permissions/{ref}"><button name="decision" value="approve">Allow {action}</button> '
            '<button name="decision" value="deny">Deny request</button></form>')


def verified_slip(operation, slip_id, proof, **arguments):
    token = get_access_token()
    if MACHINE_SCOPE in token.scopes:
        actor = token.claims["actor"]
        if token.claims["installation"] not in installations:
            raise ValueError("Machine installation revoked")
    else:
        token = verify_agent(operation, {"slip_id": slip_id, **arguments}, proof)
        actor = token.client_id
    slip = issued_slips.get(hashlib.sha256(slip_id.encode()).hexdigest())
    if (not slip or slip["terms"]["expires_at"] <= time.time()
            or (slip["sub"], slip["act"]["sub"]) != (token.subject, actor)):
        raise ValueError("An approved slip for this account and agent is required")
    return slip


@server.tool()
def describe_slip(slip_id: str, proof: str = "") -> dict[str, object]:
    """Return this agent's approved slip terms without consuming a use."""
    slip = verified_slip("describe_slip", slip_id, proof)
    return {"provider": name, "principal": slip["sub"], "agent": slip["act"]["sub"],
            "terms": slip["terms"], "remaining_uses": remaining_uses[slip["jti"]]}


def consume(operation, slip_id, proof, **arguments):
    slip = verified_slip(operation, slip_id, proof, **arguments)
    terms = slip["terms"]
    if terms["operation"] != operation or not remaining_uses.get(slip["jti"]):
        raise ValueError("Operation not permitted, slip expired, or no uses remaining")
    options = terms["options"]
    if "amount_rule" in options:
        cents = arguments["nzd_cents"]
        if cents > options["nzd_cents"] or (options["amount_rule"] == "exact" and cents != options["nzd_cents"]):
            raise ValueError("Draft amount outside the slip")
        for field in ("source", "destination", "payee"):
            if field in options and options[field] != arguments[field]:
                raise ValueError(f"{field} outside the slip")
    remaining_uses[slip["jti"]] -= 1
    return slip["sub"]


def draft_payment(nzd_cents: StrictInt, slip_id: str, proof: str = "") -> dict:
    """Create a pending NZD payment draft to this provider. No funds move."""
    if nzd_cents <= 0:
        raise ValueError("Amount must be positive")
    user = consume("draft_payment", slip_id, proof, nzd_cents=nzd_cents)
    draft_id = secrets.token_urlsafe()
    drafts[draft_id] = {"customer": user, "nzd_cents": nzd_cents, "payee": "Power Company", "status": "pending"}
    return {"draft_id": draft_id, **drafts[draft_id]}


def read_user(operation, slip_id, proof):
    if {"agent:identify", MACHINE_SCOPE}.intersection(get_access_token().scopes):
        return consume(operation, slip_id, proof)
    return principal("account:read")


def power_balance_cents(user):
    opening_bill = USERS[user][3]
    bank_file = db.directory / "bank.sqlite3"
    if not bank_file.exists():
        return opening_bill
    # Local settlement feed: one bank transaction row per payment, including
    # payments posted before the power portal learned to recognise them.
    with closing(sqlite3.connect(bank_file.as_uri() + "?mode=ro", uri=True)) as ledger:
        paid, = ledger.execute("""
            SELECT COALESCE(SUM(json_extract(value, '$.nzd_cents')), 0)
            FROM records WHERE bucket = 'transactions'
              AND json_extract(value, '$.owner') = ?
              AND json_extract(value, '$.payee') = 'Power Company'
              AND json_extract(value, '$.status') = 'posted'
        """, (user,)).fetchone()
    return opening_bill - paid


def view_account(slip_id: str = "", proof: str = "") -> dict[str, str]:
    """Read the connected customer's power account."""
    user = read_user("view_account", slip_id, proof)
    balance = power_balance_cents(user)
    return {"customer": USERS[user][1], "balance_due_nzd": f"{max(balance, 0) // 100}.{max(balance, 0) % 100:02}",
            "billing_address": addresses[user],
            **({"credit_nzd": f"{-balance // 100}.{-balance % 100:02}"} if balance < 0 else {})}


def update_billing_address(address: str) -> str:
    """Change only the connected customer's billing address."""
    user = principal("address:write")
    if not address.strip() or len(address) > 300:
        raise ValueError("Enter a billing address of 1–300 characters")
    addresses[user] = address.strip()
    return "Billing address updated; supply address unchanged."


if organisation == "power":
    for tool in (draft_payment, view_account, update_billing_address):
        server.add_tool(db.atomic(tool))
elif organisation == "bank":
    bank_portal.register(server, read_user, consume, verified_slip, remaining_uses, db)
else:
    library_portal.initialize(db)
    library_portal.register(server, read_user, db)

sessions = db.records("sessions")
COOKIE = f"demo_{organisation}_session"
CSRF_COOKIE = f"demo_{organisation}_form"
CSRF_KEY = bytes.fromhex(keys.setdefault("csrf", secrets.token_hex(32)))


def form_token(nonce):
    return hmac.digest(CSRF_KEY, nonce.encode(), "sha256").hex()


def form_page(request, title, body, status=200):
    nonce = request.cookies.get(CSRF_COOKIE) or secrets.token_urlsafe()
    hidden = f'<input type="hidden" name="csrf" value="{form_token(nonce)}">'
    response = page(title, body.replace("</form>", hidden + "</form>"), status)
    response.set_cookie(CSRF_COOKIE, nonce, httponly=True, samesite="lax")
    # Chromium checks form-action on redirects as well as on the initial POST.
    pending = provider.pending.get(request.path_params.get("ticket"))
    if pending:
        callback = urlparse(str(pending[1].redirect_uri))
        policy = response.headers["Content-Security-Policy"]
        response.headers["Content-Security-Policy"] = policy.replace(
            "form-action 'self';", f"form-action 'self' {callback.scheme}://{callback.netloc};")
    return response


def valid_form(request, data):
    nonce = request.cookies.get(CSRF_COOKIE)
    supplied = data.get("csrf")
    return nonce and isinstance(supplied, str) and secrets.compare_digest(
        supplied.encode(), form_token(nonce).encode())


def page(title, body, status=200):
    strapline = {"bank": "Personal banking", "power": "Residential electricity",
                 "library": "City library services"}[organisation]
    return HTMLResponse(f"""<!doctype html><html lang=en><meta charset=utf-8>
    <meta name=viewport content="width=device-width, initial-scale=1"><title>{title} · {name}</title>
    <style>body{{margin:0;background:#f3f5ef;color:#17332c;font:1.1rem/1.6 system-ui}}
    .bank{{--mast:#ffcd31;--ink:#222;--edge:#292929}}
    .power{{--mast:#392063;--ink:#fff;--edge:#ffbb27}}
    .library{{--mast:#084356;--ink:#fff;--edge:#4dbdaa}}
    header{{background:var(--mast);color:var(--ink);border-bottom:.45rem solid var(--edge)}}
    header nav,main{{max-width:45rem;margin:auto;padding:1.5rem}}
    header nav{{display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap}}
    header a{{color:inherit}}.brand{{font-size:1.85rem;font-weight:800;text-decoration:none;line-height:1.2}}
    .power .brand{{font-style:italic}}.library .brand{{font-family:Georgia,serif}}
    .brand small{{display:block;font:600 .8rem/1.6 system-ui;text-transform:uppercase}}
    code{{overflow-wrap:anywhere}}
    main{{background:white;margin-block:2rem}}label,input{{display:block}}input,button{{font:inherit;
    padding:.65rem;margin-bottom:1rem}}button{{background:#164e41;color:white;border:0;cursor:pointer}}
    a{{color:#145747}}small{{letter-spacing:.08em}}</style>
    <body class="{organisation}"><header><nav aria-label="Primary"><a class="brand" href="/">{name}
    <small>{strapline}</small></a><a href="/account">My account</a></nav></header><main><small>SYNTHETIC DEMO</small>
    <h1>{title}</h1>{body}</main></html>""", status_code=status,
    headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
             "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"})


def signed_in(request):
    user, expires = sessions.get(request.cookies.get(COOKIE), (None, 0))
    return user if expires > time.time() else None


def credentials():
    return """<label for=user>Username</label><input name=user id=user autocomplete=username
    autocorrect=off autocapitalize=none spellcheck=false required>
    <label for=password>Password</label><input name=password id=password type=password
    autocomplete=current-password required>"""


@server.custom_route("/", methods=["GET"])
async def home(request):
    if organisation != "power":
        description = {"library": "Check the books on your card and any outstanding fees.",
                       "bank": "Check balances and approve transfers and payments prepared on your behalf."}
        return page(f"Your {organisation}", f"<p>{description[organisation]}</p><a href=/account>Open my account →</a>")
    return page("Power for your home", "<p>View your electricity balance and billing details, or connect "
        "a moving-house assistant to your account.</p><a href=/account>Open my account →</a>")


def permission_history(user):
    rows = []
    now = time.time()
    for slip in issued_slips.values():
        if slip["sub"] != user:
            continue
        terms = slip["terms"]
        actor = slip["act"]["sub"]
        agent = machines.get(actor, {}).get("name", actor)
        remaining = remaining_uses[slip["jti"]]
        maximum = terms["max_uses"]
        expiry = datetime.fromtimestamp(terms["expires_at"], timezone.utc)
        if terms["expires_at"] <= now:
            status = "Expired"
        elif remaining == 0:
            status = "All uses spent"
        else:
            status = "Within expiry"
        usage = f"{maximum - remaining} of {maximum} used · {remaining} unused"
        limits = permission_limits(terms["options"])
        if terms["operation"] == "spend":
            spent = bank_portal.spent_by_slip.get(slip["jti"], 0)
            unspent = terms["options"]["total_nzd_cents"] - spent
            limits += f"<br>Spent: {bank_portal.money(spent)} · Unspent allowance: {bank_portal.money(unspent)}"
        operation = escape(terms["operation"].replace("_", " ").title())
        rows.append((terms["expires_at"], f"<li><h3>{operation}</h3><p><strong>{status}</strong> · {usage}<br>"
                     f"Agent: <code>{escape(agent)}</code><br>Expiry: {expiry:%Y-%m-%d %H:%M:%S UTC}</p>"
                     f"{limits}</li>"))
    if not rows:
        return "<p>No permission slips have been issued for this account.</p>"
    return "<ul>" + "".join(html for _, html in sorted(rows, reverse=True)) + "</ul>"


@server.custom_route("/account", methods=["GET"])
async def account(request):
    user = signed_in(request)
    if not user:
        return RedirectResponse("/login", 303)
    if organisation == "bank":
        summary = bank_portal.summary(user)
    elif organisation == "library":
        summary = library_portal.summary(user, db)
    else:
        balance = power_balance_cents(user)
        summary = (f"<h2>{bank_portal.money(abs(balance))} {'credit' if balance < 0 else 'due'}</h2>"
                   f"<p>Supply address: {USERS[user][2]}<br>"
                   f"Billing address: {escape(addresses[user])}</p>")
    summary += ('<h2 id="agents">Agent connections</h2>'
                '<form method="post" action="/agents" aria-label="Create agent">'
                '<label for="agent-name">Agent name</label>'
                '<input id="agent-name" name="name" required maxlength="80">'
                '<button>Create agent</button></form>')
    for actor, machine in machines.items():
        if machine["owner"] != user:
            continue
        summary += (f'<h3 id="{escape(actor)}">{escape(machine["name"])}</h3><code>{escape(actor)}</code>'
                    f'<form method=post action="/machines/{actor}/setup"><button>Create setup code</button></form>')
        for installation, record in installations.items():
            if record["actor"] == actor:
                summary += (f'<form method=post action="/installations/{installation}/revoke">'
                            f'<button>Disconnect {escape(record["client"])} ({installation[-6:]})</button></form>')
    summary += "<h2>Permission slips</h2>" + permission_history(user)
    return form_page(request, f"Your {organisation} account", f"<p>{USERS[user][1]}</p>{summary}"
        "<form method=post action=/logout><button>Sign out</button></form>")


@server.custom_route("/permissions/{reference}", methods=["GET", "POST"])
async def decide_permission(request):
    ref = request.path_params["reference"]
    review = active_reviews.get(ref)
    if not review:
        return page("Review closed", "Ask your agent to start a new request.", 410)
    owner, actor, terms, decision = review
    if decision.done() or terms["expires_at"] <= time.time():
        return page("Review closed", "", 410)
    user = signed_in(request)
    if not user:
        return RedirectResponse("/login/review/" + ref, 303)
    if user != owner:
        return page("Wrong customer account", "", 403)
    if request.method == "GET":
        return form_page(request, "Review agent permission",
                         f"<p>{USERS[user][1]}</p>" + permission_review(ref, actor, terms))
    data = await request.form()
    if not valid_form(request, data) or data.get("decision") not in ("approve", "deny"):
        return page("Invalid submission", "", 403)
    if decision.done() or ref not in active_reviews or terms["expires_at"] <= time.time():
        return page("Review closed", "", 410)
    decision.set_result(data["decision"] == "approve")
    return page("Decision recorded", "Return to your agent to continue.")


@server.custom_route("/agents", methods=["POST"])
async def create_account_agent(request):
    user = signed_in(request)
    data = await request.form()
    if not user or not valid_form(request, data):
        return page("Reload your account to create an agent", '<a href="/account">Open account</a>', 403)
    try:
        actor = register_machine(user, str(data.get("name", "")))
    except ValueError as error:
        return page("Agent not created", f'<p>{escape(str(error))}</p><a href="/account#agents">Try again</a>', 400)
    return RedirectResponse(f"/account#{actor}", 303)


@server.custom_route("/machines/{actor}/setup", methods=["POST"])
async def machine_setup(request):
    actor = request.path_params["actor"]
    user = signed_in(request)
    if not user or not valid_form(request, await request.form()) or machines.get(actor, {}).get("owner") != user:
        return page("Sign in to your account to create a code", "", 403)
    code = secrets.token_urlsafe(24)
    setup_codes[digest_secret(code)] = {"actor": actor, "expires": time.time() + 300}
    return page("Your machine setup code", f"<p>For {escape(machines[actor]['name'])}. In OpenCode, sign in "
                f"to {organisation}-machine and paste this code on the {name} page. Valid once, for five minutes.</p>"
                f"<code>{code}</code>")

@server.custom_route("/installations/{installation}/revoke", methods=["POST"])
async def disconnect_machine(request):
    installation = request.path_params["installation"]
    record = installations.get(installation)
    if (not record or machines[record["actor"]]["owner"] != signed_in(request)
            or not valid_form(request, await request.form())):
        return page("Cannot disconnect this installation", "", 403)
    del installations[installation]
    return RedirectResponse("/account", 303)

if organisation == "bank":
    @server.custom_route("/approve/{reference}", methods=["POST"])
    async def approve_bank_transaction(request):
        user = signed_in(request)
        if not user or not valid_form(request, await request.form()):
            return page("Reload your account to approve", '<a href="/account">Open account</a>', 403)
        try:
            with db.transaction():
                bank_portal.approve(user, request.path_params["reference"])
        except ValueError as error:
            return page("Transaction not approved", f"<p>{escape(str(error))}</p><a href=/account>Open account</a>", 400)
        return RedirectResponse("/account", 303)


@server.custom_route("/logout", methods=["POST"])
async def logout(request):
    if not valid_form(request, await request.form()):
        return page("Please reload your account page", '<a href="/account">Open my account</a>', 403)
    sessions.pop(request.cookies.get(COOKIE), None)
    response = RedirectResponse("/", 303)
    response.delete_cookie(COOKIE)
    return response


@server.custom_route("/login", methods=["GET", "POST"])
@server.custom_route("/login/review/{reference}", methods=["GET", "POST"])
@server.custom_route("/connect/{ticket}", methods=["GET", "POST"])
async def login_or_consent(request):
    ticket = request.path_params.get("ticket")
    user = signed_in(request)
    title = "Sign in"
    details = ""
    if ticket:
        pending = provider.pending.get(ticket)
        if not pending or pending[2] <= time.time():
            return page("Connection expired", "Start again in your MCP client.", 400)
        client, params, _ = pending
        if params.scopes == [MACHINE_SCOPE]:
            return await machine_consent(request, ticket, client, params)
        title = "Connect an application"
        details = f"<p><strong>{escape(client.client_name or client.client_id)}</strong> requests access for 15 minutes:</p><ul>"
        details += "".join(f"<li>{SCOPES[s]}</li>" for s in params.scopes) + "</ul>"
    form = f'<form method=post action="{escape(request.url.path)}">'
    if not user or not ticket:
        form += credentials()
    else:
        form += f"<p>Signed in as {USERS[user][1]}</p>"
    form += "<button>Allow connection</button><button name=deny value=yes formnovalidate>Deny</button>" if ticket else "<button>Sign in</button>"
    if request.method == "GET":
        return form_page(request, title, details + form + "</form>")
    data = await request.form()
    if not valid_form(request, data):
        return page("Please reload the form", '<a href="">Open a fresh form</a>', 403)
    if ticket and data.get("deny"):
        provider.pending.pop(ticket)
        return RedirectResponse(construct_redirect_uri(str(params.redirect_uri), error="access_denied", state=params.state), 303)
    if not user or not ticket:
        user = data.get("user")
        if user not in USERS or not secrets.compare_digest(str(data.get("password")).encode(), USERS[user][0].encode()):
            return form_page(request, title, "<p>Username or password was incorrect.</p>" + details + form + "</form>", 401)
    if ticket:
        if not provider.pending.pop(ticket, None):
            return page("Connection already processed", "", 400)
        code = secrets.token_urlsafe()
        provider.codes[code] = AuthorizationCode(code=code, client_id=client.client_id,
            subject=user, expires_at=time.time()+60, **params.model_dump(exclude={"state"}))
        destination = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
    else:
        ref = request.path_params.get("reference")
        destination = "/permissions/" + ref if ref in active_reviews else "/account"
    response = RedirectResponse(destination, 303)
    session = secrets.token_urlsafe()
    sessions.pop(request.cookies.get(COOKIE), None)
    sessions[session] = (user, time.time()+3600)
    response.set_cookie(COOKIE, session, httponly=True, samesite="lax", max_age=3600)
    return response


async def machine_consent(request, ticket, client, params):
    title = f"Connect a machine to {name}"
    body = (f"<p>Connect {escape(client.client_name or client.client_id)} as the machine named by your code. "
            "It will need a permission slip to use your account.</p>"
            f'<form method="post" action="/connect/{ticket}"><label for="setup">One-time setup code</label>'
            '<input id="setup" name="setup" type="text" autocomplete="one-time-code" '
            'autocapitalize="none" autocorrect="off" spellcheck="false" required>'
            '<button>Connect machine</button></form>')
    if request.method == "GET":
        return form_page(request, title, body)
    data = await request.form()
    if not valid_form(request, data):
        return page("Reload the setup form", "", 403)
    with db.transaction():
        digest = digest_secret(str(data.get("setup", "")).strip())
        saved = setup_codes.get(digest)
        if not saved or saved["expires"] <= time.time():
            return form_page(request, title, "<p>Invalid or expired code. Get a new code from the owner.</p>" + body, 400)
        if not provider.pending.pop(ticket, None):
            return page("Connection already processed", "", 400)
        del setup_codes[digest]
        installation = secrets.token_urlsafe(18)
        installations[installation] = {"actor": saved["actor"], "client": client.client_name or client.client_id}
        code = secrets.token_urlsafe()
        provider.codes[code] = AuthorizationCode(code=code, client_id=client.client_id, subject=installation,
            expires_at=time.time()+60, **params.model_dump(exclude={"state"}))
    return RedirectResponse(construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state), 303)


if organisation in {"bank", "library"}:
    admin_key = os.environ.get("DEMO_ADMIN_TOKEN") or keys.setdefault("admin", secrets.token_urlsafe(32))
    admin_requests = db.records("admin_requests")
    endpoint = "/admin/topups" if organisation == "bank" else "/admin/fees"

    class AdminAdjustment(ReadOptions):
        request_id: str = Field(min_length=1, max_length=100)
        user: Literal["alex", "sam"]
        nzd_cents: StrictInt = Field(gt=0, le=100_000_000)

    class Topup(AdminAdjustment):
        account: bank_portal.Account

    class Fee(AdminAdjustment):
        reason: str = Field(min_length=1, max_length=200)

    @server.custom_route(endpoint, methods=["POST"])
    async def adjustment(request):
        if not hmac.compare_digest(request.headers.get("authorization", "").encode(),
                                   ("Bearer " + admin_key).encode()):
            return JSONResponse({"error": "Operator credential required"}, 401)
        try:
            model = Topup if organisation == "bank" else Fee
            entry = model.model_validate(await request.json())
        except ValueError:
            return JSONResponse({"error": "Invalid adjustment"}, 400)
        with db.transaction():
            prior = admin_requests.get(entry.request_id)
            if prior:
                if prior["input"] != entry.model_dump():
                    return JSONResponse({"error": "Request ID already used with different details"}, 409)
                return JSONResponse(prior["receipt"])
            if organisation == "bank":
                accounts = bank_portal.balances[entry.user]
                accounts[entry.account] += entry.nzd_cents
                bank_portal.balances[entry.user] = accounts
                receipt = {"request_id": entry.request_id, "balance_nzd_cents": accounts[entry.account]}
            else:
                fee_id = secrets.token_urlsafe(16)
                db.connection.execute("INSERT INTO fees(id,owner,reason,nzd_cents) VALUES (?,?,?,?)",
                                      (fee_id, entry.user, entry.reason, entry.nzd_cents))
                receipt = {"request_id": entry.request_id, "fee_id": fee_id}
            admin_requests[entry.request_id] = {"input": entry.model_dump(), "receipt": receipt}
        return JSONResponse(receipt, 201)


if __name__ == "__main__":
    # Apply after interpolation, including exception text. Never log tool payloads.
    class RedactedFormatter(logging.Formatter):
        def format(self, record):
            return re.sub(r"slip_[A-Za-z0-9_-]{43}", "[redacted slip]", super().format(record))

    for handler in logging.getLogger().handlers:
        handler.setFormatter(RedactedFormatter("%(levelname)s %(name)s: %(message)s"))
    server.run(transport="streamable-http")
