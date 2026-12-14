# Blueprint: building blocks, not one spec per sector

A draft for the collective, started at the 4 December 2026 hack day. It's a design position, not a standard, and every claim in it is a hypothesis the seasons have to test. The last section lists what would show each one right or wrong.

## The problem

The usual way to open a sector up is designation: a regulator designates a sector and its data holders, and a standards body writes the API every one of them must build. New Zealand's Customer and Product Data Act 2025 works this way, and so do Australia's Consumer Data Right and UK Open Banking.

That model has three costs for agents:

- **It's slow, and it goes one sector at a time.** Each sector needs its own designation, its own data model and its own API before anyone can build on it.
- **It's about data, not actions.** Designation regimes are built around sharing data. Agents need to *do* things: change an address, move a supply, book an installation, close an account.
- **Nobody moves before the spec.** A business that builds early risks building twice, once its own way and again to the designated spec.

## The position

Agree on a small set of generic building blocks: how a service describes what it offers, how a person gives bounded permission, how that permission is checked, shown and revoked, and what gets recorded. Leave everything else to the service: what it offers, what it calls things, how risky it judges them, and its own user interface.

A business that wants agents to use it can then adopt the blocks without anyone's permission. Designation stays available, but it's rebuilt on the same blocks, so it sets a floor instead of writing a whole new API.

## Three layers

| Layer | What it is | Who decides | Required? |
| --- | --- | --- | --- |
| 1. Building blocks | Generic and sector-neutral. The contract shape, the slip, the approval, revocation, the log entry, identity | Agreed once, profiled from existing standards | Yes, to take part at all |
| 2. Shared vocabularies | Operation and parameter names a group of services agree on, such as "moving house" agreeing on `address` and `date` | Whoever uses them. They come out of use and are versioned | No |
| 3. Designation | A rule that a sector's businesses must offer named operations, through the blocks, to a stated standard | A regulator | Only where designated |

Layer 1 is the public good. Layer 2 is where sectors differ, and their data models really are different. Layer 3 is where policy bites.

## The building blocks

Each block is a profile of an existing standard, with as little new as possible. The hack day build is the first draft of each.

