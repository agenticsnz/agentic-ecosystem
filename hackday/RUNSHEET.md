# Run sheet: Break the permission slip, 4 December 2026

For Marc and whoever covers the first hour. Everything happens on the Google Meet link and in this repo.

## Before 9:00

- [ ] Pull request merged so `hackday/` is on main.
- [ ] On your own laptop: `cd hackday && pip install pyjwt cryptography && python3 run.py --fresh`, then `python3 agent.py --auto` and `python3 flags.py`. All three should work.
- [ ] Someone agrees to cover 9:45–10:30 (see below).
- [ ] The Mural stickies are updated.

## 9:00–9:45: welcome and project matching (Marc, from the car)

The 30-second pitch:

> "If you want an AI agent to book you a room, today you hand it your login. We've built the alternative: a permission slip. What it may do, how much, until when. The service checks the slip, you can tear it up any time, and an agent can cut a smaller slip for a helper. It all runs, and it's got six holes in it. Today we capture them, close them, and turn every one into a test. Those tests become the referee's test kit for the agentic ecosystem. Repo's in the chat: agenticsnz/agentic-ecosystem, hackday folder, running in five minutes."

Post in the chat: `https://github.com/agenticsnz/agentic-ecosystem/tree/main/hackday`

## 9:45–10:30: without Marc

Whoever covers this says three things:

1. "Clone the repo, follow the README's five-minute start, and run `flags.py`. You should see six open flags."
2. "Run the honest agent and tear up its slip. That's flag one. Paste your `flags.py` line in the chat when you get it."
3. "Then pick a flag and go. Start from `attacks/example.py`."

That's all. The README carries the rest.

## How to split people

| Turnout | How |
| --- | --- |
| 1–2 | Everyone attacks. Close holes after lunch, one probe each |
| 3–5 | Everyone attacks until lunch. After lunch, whoever captured a flag closes it and writes its probe |
| 6+ | Two teams from 10:30. Attackers capture; defenders close each hole as it's claimed and write the probe. Swap after lunch |

Someone who doesn't want to code can own the scoreboard (the `flags.py` output and claims, posted to the board) and the demo video.

## The day

| Time | What | Done when |
| --- | --- | --- |
| 9:45 | Everyone running, flag one captured | Every laptop shows "CAPTURED Act after the tear-up" |
| 10:30 | Marc back. Quick check-in: who's on which flag | Every flag has a name against it |
| 12:30 | Lunch. Post the scoreboard to the board | Claims in chat, ideally three or more flags |
| 13:30 | Closing holes: fix plus probe, one pull request each | Probes pass: `python3 -m unittest discover -s probes -v` |
| 15:30 | Freeze. Merge the fixes. Run the captures again against the fixed service | `flags.py` shows them refused |
| 15:45 | Record the demo | Linked on the board by 16:15 |
| 16:30 | Present | Five minutes |

Merging: fixes touch the same file, so merge one at a time and rerun the probes after each. If two fixes conflict, keep the one with the better probe.

## The five-minute presentation

1. **The problem, 30 seconds.** Agents get your whole login today.
2. **The slip working, 60 seconds, live.** The honest agent: two holds in, the third refused, a confirm refused without an approval.
3. **The best capture, 90 seconds.** Replay it live. "Outlives its parent" or "bigger than its parent" are the most agent-specific; show one of them if anyone got it.
4. **The fix and the probe, 60 seconds.** The same attack, now refused, and the probe that proves it.
5. **What we leave behind, 30 seconds.** N probes in the referee's test kit. Season one runs them against every service. Rule changes we'd propose, if any. The revocation question we didn't settle.

## If it goes wrong

- **Someone can't install.** Pair them with someone who can, sharing a screen. Or they own the scoreboard.
- **Nobody captures anything by 11:00.** Give out the nudges in the README one flag at a time, starting with "Wrong door".
- **Everything's captured by lunch.** Good. The afternoon is all fixes and probes, then the stretch question: what should the ecosystem's revocation rule be, and why?
- **The service is broken by a bad fix.** `git stash`, rerun the probes, and try again.
