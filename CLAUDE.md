# Context for AI agents working in this repo

Read this first. It's written so a new agent session, or a new human contributor, can pick up the work without the conversations that produced it.

## What this is

**The agentic ecosystem** is an open project of the Agentics NZ collective: a live, governed world for testing how software agents should be given authority, built in the open in Aotearoa New Zealand. Services publish contracts. People give agents bounded, revocable permission. Agents act across services built by different people. Some agents are built to misbehave on purpose. Everything is logged, and the rules change only on evidence.

The aim is to build for Aotearoa: to show, with working code and published evidence, what **digital public infrastructure (DPI) for agents** should look like here, before the defaults get set elsewhere.

It is an independent collective project. It doesn't speak for any agency or employer, it is not a standard, and it touches no real systems or data.

## Why it matters

As at late 2026, no country has a working governance model for AI agents acting on behalf of people or organisations. Every jurisdiction holds pieces. India, the EU, Estonia, Singapore, Brazil, the UK and Australia all have bounded-delegation instruments, but those instruments were built for humans delegating to humans, or for payees. Everything aimed specifically at agents is still a proposal, pilot or draft. A doctrine has nonetheless converged:

- an agent acts under a **mandate**, and has no legal personality of its own
- reasoning can be non-deterministic, but **authority is deterministic** and enforced outside the model
- **exposure is bounded** by caps, expiry and reversibility
- an **accountable human or organisation** stands behind every agent

New Zealand can't import a model, because none exists. It can assemble one from proven parts. This repo is where the collective builds and breaks those parts in public.

## Principles

1. **The person stays in control.** They can see what was done on their behalf across every service, and stop all of it with one action. Cross-service revocation is unsolved everywhere, so we treat it as a core feature.
2. **Deterministic enforcement, outside the model.** No model sits in the enforcement path. A verdict must be predictable from the slip, the contract and the log alone.
3. **Bounded by default.** Every permission names its operations, caps and expiry. Anything not named is refused. Anything irreversible needs the person's approval of that exact request.
4. **Authority only narrows.** A helper never holds more than its parent, counted across the whole delegation tree, not just slip by slip.
5. **Evidence decides.** Agents can claim whatever they like; the log decides. Whoever holds the record of what was instructed decides disputes, so the record matters as much as the enforcement.
6. **Profile, don't invent.** Use mature standards as they are: OAuth token exchange (RFC 8693), Rich Authorization Requests (RFC 9396), DPoP (RFC 9449), SD-JWT (RFC 9901), FAPI 2.0, OpenID Federation. Write as little new standard as possible, and keep anything built on drafts revisable.
7. **Shared rails, many builders.** Joining should be cheap: a service is a contract plus a small handler. The rails are the public good; what people build on them is theirs.
8. **Join what exists before building new.** Prefer exposing and connecting over adding layers. Every extra layer is a cost someone pays forever.
9. **Inclusion is first-class.** Not everyone will run an agent. A human representative should use the same permission model as a software agent.
10. **Framework-free and auditable.** Plain Python, the standard library plus PyJWT, readable in an afternoon. No framework lock-in on the rails.

## The model, briefly

| Part | What it is |
| --- | --- |
| Person (principal) | Issues permission slips, approves anything final, sees everything done on their behalf, revokes |
| Permission slip | A signed credential (JWT, ES256) naming the agent, the services, the operations, optional use caps, an expiry, and the agent's key |
| Agent | Carries a slip. Can cut a narrower sub-slip for a helper. Proves possession of its key on every request |
| Service | Publishes a contract: operations, each with a risk class (`observe`, `autonomous` or `confirm`) and whether it can be reversed |
| Gateway | Checks every request against the slip and the contract, then logs it. Season one runs one shared gateway. In the real world this function splits between a broker on the person's side and each service's own front door |
| Referee and authority panel | Season machinery: probes every service, reads the logs, sets the rules between seasons. See `docs/how-a-season-works.md` |

The full design is in `docs/reference-guide.md`, which covers the authority model, threat model, standards and international reference points. The design is ahead of the build: `docs/roadmap.md` says what's real, what's simplified and what's only designed. Don't describe designed parts (signed log, tiers, register, referee) as working.

