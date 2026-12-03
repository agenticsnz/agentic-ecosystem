# Run sheet: The permission slip, 4 December 2026

For Marc and whoever covers 9:45–10:30. Everything happens on the Google Meet link and in this repo.

## Before 9:00

- [ ] The pull request is merged, so `hackday/` is on main.
- [ ] On your laptop: `cd hackday && pip install pyjwt cryptography && python3 run.py --fresh`, then `python3 agents/movehouse.py --auto`, and approve on http://localhost:8001. Seven steps across three services.
- [ ] Someone agrees to cover 9:45–10:30.
- [ ] The Mural stickies are updated.
- [ ] `main` is protected: pull requests only, and the checks must pass.
- [ ] A second person can merge.

## 9:00–9:45: the 30-second pitch (Marc, from the car)

> "The permission slip. Moving house means telling a dozen organisations the same thing. Soon an agent will do it for you. The question is what it runs on. We've built a small version of the rails: a gateway any service plugs into, permission slips the person controls, one page showing everything done on their behalf, and one button to stop it. Three services are on it. By 4:30 we want twenty, built by different people, and one agent moving someone house across all of them. With a coding agent a service takes minutes, so build one, then build an agent, improve the rails, or try to break them. Repo's in the chat."

Post in the chat: `https://github.com/agenticsnz/agentic-ecosystem/tree/main/hackday`

## 9:45–10:30: without Marc

The cover person says:

1. "Clone it, follow the README's five-minute start, run the moving-house agent, and press Stop everything."
2. "Then pick a role from the README. Most people should build a service. Pick an organisation a move touches that isn't there yet, and say which in the chat so nobody doubles up."
3. "Open a pull request as soon as your service passes `gateway.py --check`. Merge early."

Keep a list in the chat of who's building which service.

## Who does what

| Turnout | Split |
| --- | --- |
| 1–3 | Everyone builds two or three services before 11, then an agent or an attack. Marc merges and runs the move each hour |
| 4–7 | Everyone builds a service first. From 11: one or two on agents (a second life event), one attacker, one on the rails |
| 8+ | Everyone builds a service first. From 11: agents, two on the rails (person authentication on the issuer, push revocation, the person's page), two attackers |

Services are the warm-up, not the day. Once a person's first service is merged, move them on.

If someone doesn't want to code, they can keep the "what the contract couldn't say" list on the board, and own the demo video.

## The day

| Time | What | Done when |
| --- | --- | --- |
| 9:45 | Everyone running | Every laptop has done the three-service move |
| 10:30 | Marc back. Check-in: who's on what | Every person has a service, agent or rails change |
| 11:00 | First merges | Five or more services on main. Marc shares his screen and runs the move on main |
| 12:00 | More merges | Ten or more services on main |
| 12:30 | Lunch. Marc pulls main and runs the move, screen shared | One run across everything merged so far, with the gaps read out |
| 13:30 | More services. Agents and rails changes | `python3 -m unittest discover -s probes -v` passes on main |
| 15:30 | Rails freeze. Last merges | Main runs clean |
| 15:45 | Record the demo | Linked on the board by 16:15 |
| 16:30 | Present | Five minutes |

**Merging:** services each live in their own folder, so they rarely conflict. Rails changes touch shared files, so merge them one at a time and rerun the probes after each.

**Before you merge, every time.** A merged `handler.py` runs on every laptop that pulls main.
1. The checks are green: every service loads, probes pass on Linux, macOS and Windows, and the handler is plain logic. If the plain-logic check is red, read the handler and decide, and say why in the pull request.
2. Read the handler. It should be a few lines of dict logic.
3. The names are generic and the data is synthetic. Coding agents reach for real organisation names.
4. The description says what the contract couldn't say. If it's blank, ask before merging.

Give a second person merge rights before the day, so it isn't all on Marc.

## The five-minute presentation

1. **30 seconds:** moving house means telling a dozen organisations. What should an agent run on?
2. **90 seconds, live:** pull main, `run.py`, `movehouse.py --auto`. The agent moves Alex across N services built by N people today. Approve the final step on Alex's page. Show "done on your behalf".
3. **30 seconds:** press Stop everything and run it again. The agent can't get a new slip: only Alex can write one now.
4. **90 seconds:** what the rails couldn't say. The list from the pull requests: the contract gaps, the consent gaps, what the gateway was missing. This is the finding.
5. **30 seconds:** what's next. The probes become the referee's test kit. The gaps become the authority profile's next draft. Season one runs it as a live ecosystem.

## If it goes wrong

- **Someone can't install.** Pair them with someone who can, or give them the gaps list.
- **Few services by lunch.** Marc builds one live in the Meet with a coding agent, start to finish. That's the demo of how cheap joining is.
- **Services but no gaps.** Coding agents fit the contract neatly and report nothing. Ask each builder, in the chat: "what did your organisation need that the contract couldn't say?"
- **A merge breaks main.** Revert it, rerun the probes, and have the author fix it on their branch.
- **The agent can't do a new service's steps.** Usually a parameter name. The agent passes `address`, `date` and `branch`; anything else is a gap worth writing down.
