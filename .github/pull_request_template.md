<!-- One pull request per service, agent or rails change. Keep it short. -->

**What this is:** <!-- e.g. "a GP practice service: view your record, change your address, transfer to a new practice (confirm)" -->

**What the contract or slip couldn't say:**
<!--
The most important part of the day. What did you want to express and couldn't?
Who the agent is, not just that it's allowed? A cap per day, not per slip? Two people on one account?
A step that depends on another service? A parameter the agent doesn't send? Write "nothing" only if you pushed and found nothing.
-->
-

**Shown:** <!-- what you ran: gateway.py --check, movehouse.py --auto, probes -->

**Not shown:** <!-- what you didn't test -->

- [ ] Everything is synthetic: no real people, data or organisation names
- [ ] For a service: `handler.py` is plain logic on dicts (no files, network or system calls)
