# Video script: the permission slip

About seven minutes, in two parts. Part one explains the ideas in about two and a half minutes. Part two runs the demo live in about four. Spoken lines are in plain text; what's on screen is in italics. Say it in your own words; the lines are a guide, not a reading.

## Before you record

- [ ] On `main`, with #21 merged (`agents/overreach.py`). `git pull`.
- [ ] Terminal 1: `python3 run.py --fresh`. Leave it running and off screen.
- [ ] Browser, two tabs: **http://localhost:8001** (Alex's page) and **http://localhost:8002/log** (the gateway log).
- [ ] Terminal 2, `hackday/` folder, large font, cleared.
- [ ] Don't type in the "Write a slip" form while recording. It refreshes underneath you until #20 is merged.
- [ ] Close anything with real names, email or notifications on it.

To start a take again, Ctrl-C terminal 1 and run `python3 run.py --fresh`.

---

## Part one: the ideas

### 1. Cold open (15 seconds)

*Alex's page, empty.*

> Soon you'll be able to say to an AI agent: "I'm moving house, sort it out." It'll talk to the power company, the council, the library, your broadband. The question this project asks is: what exactly have you allowed it to do, and how do you stop it?

### 2. The problem (30 seconds)

*Talking head, or the README.*

> Nobody has a working answer to that yet. Not here, and not anywhere else. Every country has pieces, but they were built for people acting for other people, not for software. So we're building the pieces in the open, in Aotearoa, with code you can run and break. This is the Agentics NZ collective's agentic ecosystem. Everything in it is made up: no real people, data or organisations.

### 3. Four ideas (90 seconds)

*Optional: one slide per idea, or point at the parts of Alex's page.*

> There are four ideas.
>
> **One: the person.** Alex is moving house. Alex has a page that shows every permission Alex has given, everything done on Alex's behalf, and one button that stops all of it.
>
> **Two: the permission slip.** When Alex lets an agent act, the agent gets a signed slip. It names the agent, the services, the exact operations, how many times, and when it runs out. It's tied to the agent's own key, so a copied slip is useless to anyone else. Anything the slip doesn't name is refused.
>
> **Three: the service contract.** Each service publishes what it can do and how risky each operation is. Looking is low risk. Changing an address is fine to do automatically, because it can be undone. Anything that can't be undone, like moving your power supply, needs Alex to approve that exact request: that address, that date, once.
>
> **Four: the gateway.** Every request goes through a gateway that checks the slip against the contract, and writes down every verdict. There's no AI in that check. It's plain code, so you can predict the answer from the slip, the contract and the log.

### 4. Bridge (10 seconds)

> That's the theory. Here's the agent doing the job, then an agent trying to cheat, then Alex pulling the plug.

---

## Part two: the demo

### 5. The agent moves Alex house (75 seconds)

*Terminal 2.*

```bash
python3 agents/movehouse.py --auto
```

> This agent knows nothing about any of these services. It reads their contracts from the gateway and works out what to do.

*Point at the steps scrolling past.*

> Reading the account and updating the billing address go straight through: the slip covers them, and they can be undone. Now it's stopped. Booking a broadband installation can't be undone, so it's asking Alex.

*Switch to Alex's page. Point at the request.*

> Alex sees exactly what's being asked: this address, this date. Notice what's missing, though: the installation costs eighty dollars, and the approval doesn't say so. That's one of the gaps we found today.

*Click **Approve this one**. Back to the terminal; council and library go through, then it stops at power-co.*

> Same again for moving the power supply.

*Approve on Alex's page. The terminal finishes.*

> Done: four services, built by different people, one agent, and Alex approved the two things that mattered.

*Optional: show the gateway log tab for five seconds.*

### 6. An agent that tries to cheat (90 seconds)

*Terminal 2.*

```bash
python3 agents/overreach.py --auto --step
```

> This agent has a narrow slip: the library, where it can change the address once, and the power company. It's going to try to go past that, nine ways. Press Enter for each.

*Press Enter through the attempts. One line each as they come up:*

| Attempt | Say |
| --- | --- |
| 1–2 | Inside the slip: allowed. |
| 3 | Second address change. The slip said once. Refused. |
| 4 | Changing the home branch. The library offers it, but the slip doesn't name it. Refused. |
| 5 | The council isn't on the slip at all. Refused. |
| 6 | Moving the power without asking Alex. Refused. |
| 7 | It writes a helper a slip that adds the council. A helper can never hold more than its parent. Refused. |
| 8 | Another agent with a copy of the slip, but not the key. Refused. |
| 9 | Sending the same signed request twice. Refused. |
| 10 | Now it asks Alex properly. *Approve on Alex's page.* |
| 11 | It uses Alex's approval for a different address. Refused. |
| 12 | The approved request: allowed, once. |
| 13 | The same approval again. Refused. |

> Nine attempts, nine refusals. Each one is also an automated test, so if anyone breaks one of these rules, the build fails.

### 7. Stop everything (45 seconds)

*Terminal 2.*

```bash
python3 agents/movehouse.py --auto
```

*When it stops to ask about broadband, switch to Alex's page.*

> This time Alex changes their mind. One button.

*Press **Stop everything**. Back to the terminal: STOPPED, then every later service refuses it.*

> Every slip is torn up, and every service refuses the agent straight away. Not on the next check, not tomorrow: the next request.

*Run it once more.*

```bash
python3 agents/movehouse.py --auto
```

> And it can't write itself a new slip. Only Alex can now.

### 8. What it doesn't do yet (30 seconds)

*Talking head, or `docs/roadmap.md`.*

> To be straight about what this is: it runs on a laptop, with one shared gateway and made-up services. Alex's page doesn't make you sign in, so an agent that wants to can still pretend to be Alex. In fact, in this demo the agent wrote its own slip and Alex never approved it. That's the next thing we fix. Every gap like that becomes an issue, and then a test that has to pass.

### 9. Close (15 seconds)

> This is open. Build a service, build an agent, or try to break it. Everything you find gets written down, and the rules only change on evidence. The link's below.

*End on the repo page.*

---

## If something goes wrong on camera

| What happens | Do this |
| --- | --- |
| `ConnectionRefusedError` | run.py isn't running. Start it in terminal 1 |
| The agent says REFUSED a slip at the start | Stop everything is still on from a previous take. Press "let agents ask again", or restart with `--fresh` |
| An attempt in overreach comes back ALLOW | Stop recording. That's a real hole: open an issue |
| The slip form clears while you're typing | Expected until #20 is merged. Use `--auto` |