## Repo map

| Path | What |
| --- | --- |
| `README.md` | Front door |
| `docs/pitch-brief.md` | The idea on one page |
| `docs/how-a-season-works.md` | Six-week seasons: roles, frozen rules, scoring |
| `docs/reference-guide.md` | The deep version. Can be handed to an agent along with a role |
| `docs/roadmap.md` | What's built, and the stages from here. Driven by issues |
| `docs/blueprint.md` | Generic building blocks instead of one spec per sector, and designation rebuilt on them. A draft position |
| `.github/` | CI (services load, probes pass on Linux and Windows, handlers are plain logic), pull request and issue templates |
| `hackday/` | **The permission slip**, the 4 December 2026 hack day build. Start with `hackday/README.md` |
| `hackday/PROBLEM-BRIEF.md` | The hack day problem brief, in the board's sticky format |
| `hackday/RUNSHEET.md` | How the day runs |

## The hack day build (`hackday/`)

The theme is moving house: one life event that touches many organisations, so an agent's value is obvious and services built by different people have to work together.

- `python3 run.py --fresh` starts the person's issuer (http://localhost:8001) and the gateway (http://localhost:8002).
- `python3 agents/movehouse.py --auto` moves the person, Alex Morgan, across every service on the gateway, working only from the contracts. Approve the final step on the person's page.
- `python3 gateway.py --check` validates every service in `services/`.
- `python3 -m unittest discover -s probes -v` runs 19 probes: attempts the rails must refuse. Every change to the rails must keep them passing, and every hole found becomes a new probe.
- A new service is a copy of `services/_template/`, with `name` in its contract matching the folder name.

What the day should produce: services built by different people, at least one agent working across them, and above all **the list of what the contracts and slips couldn't express**. That list goes in pull request descriptions and becomes the next draft of the authority profile.

## Decisions already made

- **Use "services" and "service builders"** for what's built here. Regulatory language (designation, data holders, accreditation) is fine where it's about the landscape, as in `docs/blueprint.md`: designation is part of how this would land.
- **Everything is synthetic.** No real people, data or organisations, and no real organisation names for services. Use generic names: a power company, the council.
- **The project is independent.** It doesn't speak for any agency or employer.
- **Te ao Māori.** The README carries a one-line acknowledgement. Whether and how to seek Māori guidance is a decision for the collective. Don't add te reo naming, borrowed concepts or claims of alignment.
- **Licence: MIT for now.** Apache 2.0 for code plus CC BY 4.0 for docs has been discussed and must be settled before the first external contribution beyond the hack day.
- **One shared gateway in season one is a deliberate simplification.** Say so whenever it matters.
- **No model in the enforcement path.** Ever.
- **The hack day is not a capture-the-flag game.** That version was built and dropped, because planted holes teach nothing new. Its six holes are closed and covered by probes.

## Working conventions

- Commits are authored by the human contributor. An AI co-author trailer is fine; an AI as sole author is not.
- Open one pull request per service, agent or rails change. The probes must pass. `main` is protected: changes go through pull requests, and the CI checks must pass.
- Findings go in issues, one per finding: `gap`, `hole`, `bug` or `idea`. A rails change starts from an issue and adds a probe that fails first. Maintainers label issues with a roadmap stage.
- Keep the docs matching the code. When they disagree, open an issue saying which is right.
- During the hack day the rails freeze at 3:30pm. After that, only services and agents change.
- Write plainly. Lead with what's wrong. Don't overclaim: say what was shown, and what wasn't.

## Where it goes next

Season one runs the ecosystem as a live world: services, agents, malicious agents, a referee running the probes, and an authority panel publishing what happened. The questions it should push on are the ones no jurisdiction has solved:

- who carries the loss when an agent acts within its mandate but against the person's intent
- who holds the evidence of what the person actually instructed
- revoking one agent across every service at once
- consent for open-ended tasks
- delegation chains more than one hop deep
- who may operate an agent at all

Hack day findings feed directly into these.
