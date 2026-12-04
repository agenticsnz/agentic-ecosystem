# The permission slip: hack day, 4 December 2026

**Open rails for agents in Aotearoa, starting with moving house.** Problem brief: [PROBLEM-BRIEF.md](PROBLEM-BRIEF.md). Run sheet for organisers: [RUNSHEET.md](RUNSHEET.md).

Moving house in Aotearoa means telling a dozen organisations the same thing, one at a time: the power company, the council, the library, your GP, the electoral roll, your insurer. Soon an agent will do it for you. The question is what it runs on.

This folder is a small version of **digital public infrastructure for agents**: shared rails that any organisation can plug a service into and any agent can act through, with the person in control the whole time.

- **The gateway** checks every request. Is the slip signed by the person? Does it name this service and this operation? Is the use cap spent? Has the slip been torn up? Has the person approved anything that can't be undone? Services never see a credential, and agents never see a password.
- **A service** is a folder: a contract that says what it offers and how risky each operation is, plus a small handler. Drop it in `services/` and it's on the rails.
- **An agent** carries a permission slip from the person. It can cut a narrower slip for a helper. It reads the contracts and works out what to do.
- **The person** sees everything done on their behalf, across every service, and has one button that stops all of it.

**Today's job: grow the ecosystem.** Build the services a move touches, build agents that move someone across services other people built, and improve the rails. At 4:30 one agent moves a person house across everything we've built, and the person stops it with one button.

Everything here is a starting position. What breaks when real services hit the rails is the point.

## Get running (five minutes)

You need Python 3.10 or later and two libraries, PyJWT and cryptography. Get the code:

```bash
git clone https://github.com/agenticsnz/agentic-ecosystem
cd agentic-ecosystem/hackday
```

Then install the libraries. A plain `pip install` fails on many machines now, so use the line for yours:

| Your machine | Install |
| --- | --- |
| **Ubuntu, Debian or WSL** | `sudo apt install python3-jwt python3-cryptography` |
| **macOS** | `python3 -m venv .venv && source .venv/bin/activate && pip install pyjwt cryptography`<br>Run `source .venv/bin/activate` again in every new terminal. |
| **Windows** | Install Python from python.org (not the Microsoft Store), then `py -m pip install pyjwt cryptography`.<br>Type `py` wherever this page says `python3`. |
| **Anything else** | `python3 -m venv .venv`, activate it, then `pip install pyjwt cryptography` |

Check it worked: `python3 gateway.py --check` should list three services. Then start the rails:

```bash
python3 run.py --fresh
```

Leave that running. Open **http://localhost:8001**: that's the person, Alex Morgan, who's moving. In a second terminal:

```bash
python3 agents/movehouse.py --auto
```

The agent reads every service's contract, does each one's moving-house steps, and stops to ask Alex before anything final. Approve it on Alex's page. Then press **Stop everything**: every slip is torn up, so every service refuses the agent. Run the agent again and it can't even get a new slip, because only Alex can write one now. To carry on, write a slip on Alex's page or press "let agents ask again".

`python3 agents/movehouse.py --helpers` does the same, but hands each service to its own helper agent on a narrower slip.

With `--auto` the agent writes its own slip, and Alex never approves it. That's a shortcut for the demo and a known hole (#15): Alex should approve the slip itself, the way Alex approves a `confirm` step.

To watch the rails say no, run `python3 agents/overreach.py --auto` (add `--step` to go one attempt at a time). It gets a narrow slip, then tries to go past it nine ways: using a cap twice, an operation and a service its slip doesn't name, an irreversible step without asking, a helper wider than itself, its slip without its key, a replayed request, and Alex's approval for a different address and then a second time. Approve the one request it makes on Alex's page.

## Pick a role

### Build a service (minutes, with a coding agent)

Pick an organisation involved in moving house that isn't here yet: a GP practice, an insurer, a broadband provider, a bank, a school, the electoral roll, a vet, a gym, a parking permit, NZ Post redirection. Always use a generic name, never a real organisation's. Everything is synthetic.

**Using a coding agent?** Paste this, with your organisation filled in:

```text
In this repo, read hackday/README.md and the services in hackday/services/, then build a new
service for [a GP practice] by copying hackday/services/_template. Rules:
- Use a generic name. No real organisations, people or data: everything is synthetic.
- handler.py is plain logic on dicts: no files, network, subprocess or imports beyond the
  standard library's json, datetime, re and similar.
- The moving-house agent only sends `address`, `date` and `branch`. Use those names. If an
  operation needs anything else, handle it being missing, and note it as a gap.
- Give each operation the right class: observe, autonomous (can be undone) or confirm.
- Run `python3 gateway.py --check`, then `python3 agents/movehouse.py --auto` with run.py
  going, and fix what fails.
- Then, before writing more code, list what this organisation needed that the contract or
  slip couldn't express. Push on it: identity of the agent, caps over time, joint accounts,
  dependencies on other services, consent. That list goes in the pull request description.
```

Read what it built before you open the pull request: it runs on everyone's laptop once merged. Then spend the time you saved on the gaps, or on an agent, an attack or the rails.

