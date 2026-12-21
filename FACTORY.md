# FACTORY.md

I'm Arya. This is how I set the factory up, and where it broke.

Status at submission: the real BAND room stayed empty for the whole
13.5-hour recording, so the Exposure service was never built and
`stage-1/` is only a gap note. `room.json` is the earlier dry-run export.
The verified run in this repo is my local factory core, not a BAND run.
The README says the same; I'm not going to tell two stories.

## What this factory is
A three-seat coding-agent factory. A job is pasted into the room; the seats plan it,
build it, and check it with no human steering during the run. The mandates are generic:
another team building something completely different could use them as they are.

## Seats
| Seat | Mandate | Runtime | Model |
| --- | --- | --- | --- |
| Planner | `mandates/planner.md` | OpenCode 1.19.6 via BAND Desktop 0.6.3 (seat `df-planner`) | `opencode/deepseek-v4.1-flash-free` |
| Builder | `mandates/builder.md` | OpenCode 1.19.6 via BAND Desktop 0.6.3 (seat `df-builder`) | `opencode/deepseek-v4.1-flash-free` |
| Checker | `mandates/checker.md` | OpenCode 1.19.6 via BAND Desktop 0.6.3 (seat `df-checker`) | `opencode/deepseek-v4.1-flash-free` |

Runtime/model rule: BAND Desktop provides no model access; it runs a coding agent
already installed and signed in on the machine. Exact agent and model names are
written into this table from the readiness evidence, never guessed. Any API key a
seat needs lives only in the Secure Vault — never in chat, never in this repo,
never in the room. Configuration here is referenced by environment-variable name only.

## How a run flows
1. The job text is pasted into the room. It is the only task-specific input;
   mandates never contain task detail.
2. Planner posts a staged plan with acceptance checks per stage.
3. Builder implements one stage at a time and hands off with commands and evidence.
4. Checker verifies from a clean checkout, files defects, and signs off or fails the stage.
5. Stages repeat until the Planner's definition of done is met and the Checker
   passes the final clean-container, no-outbound-network start.

## Clean-container route (verified 2026-12-16)
Docker 20.10.24 is usable without sudo by the operator account (docker group).
Offline smoke test PASS: `docker build --network=none --pull=false` from
`scratch` with a static binary, then `docker run --rm --network none` printed
the expected output. No base image was pulled and no network was used, so the
build-and-start route works with zero outbound access. The same commands, run
against the real service `Dockerfile`, are the Checker sign-off gate.

## Autonomy, timebox, and loop limits
- The run continues with no human steering. Seats resolve ambiguity themselves,
  record assumptions in handoffs, and never wait for a human reply.
- The Planner timeboxes every stage; stage timeboxes sum to at most 80% of the
  total run budget, with 20% reserve for final verification and packaging.
  Progress notes at 50% and 80% of a stage timebox; at 100% the stage is cut
  to what already passes, or re-planned smaller.
- Factory loop limit: at most 3 Builder–Checker fix cycles per stage and at most
  2 re-plans of the same stage. On either limit, scope is cut to the largest
  subset that already passes and the cut is recorded.

## Rooms

Dry runs went in a separate room. The real room was only for the real run.
That separation is why I can say plainly which export is which.

## What I would fix next

The seats were online and the mandates loaded, but nothing kicked the real
room off. Next time I want a heartbeat check in the first ten minutes that
fails loudly if no seat has posted, instead of finding an empty room after
13 hours.
