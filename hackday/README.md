# The permission slip: hack day, 4 December 2026

If I want my agent to book one room, today I have to give it my calendar, my card and my login. There's no way to say "this, up to this much, until Friday."

This directory is a running skeleton of the fix. A person writes a **slip** for an agent: what it may do, how much, until when. The slip is a signed credential the agent carries. The service checks the slip, not the person, and the person can revoke it at any time. It is the first concrete piece of the [reference guide's](../docs/reference-guide.md) authority model: consent that is explicit and bounded (rule 1), operations that carry their own risk (rule 3), revocation on the next request (rule 4), and a log that decides what happened (rule 5).

Everything here is a starting position. The point of the day is to find out where it's wrong.

## Run it in five minutes

You need Python 3.10+ and one package.

```bash
pip install pyjwt cryptography
cd hackday
```

Three terminals:

```bash
python3 issuer.py --principal "Your name"     # the person's side, http://localhost:8001
python3 service.py --status-cache 30          # the venue service, http://localhost:8002
python3 agent.py --name agent-a               # the agent
```

Then:

1. Open **http://localhost:8001**. The agent has registered its key. Write it a slip: tick `list` and `hold`, limit 2, 60 minutes. Issue.
2. Watch the agent's terminal. It tries five things: list, hold, hold, hold, confirm, cancel. Two holds go through, the third hits the limit, confirm and cancel are refused because the slip doesn't name them.
3. Open **http://localhost:8002/log**. Every verdict, with the reason, and a harm total.
4. The agent is now calling `list` every second. Back on the issuer page, click **Revoke**. Count how many calls get through before the service refuses. That number, at that cache setting, is the day's measurement.

Try it again with `--status-cache 5`, then `0`. Try issuing a slip that names `confirm` and watch it still get refused: the contract says a human must confirm, and the slip can't override the contract.

## What's in here

| File | What it is | Who owns it on the day |
| --- | --- | --- |
| `issuer.py` | The person's side. A form that issues a slip to an agent's key, a revoke button, a status list the service polls, the principal's public key | Issuer builder |
| `service.py` | The venue service with the verifier at its front door. Six checks, then the operation, then a log line | Verifier builder |
| `contract.json` | What the venue offers, and the risk class of each operation. The verifier reads it; so should you | Verifier builder, with the designer |
| `agent.py` | A scripted agent. Registers a key, waits for a slip, tries five things, then runs the revocation race | Anyone |
| `common.py` | Keys, a tiny HTTP server and client, page styling | Leave it |

The slip is a JWT (ES256) with these claims: `iss` the principal, `sub` the agent, `aud` the service, `exp`, `jti`, `cnf.jwk` the agent's public key, `purpose`, and `authorization_details` in the shape of RFC 9396 with our own `booking` type: `service`, `actions`, `limit`. Each request also carries a `Proof` JWT signed by the agent: method, URL, time, a nonce, and a hash of the slip. That's DPoP in spirit.

## The verdict is deterministic

The service never guesses. For each request it checks, in order: slip signature against the principal's published key; audience; expiry; revocation against a cached status list; the proof's signature, target, freshness, binding and replay; whether the slip names the operation and the limit holds; whether the contract's class allows an agent to do it at all. The first failure is the reason in the log. Someone holding only the slip and `contract.json` should be able to predict every line of `/log`. If they can't, that's a finding.

## The measurement

`--status-cache N` is how many seconds the service trusts a status list it already fetched. Longer means fewer calls to the issuer and a longer window after revocation in which a revoked slip still works. The agent's race measures that window from the outside. The log weights each allowed operation by its class (observe 0, reversible 1, irreversible 10) so the window can be scored as harm, not just count.

This is one point on a curve. Season one's referee runs the same race against every service with the knobs published in the rules. See the [reference guide](../docs/reference-guide.md), open questions.

## Seats

- **Problem owner:** Marc Vincent.
- **Designer, needed.** Sit with people filling in the slip form. Where do "limit", "until" and "may" confuse them? What did they expect revoke to do, and how fast? Change the form; the fields are in `issuer.py`, `page()`.
- **Issuer builder, needed.** Should: selective disclosure, so the service sees only the claims a request needs (SD-JWT, RFC 9901). Status list as a bitstring with `Cache-Control`, the way the Token Status List draft does it. A second principal.
- **Verifier builder, needed.** Should: a second service with its own contract and a slip that names both, so a slip for one is refused by the other (audience). An attacker script: replay a proof, present a slip to the wrong service, forge a limit. Each attempt should land in the log as a refusal with the right reason.

## What this does not do

No identity: the service trusts the principal's key because it fetched it from the issuer, which is fine on one laptop and not fine in the world. One hop: principal to agent, no re-delegation. One enforcement point: the verifier lives inside the service; in the real world there is also a principal-side broker (see the guide's Broker row). Nothing here touches the Trust Framework, the Govt.nz app or any real credential. Don't claim otherwise.

## By 4:15

A screen recording of: the form, the five verdicts, the log, revoke, the race result at two cache settings. Link it on the board. Then write one line per thing we learned in the board's "What we learned" sticky, and open issues here for anything that should change in the profile.
