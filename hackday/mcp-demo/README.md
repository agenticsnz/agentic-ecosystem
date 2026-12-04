# Permission slips: three synthetic providers

## Try the power company's customer portal

With the virtual environment below installed, run `.venv/bin/python power_portal.py`
and open <http://127.0.0.1:8120/>. Demo logins are `alex` / `demo-alex` and
`sam` / `demo-sam`. Each has a separate account. Password only; no MFA.

Connect an OAuth-capable Streamable HTTP MCP client to `http://127.0.0.1:8120/mcp`.
The provider supports dynamic client registration with a loopback callback and
authorization code with PKCE (S256). Request the MCP URL as the OAuth resource.
Omitting the OAuth scope defaults to identity linking only, including for
previously registered clients. It grants no account reads or writes.
Explicitly ask for `account:read` to call `view_account`, and `address:write` to call
`update_billing_address`. The customer signs in and approves or denies the
displayed scopes. Tokens last 15 minutes. Refresh the account page to see an
authorised billing address change. Each provider stores its records in its own
SQLite database under `.data/` (override with `DEMO_DATA_DIR`). Browser sessions,
unexpired grants, signing keys, replay protection, account changes, payment
receipts and remaining budgets survive a restart. Reconnect MCP after restarting;
unfinished interactive reviews and incomplete login flows must be started again.

## Bank and library

Using the same virtual environment, run `.venv/bin/python power_portal.py bank`
and `.venv/bin/python power_portal.py library` in separate terminals. Open
<http://127.0.0.1:8121/> for the bank or <http://127.0.0.1:8122/> for the library.
Both expose `/mcp` and use the synthetic customer logins above. Each has its
own OAuth issuer, agent links, permission slips, account state and sessions.

- **Library:** `outstanding_books` returns checked-out titles and due dates;
  `outstanding_fees` returns unpaid fee items and their total in NZD cents.
  Each takes its own read slip with empty options for a linked agent.
- **Bank:** `list_accounts` returns everyday and savings balances in NZD cents.
  `transfer` binds the source and destination accounts; `make_payment` binds
  the source and a named payee (`Power Company` or `Library`). Both bind an
  `exact` or `at_most` amount per use. Agent calls create pending transactions.
  Sign in as the owner and approve the exact transaction on the bank account
  page to post it. Repeating approval doesn't move money again. The power portal
  subtracts posted payments to `Power Company` from the matching customer's
  opening bill, using a read-only query of the local demo bank ledger. Pending
  payments do not count; excess payments appear as credit. Use `pay_library_fee`
  for a settlement that also clears a particular outstanding library fee.

### Agent identity and job permissions

**OpenCode: one customer connection and one machine connection per organisation.**

