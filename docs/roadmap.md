# Roadmap

Where the build is today, where it goes next, and how we decide the order. The order is a proposal: [issues](https://github.com/agenticsnz/agentic-ecosystem/issues) and the evidence from play decide it, and this page is updated to match.

## Where we are

The hack day build in `hackday/` is a working, deliberately small version of the rails. It runs on one laptop: a person's issuer, one shared gateway, and services that plug into it as Python. Nineteen probes test what it refuses.

**Real, and tested by the probes:**

- **Signed permission slips.** ES256 JWTs naming the agent, the services, the operations, optional use caps and an expiry. Grants use the RFC 9396 `authorization_details` shape with our own `service` type.
- **Proof of possession.** A slip only works with the agent's key, through a fresh, single-use proof on every request, bound to the method, the URL and the slip. The idea of DPoP (RFC 9449), not its exact wire format.
- **Authority that only narrows.** A helper's sub-slip can't name more services, more actions, higher caps or a later expiry than its parent. Caps count across the whole delegation tree.
- **Approval of an exact request.** A `confirm` operation needs the person's signature over that slip, service, operation and parameters, usable once.
- **Revocation on the next request,** and Stop everything, which also stops agents getting new slips.
- **Contracts with risk classes** (`observe`, `autonomous`, `confirm`), checked when a service loads. An irreversible operation can't be autonomous.
- **Deterministic enforcement, no model in the path.** Every verdict follows from the slip, the contract and the gateway's state.

**Simplified:**

- **One shared gateway.** In the real world this splits into a broker on the person's side and each service's own front door.
- **Services run inside the gateway** as Python, which means a merged service runs on every laptop that pulls main.
- **One hop of delegation.** The gateway checks a parent and a child, not longer chains.
- **Sub-slips are signed by the agent** directly, not obtained through RFC 8693 token exchange.
- **State lives in memory,** and the log is a plain file: not signed, not append-only.

**Designed, not built** (see the [reference guide](reference-guide.md)):

- **Identity.** The issuer doesn't authenticate the person. It tells the person from an agent only by request type. Nothing records who operates an agent.
- **Evidence.** No signed, replayable log, and no shared evidence format.
- **Governance in code.** No tiers, register, referee or policy engine.
- **Most of the named standards.** RFC 8693 token exchange, FAPI 2.0, OpenID Federation, SD-JWT and token status lists are referenced in the principles but not used.

## How the roadmap moves

1. **Findings become issues.** Every gap from a pull request, every hole found in the rails, every bug and every idea gets an issue, using the templates. One finding per issue.
2. **Issues get a stage.** A maintainer labels each issue with the stage below that it belongs to, or `later`. Issues that don't fit any stage are the most interesting: they may mean the stages are wrong.
3. **The rails change only with a probe.** A rails change starts from an issue, adds a probe that fails first, and keeps every existing probe passing.
4. **Between seasons, the stages are reordered on evidence.** What broke in play moves up. The reasons are published with the change, as for any other rule.

Labels: `gap` (something the contracts or slips couldn't express), `hole` (a way through the rails), `bug`, `idea`, plus `rails`, `service`, `agent`, `docs`, and `stage-1` to `stage-6` or `later`.

## Stages

Each stage ends with evidence, not a feature list. "Done when" names what a probe, a log or a referee must show.

### 1. Services leave the gateway

A service registers a URL and publishes its contract there. The gateway forwards each allowed request to it. Services can be written in any language and run anywhere, and nobody's laptop runs anyone else's code.

**Done when:** a service written in another language joins, and every probe passes against it.

### 2. Identity for people and operators

The person authenticates to their issuer before writing a slip, approving or stopping anything. Every agent is registered with an accountable operator: a person or organisation that answers for it.

**Done when:** a probe shows that writing a slip, approving or lifting a stop without the person's authentication is refused, and every log entry names the agent's operator.

### 3. Evidence that can be replayed

One log format, signed and append-only, for every decision. A replay tool reproduces every verdict from the slips, contracts and log alone.

**Done when:** the referee replays a day's log and gets the same verdicts, and an altered or dropped entry fails verification.

### 4. The gateway splits

A broker on the person's side holds their authority and hands agents narrower, short-lived slips. Each service runs its own front door that verifies for itself. Revocation reaches every front door, by push or by a published status list, and the lag is measured. Slip and proof formats move to the standards as written (RFC 8693, RFC 9449) where the split needs interoperability.

**Done when:** two gateways written by different people pass the same probe suite, and revocation lag across them is measured and published.

### 5. Governance in code

A register of services, agents and operators. Trust tiers from probe results and clean logs. A referee that runs the probes on a schedule and at random. Panel decisions recorded in the public log, with reasons.

**Done when:** a service is promoted or demoted by the referee's evidence, with nobody editing configuration by hand, and the panel's ruling on it is in the log.

### 6. Many of everything

Many people, issuers, brokers, operators and services, run by different members. Delegation chains more than one hop deep. One action by the person stops an agent everywhere it acts.

**Done when:** a person stops an agent acting across services run by different operators, and every service refuses it within a published bound.

## What makes it complex, and which stage meets it

| As the world grows | What breaks | Stage |
| --- | --- | --- |
| Services in many languages, run by many people | Shared code on everyone's machine; trust in each handler | 1 |
| Agents nobody can trace to a person | Who answers when an agent acts within its slip but against intent | 2 |
| Disputes | Whoever holds the record of what was instructed decides | 3 |
| More than one gateway | Revocation, caps and approvals must hold across operators | 4 |
| Many services of uneven quality | Which ones may agents use without a human tap | 5 |
| Open-ended tasks and long chains | Consent the person can understand; authority that still only narrows | 6 |

These match the questions in [CLAUDE.md](../CLAUDE.md) under "Where it goes next", which no jurisdiction has solved yet.

## Always in progress

- **Probes.** Every hole found becomes a probe. The probe suite becomes the referee's test kit.
- **The authority profile.** The gaps list from each event is the next draft's input.
- **Docs that match the code.** When the build and the [reference guide](reference-guide.md) disagree, say which is right in an issue and fix the other.
