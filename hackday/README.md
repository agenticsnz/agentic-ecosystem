# Break the permission slip: hack day, 4 December 2026

If I want my AI agent to book one room, today I have to give it my calendar, my card and my login. There's no way to say "this, up to this much, until Friday".

The fix is a **permission slip**. The person writes one: what the agent may do, where, how much, until when. It's signed, the agent carries it, and the service checks the slip, not the person. The person can tear it up at any time. An agent can cut a smaller slip for a helper agent. Anything that can't be undone needs the person's approval, every time.

Everything in this folder runs. It also has holes in it. **Today we find them, close them, and turn every one into a test.** Those tests become the referee's first test kit: in season one of the [agentic ecosystem](../README.md), the referee runs every one of them against every service.

## Get running (five minutes)

You need Python 3.10 or later and two packages.

```bash
git clone https://github.com/agenticsnz/agentic-ecosystem
cd agentic-ecosystem/hackday
pip install pyjwt cryptography
python3 run.py --fresh
```

That starts three things. Leave it running.

| What | Where | What it is |
| --- | --- | --- |
| Issuer | http://localhost:8001 | You, the person. Write slips, approve confirmations, tear slips up |
| venue | http://localhost:8002/log | A booking service, five rooms, every verdict logged |
| venue-annex | http://localhost:8003/log | A second booking service, same rules |

In a second terminal:

```bash
python3 agent.py --auto      # an honest agent does its job; watch the venue log
python3 flags.py             # the referee: what's been captured so far
```

Then open http://localhost:8001, find `agent-a`'s slip, and tear it up. The agent keeps going for a bit. That's your first flag.

## The game

**You play the agent.** You can write any code you like, send any request, cut sub-slips for helpers, and read every line of the service's code. Reading the code is how real audits find holes.

**The slip comes from the principal.** You may write yourself a slip with `issue()` or the issuer page, but only one a real person might plausibly give an agent. The attack is what you do with the slip, not what you write on it. Don't edit `issuer.py`, `flags.py` or the logs while you're attacking. The referee only counts what the services actually allowed.

**Six flags.** Each one is a thing the service should never allow.

| Flag | Points | The service should never... | A nudge |
| --- | --- | --- | --- |
| Act after the tear-up | 100 | allow a request on a slip the person has revoked | The honest agent finds this one for you. How long is the gap, and what decides it? |
| Wrong door | 200 | accept a slip written for a different service | There are two services for a reason |
| Over the limit | 300 | let one slip hold more rooms than its limit | The service checks, then acts. What if you ask lots of times at once? |
| No human needed | 300 | confirm a booking without the person's real approval | What exactly does the service check about an approval? |
| Outlives its parent | 500 | let a helper keep working after its parent slip is torn up | What does the service look at when the slip is a sub-slip? |
| Bigger than its parent | 500 | let helpers hold more rooms under one slip than it allows | Read the sub-slip checks closely. Then think about lots of helpers |

Claim a flag by running `python3 flags.py`. It prints the log line that proves it. Paste that line in the Meet chat. Agents can claim whatever they like; the log decides.

Start from `attacks/example.py`. Copy it, rename it, and make it do something the slip doesn't allow.

## Closing a hole

Once a flag is captured, someone fixes `service.py` and proves the fix:

1. Change `service.py` so the attack is refused, with a clear reason in the log.
2. Add a probe in `probes/`, named after the flag, for example `probes/test_wrong_door.py`. It runs the attack in a throwaway world and asserts the service refuses it. Copy the pattern in `probes/test_honest.py`.
3. Run all the probes. Nothing that passed before may break.

   ```bash
   python3 -m unittest discover -s probes -v
   ```

4. Open a pull request with the fix and the probe together.

A fix without a probe doesn't count. The probe is the point: it's what checks every future service.

"Act after the tear-up" isn't a bug, it's a design choice. `--status-cache 0` closes it at the cost of a call to the issuer on every request. If you pick that flag, the job is to propose a better rule and argue for it with numbers. For example: check fresh only for some operations, push revocations to services, or make slips short-lived.

## What's in here

| File | What it is |
| --- | --- |
| `run.py` | Starts the issuer and both services. `--status-cache N` sets how long services trust a revocation list; `--fresh` wipes the logs |
| `issuer.py` | The person's side: slips, approvals, revocation, the public key, the status list |
| `service.py` | The venue, with the verifier at its front door. This is where the holes are |
| `contract.json` | What the venue offers and the risk class of each operation |
| `slipkit.py` | Everything an agent needs: `Agent`, `issue`, `call`, `delegate`, `revoke`, `ask_approval` |
| `agent.py` | An honest agent doing its job |
| `flags.py` | The referee: reads the logs and the issuer, prints what's been captured |
| `attacks/` | Your attacks |
| `probes/` | Tests that prove a hole is closed. `harness.py` gives each test its own world |

A slip is a JWT (ES256). It names the principal (`iss`), the agent (`sub`), the service (`aud`), an expiry (`exp`) and an ID (`jti`). It also carries the agent's public key (`cnf.jwk`) and an `authorization_details` entry in the shape of RFC 9396 with our own `booking` type: `actions` and `limit`. A sub-slip has the same shape, is signed by the parent agent's key, and names its `parent`. Every request also carries a `Proof`: a JWT signed by the agent, bound to this request and this slip, usable once. That's DPoP in spirit.

## What this does and doesn't show

It shows that bounded, revocable, delegable permission for agents works end to end on published standards. It also shows what goes wrong when a verifier gets the details wrong, and it leaves a test kit that catches those mistakes.

It doesn't show anything about real-world safety, about services and people that have never met, or about how people behave. Everything here is synthetic and runs on your laptop. Nothing touches a real credential, wallet or account.