| Provider | Customer connection | Machine connection | Setup and disconnect |
| --- | --- | --- | --- |
| Power Company | `local-8120` | `power-machine` | [Power account](http://127.0.0.1:8120/account) |
| Bank | `local-8121` | `bank-machine` | [Bank account](http://127.0.0.1:8121/account) |
| Library | `local-8122` | `library-machine` | [Library account](http://127.0.0.1:8122/account) |

Each organisation issues its own identities, setup codes, OAuth credentials and
slips. A library machine can use an `outstanding_fees` slip, a power machine a
`view_account` slip. Neither can use a bank slip. For example, at the bank:

Sign in to the [bank account page](http://127.0.0.1:8121/account). Under
**Agent connections**, enter a name such as **Bill payer** and select **Create agent**.
Alternatively use `create_machine(name="Bill payer")` on the customer MCP connection.
Click
**Create setup code** for that machine. In `/mcps`, select **bank-machine →
Sign in** and paste the code into the bank's OAuth page. The code expires in
five minutes and works once. This installation gets a 15-minute access token
and a rotating refresh token. OpenCode handles refresh outside the conversation.
To add another installation, generate a new code. **Disconnect** on the account
page revokes just that installation, including its refresh credential.

The agent can call `request_permission` on `bank-machine` with just the terms;
you approve in the browser. No customer MCP connection is needed. Alternatively
request the slip on `local-8121` with the new actor ID. On `bank-machine`, pass
the slip to `remaining_spend`, `spend` or `pay_library_fee`; omit `proof`.
The authenticated machine connection supplies its identity and has no account
access by itself. The slip expires independently. The `link_agent` flow below
is the separate key-bound option; those credentials still require signatures.

For a cumulative bank budget, request operation `spend` with options such as
`{"source":"everyday","total_nzd_cents":25000}`. Pick the biller at payment time;
all billers share the one allowance. The bank rejects
totals above NZD 250 before review. Approval authorises posting directly within the
budget, unlike `make_payment`, which prepares a transaction for separate approval.
Call `spend` with the opaque slip, positive NZD cents and a payment ID (reuse the
ID on retry). `remaining_spend` returns limit, spent, remaining cents and uses
without spending a use. Both require fresh agent proofs; `permission_bot.py`
supplies those. Totals are tracked in the bank's SQLite database.

1. Alex authorises a trusted client with `agent:link`. Its `link_agent` call
   takes the agent's raw Ed25519 public key in hex. The returned token identifies
   the agent and Alex; it grants **no account operations**.
   From the same customer connection call `list_linked_agents`, then
   `request_permission(terms, actor)` using the intended machine's public ID.
   No machine credential, adapter or proof is needed for this owner path.
   For one power bill read, use `view_account`, `{}` options, one use and an
   expiry no later than the machine expiry returned in the list. Approve in
   the provider's browser page. Using the slip still requires that machine's
   credential and proof. Alternatively the machine can initiate the request:
2. The agent calls `permission_options(operation)` to discover the provider's
   JSON schema. `view_account` takes empty options; `draft_payment` takes
   `amount_rule` (`exact` or `at_most`) and positive integer `nzd_cents` per draft.
3. The agent calls `request_permission(terms, proof)` with, for example,
   `{"operation":"draft_payment","options":{"amount_rule":"exact","nzd_cents":8420},"max_uses":1,"expires_at":<Unix timestamp>}`.
   `make_proof(identity, "request_permission", terms)` in `read_as_delegate.py`
   signs those exact terms. Both `max_uses` and `expires_at` are mandatory,
   agent-selected limits. The provider rejects unsupported requests, including
   expiry beyond the identity session; it does not substitute other limits.
4. During that same tool call the provider sends an MCP **URL elicitation**.
   The bot host offers the link; Alex opens the provider, signs in if necessary,
   and approves or declines that one request. The original call returns a
   random opaque `slip_id` and nothing else after approval. Only its SHA-256
   hash is stored alongside the account, agent and terms at the issuing provider.
   The handle contains no claims. Previously issued JWT slips must be reissued.
   No account inbox or
   polling is needed. The temporary review URL closes when the call ends or
   after five minutes, whichever comes first. Drafts still require release
   approval; a `spend` slip authorises posting within its cumulative limit.
5. The agent calls the named tool with `slip_id`, operation arguments and a fresh
   `proof` over those arguments (including `slip_id`). For an approved read slip,
   run `read_as_delegate.py IDENTITY_FILE SLIP_ID`. Account reads with the owner's
   ordinary `account:read` token still work without a slip.

To inspect a live slip, call `describe_slip(slip_id, proof)` on the issuing
provider. It returns JSON containing the provider, principal, linked agent,
approved terms and remaining uses. This lookup requires a fresh proof from the
linked agent and consumes no use. Pass only `slip_id` as the slip in later
calls; its description is informational, not a credential.

Agent signatures detect edits to requests; they do not force an
independently operated provider to implement its advertised policy honestly.

**Bot connection:** If the bot does not sign tool arguments itself, configure
`permission_bot.py` as a local stdio MCP server using the demo venv's Python.
Set `DEMO_AGENT_IDENTITY` to a private JSON file containing the result of
`link_agent` plus `private_key` (the matching raw Ed25519 key in hex).
This adapter signs outside the model and forwards the approval link to the
host. The host must support URL elicitation and allow time for human review.

## Scenarios: set up, approve and settle a fee

### 1. Set up the synthetic accounts (operator HTTP API, not MCP)

```mermaid
sequenceDiagram
    actor O as Demo operator
    participant L as Library
    participant B as Bank
    O->>L: POST /admin/fees (Alex, NZD 12.50, request ID)
    L-->>O: fee_id
    O->>B: POST /admin/topups (Alex, everyday, NZD 20, request ID)
    B-->>O: Updated balance
```

Start the portals with `DEMO_ADMIN_TOKEN` set to a secret known only to the
operator. If omitted, each provider generates a key on first run. To use the
already-running portals, from this directory read their local operator keys:

```sh
bank_key=$(sqlite3 .data/bank.sqlite3 "select json_extract(value,'$') from records where bucket='secrets' and id='\"admin\"'")
library_key=$(sqlite3 .data/library.sqlite3 "select json_extract(value,'$') from records where bucket='secrets' and id='\"admin\"'")
curl -fsS http://127.0.0.1:8122/admin/fees -H "Authorization: Bearer $library_key" \
  --json '{"request_id":"fee-01","user":"alex","nzd_cents":1250,"reason":"Lost book"}'
curl -fsS http://127.0.0.1:8121/admin/topups -H "Authorization: Bearer $bank_key" \
  --json '{"request_id":"topup-01","user":"alex","account":"everyday","nzd_cents":2000}'
```

Repeating the same request ID and details returns the original receipt;
reusing it for different details returns HTTP 409.

### 2. Approve a cumulative spending budget

```mermaid
sequenceDiagram
    actor A as Alex
    participant Agent
    participant B as Bank
    Agent->>B: request_permission(spend, everyday account, NZD 15 total, two uses, expiry)
    B-->>A: Open the review URL via the MCP host
    A->>B: Sign in and approve these exact terms
    B-->>Agent: Opaque handle bound to Alex and the agent key
```

### 3. Pay exactly one outstanding fee, then retry after a restart

```mermaid
sequenceDiagram
    participant Agent
    participant B as Bank MCP
    participant DB as Bank and library SQLite files
    Agent->>B: pay_library_fee(fee_id, 1250 cents, payment_id, slip, proof)
    B->>DB: Check fee owner, amount, funds, remaining uses and budget
    B->>DB: Commit debit, receipt, budget usage and paid fee together
    B-->>Agent: Posted receipt, NZD 2.50 remaining
    Note over B,DB: Restart and reconnect
    Agent->>B: Retry same payment_id and terms with a fresh proof
    B-->>Agent: Original payment, no second debit
```

The bank requires a `spend` slip; the fee identifies the library as biller. Obtain the fee ID from the
setup receipt or the library's `outstanding_fees` tool. The local demo uses
matching synthetic usernames and SQLite `ATTACH` on one filesystem to settle
both ledgers in one transaction. This tests the permission flow; independent
deployments would need a settlement API and a shared member reference instead.

**Run the walkthrough test:** `.venv/bin/python test_fee_payment.py`. It uses
disposable databases and ports, approves a synthetic budget, settles a fee,
restarts all three services, retries the payment and checks both ledgers.

## Run the scripted comparison

Alex tells the moving agent: “Change my library membership address and the postal
address for my power bills to 7 New Street, Point Chevalier, Auckland, once each.”
The demo starts the library and the power company as separate HTTP MCP servers,
each with its own synthetic account, credential and state. No call goes through
the hackday gateway.

From this directory, with Python 3.10 or later:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python demo.py
.venv/bin/python demo.py --stop-after-library
.venv/bin/python demo.py --payment-draft
```

The first run lists both providers' tools, changes the library address, refuses a
repeat, refuses to read the power account, then changes the power billing address.
The second run stops before the power update. Both processes shut down after each
run. To host just one provider, set `DEMO_ACCOUNT_TOKEN` to a random demo token
and run `.venv/bin/python organisation.py library` or `organisation.py power-co`
with the same interpreter. The loopback MCP endpoints default to ports 8111 and
8112 respectively; `--port` overrides them.

**Draft versus release:** `--payment-draft` runs the power provider alone. The
agent creates a pending NZD 84.20 bill payment. Its account credential cannot
release the payment, even by calling the approval tool directly. A separate
reviewer session reads the provider's stored terms. Press Enter to withhold
approval, or type `APPROVE` to release that exact draft. A different amount
requires a new draft. There is no bank connection or transfer of funds.
The demo launcher simulates both sessions; the terminal stands in for a human
already authenticated with the provider.

**What to show the product owner:** The power account credential permits
`view_account`. Alex's instruction does not. The local executor refuses that
proposal *before* sending an MCP request. The provider returns a plain-text
receipt for the permitted update. MCP carries the action; it doesn't decide
what Alex asked the agent to do.

**What this tests:** A scripted agent, an in-memory five-minute permission,
and two previously connected accounts. The random bearer tokens stand in for
existing account grants; there is no login, OAuth issuance flow, or model
sandbox. Stopping the job stops this executor, not the provider tokens. A use
is spent before dispatch so an uncertain delivery cannot be retried under
the same permission.

**Where computer use fits:** The permission names the organisation, effect,
address and number of uses. A browser adapter could carry out that same effect
if it controls the logged-in session and can verify the form, destination and
values before submission. An agent with independent access to an unrestricted
browser could skip this check. No browser adapter is implemented here.