| Block | What it says | Profiles | In the hack day build |
| --- | --- | --- | --- |
| Contract | A service's operations, each with a risk class (`observe`, `autonomous`, `confirm`), whether it can be undone, and its parameters | Could be served as MCP tool metadata or OpenAPI; the risk fields are ours | `contract.json`, checked by `gateway.py --check` |
| Permission slip | Who may act, at which services, which operations, how many times, until when, bound to which key | RFC 9396 authorisation details, RFC 9449 DPoP, JWT | Done |
| Sub-slip | A narrower slip an agent cuts for a helper. Never wider, counted across the whole tree | RFC 8693 token exchange | One hop, attenuation checked |
| Approval | The person's yes to one exact request: this service, this operation, these parameters, once | Signed JWT bound to a parameter hash | Done |
| Revocation and listing | A standard way for the person's side to list every live slip and tear any of them up, taking effect on the next request | The IETF token status list draft; the Act's section 40 sets the bar | One issuer, checked on every request |
| Log entry | What was asked, under which slip, by which agent, and the verdict | Append-only, signed | Plain JSON lines, unsigned |
| Identity | Who the service is, who operates the agent, and that the person is the person | OpenID Federation, OAuth sign-in | Not built (#15) |

The test of the blocks: a person's side built by someone else entirely can show and stop everything done on the person's behalf, at a service it has never seen before.

## Who joins without being made to

Some businesses have reasons to adopt the blocks with no designation at all:

- **Agents arrive either way.** The alternative to a bounded interface isn't "no agents". It's agents signing in with the customer's password and working the website. A bounded, revocable, logged interface is safer and cheaper for the business.
- **Liability.** A mandate with a clear record of what the person instructed tells the business who carries the loss when something goes wrong.
- **Customers.** If switching *to* you is one instruction to an agent, challengers win customers.
- **Cost.** At the hack day a service was a contract plus a small handler, built in minutes, on top of the sign-in a business already has.

## The lopsided incentive

The join side will do whatever it takes. The leave side will be obstructive.

Moving house or switching provider needs the incumbent to act too: close an account, transfer a supply, give a final reading, release a number. Voluntary adoption will fill in the join side and leave gaps on the leave side. Large incumbents with locked-in customers have little reason to make leaving easy.

That's where designation earns its place. Even a business that adopts the blocks can obstruct within them:

- **Inflating the risk class.** Marking every leave-side operation `confirm` so each needs a separate approval, while join-side operations are `autonomous`.
- **Missing operations.** Offering "view account" but not "close account".
- **Extra friction.** Demanding a phone call, a form or a second sign-in on top of the approval.
- **Allowed but failing.** Accepting the request, then quietly failing it or doing it slowly (#16).
- **Odd vocabulary.** Using parameter names no agent expects.

## Designation, rebuilt on the blocks

A designation then names requirements on top of the blocks, rather than a whole API:

1. **Required operations.** The leave-side operations the sector must offer, such as closing an account, transferring a supply or giving a final reading, alongside their join-side counterparts.
2. **The vocabulary.** The sector's operation and parameter names, version 1.
3. **A ceiling on risk class.** An operation can be classed no higher than a stated level, and no higher than its join-side counterpart. This is parity: leaving is no harder than joining.
4. **No extra steps.** The person's approval through the blocks is enough. No calls, forms or second sign-ins on top.
5. **Service levels.** How fast operations must complete, with failures logged as failures, not as successes.
6. **Evidence.** The log entries the business must keep, and who can read them.

Because these are all stated in the blocks' terms, they can be checked by machine. A referee probes each business's contract and operations, and the logs show completion times and failure rates. Obstruction becomes something you can measure and publish, not just argue about.

### Timing

Sector data models are genuinely different, so layer 2 can't be fully generic. If a sector is going to be designated, its vocabulary needs settling early, before early movers have built their own. Otherwise they build twice.

The same applies to the building blocks themselves. Reviewing agentic payments in December 2026, the Reserve Bank of Australia judged regulation premature, but warned that "industry protocols and technical standards are being developed now. Once widely adopted, they could be difficult and costly to change." If generic blocks don't exist when agents arrive, each network's or platform's own protocol becomes the default.

So for any sector likely to be designated:

- **Designate the vocabulary early, and version it.** Draft it from what early movers have actually built, then publish it as version 1 and change it on evidence.
- **Designate the operations later.** Requiring them can wait until there's evidence of where the gaps are.
- **Never designate the plumbing.** The blocks stay generic across every sector.

This is in tension with "evidence decides": designating early means deciding before the evidence is in. Versioning and the seasons are how we manage that, not how we resolve it.

## Government as the first adopter

Government doesn't have to wait on anyone's designation to start. Councils and agencies can publish their own operations on the blocks: a change of address, a permit, a rates rebate. That does three things:

- It builds the person's side, which lists and stops everything done on the person's behalf, as a public good.
- It shows the cost is low, with government's own services as the evidence.
- It moves the policy conversation from "which data must others share" to "which actions should a person be able to delegate", starting with government's own.

## What we don't know

- Whether businesses without a designation will adopt anything. The incentives above are arguments, not evidence.
- Whether a risk-class ceiling can be written in a way a determined incumbent can't game.
- Whether sector vocabularies stay small enough to settle early.
- Whether a person's side run by a third party can be trusted with everything it sees, and who regulates it.
- How any of this fits the Act's accreditation and register, which were built for data, not agents.

## What the seasons need to show

| Claim | What would show it | Stage |
| --- | --- | --- |
| The blocks are enough for a new service to join without changing them | Services from many builders, each a contract plus a handler, with the "couldn't express" list shrinking each season | 1 |
| A person's side can be built independently of the services | A second person's side, by different authors, that lists and stops slips at services it wasn't written for | 4 |
| Obstruction can be measured | A season incident where a service obstructs the leave side, and the referee and logs catch it | 3, 5 |
| A vocabulary can be settled early from what was built | A moving-house vocabulary drafted from the hack day services (#17) that later services adopt without changing it | 1, 6 |
| Parity rules can be checked by machine | A probe that fails a contract whose leave-side operation is classed higher than its join-side one | 5 |

See the [roadmap](roadmap.md) for the stages, and the [reference guide](reference-guide.md) for the standards and the authority model.