1. Copy the template: `cp -r services/_template services/your-service`
2. Edit `contract.json`. Set `name` to the folder name. List the operations. Give each one a `class`:
   - `observe`: the agent can see something.
   - `autonomous`: the agent can change something that can be changed back.
   - `confirm`: it can't be undone, costs money or commits the person, so the person approves each one.

   List your part of the move in `moving_house`, in order.

   **Name parameters the way the agent does.** The moving-house agent only knows three: `address` (the new address), `date` (`YYYY-MM-DD`) and `branch` (a branch or site name). It sends only those of the three that your operation lists in `params`, and nothing else. If an operation needs something it doesn't know, like an account number or a reason, the agent won't send it, so your handler gets nothing for it. Make your handler cope with that, and write it down as a gap: contracts don't share a vocabulary yet.
3. Edit `handler.py`. `handle(op, params, ctx)` gets the person's name in `ctx["person"]` and a dict to keep records in, `ctx["store"]`.
4. Check it: `python3 gateway.py --check`.
5. Restart `run.py` and run `agents/movehouse.py --auto`. Your service is now part of the move, with no change to the agent.
6. Open a pull request. Once it's merged, everyone pulls main and has your service.

**Write down what the contract couldn't say.** Does your service need to know *who* the agent is, not just that it's allowed? A cap per day, not per slip? Two people on one account? A step that depends on another service? Each answer is a gap in the rails. Put it in your pull request description. That list is today's most important output.

### Build an agent

Write an agent that does something useful across services other people built, through the rails. `agents/movehouse.py` is the pattern: read the contracts from the gateway, follow the slip, ask for approval when the contract says so.

Ideas:
- An agent that works out what slip to ask for before it starts, and asks the person for exactly that and nothing more.
- A checker that confirms every service has the new address afterwards and reports the stragglers.
- An agent that splits the move across helpers with the narrowest slip each.
- A different life event: someone's died, a baby's arrived, a business is starting. Which services does it touch, and which contracts are missing?

### Improve the rails

The gateway and the person's page are deliberately small. Pick one, write a probe for it in `probes/`, then build it:

- **Push revocation.** The gateway checks the revocation list on every request (`--status-cache 0`). That's simple, and it makes every request depend on the issuer. Can the issuer push revocations to the gateway instead? What happens when the issuer is down?
- **Helpers of helpers.** Sub-slips go one level deep today. Make chains work, with each hop narrower than the last, and revoking any link stopping everything below it.
- **Purpose.** A slip carries a `purpose` that nothing checks. Should services see it? Refuse requests outside it?
- **A better page for the person.** Plain-language summaries: "Your agent changed your address at 3 services and moved your power supply on 20 December."
- **Services outside Python.** Let a service register a URL instead of a handler, so the gateway forwards to it. Then anyone can build in any language.
- **Contract checks.** `--check` is basic. What else should a service prove before it joins?
- **Know who the person is.** The issuer tells the person from an agent only by request type, so anyone who can reach it can write slips, approve or lift a stop. Make the person sign in.

Whatever you find, open an [issue](https://github.com/agenticsnz/agentic-ecosystem/issues/new/choose): a gap, a hole, a bug or an idea. The [roadmap](../docs/roadmap.md) is built from them.

### Try to break it

Start from `attacks/example.py`. Make an agent do something its slip doesn't allow, at a service someone else built. The gateway already refuses a lot: `probes/test_rails.py` lists 19 attempts it stops. Find the twentieth. When you do, write it as a probe that fails, then help fix it.

## Rules for the day

- **Everything is synthetic.** No real people, no real organisations, no real data.
- **The rails freeze at 3:30.** Changes to `gateway.py`, `issuer.py`, `common.py` and `slipkit.py` need a probe and must keep every existing probe passing: `python3 -m unittest discover -s probes -v`.
- **Services and agents can change any time**, but `gateway.py --check` must pass.
- **One pull request per service, agent or rails change.** Merge early and often, and pull main often.

## What's in here

| Path | What it is |
| --- | --- |
| `run.py` | Starts the person's issuer and the gateway |
| `gateway.py` | The rails: loads services, checks every request, logs every verdict. `--check` validates services |
| `issuer.py` | The person: slips, approvals, what was done on their behalf, Stop everything |
| `services/` | One folder per service. `_template/` is the one to copy |
| `agents/movehouse.py` | An agent that moves a person house across every service on the rails |
| `agents/overreach.py` | An agent that tries to go past its slip, nine ways. Every attempt should be refused |
| `slipkit.py` | Everything an agent needs: `issue`, `call`, `delegate`, `ask_approval`, `revoke`, `services` |
| `probes/` | What the rails must refuse, as tests. Season one's referee runs them all |
| `attacks/` | Where attacks go |

A slip is a JWT signed with the person's key (ES256). It names the agent (`sub`), the services (`aud`), an expiry, an ID, and the agent's public key (`cnf`). It also carries one `authorization_details` entry per service: the operations allowed and optional `max_uses`. That's the RFC 9396 shape. Each request also carries a single-use `Proof` signed by the agent and bound to the request and the slip, which is DPoP in spirit. Approvals for `confirm` operations are signed by the person and cover one exact request.

## What this is, and isn't

It **is** a working model of the shared rails an agentic economy needs: consent the person controls, many services from many builders, agents that act across them, and one place to see and stop it all. It's open for anyone to extend, and it leaves evidence about where the rails need to grow.

It **isn't** production, a standard, or connected to anything real. One gateway stands in for what would really be split between the person's side and each service's own front door. That trade-off is a question for season one of the [agentic ecosystem](../README.md).
