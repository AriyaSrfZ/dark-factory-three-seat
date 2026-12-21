# Dark Factory

I'm Arya (HaroSS), solo. This is my Dark Factory entry: three coding-agent
seats — Planner, Builder, Checker — each with its own generic mandate, meant
to take a job in a BAND room and ship it with no steering from me.

Straight up, because it matters for judging: the real room never ran. I set
the seats up, a dry run in a separate room worked (that's the export in
`room.json`, page 1 only), then I recorded the real room for 13.5 hours and
it stayed empty. The seats never built the Exposure service, so `stage-1/`
is just a note saying that. I didn't hand-write a substitute and call it
agent output.

What I did build and can prove is the local factory core in `factory.py`:
a bounded Builder/Checker loop (max 3 passes), a hash-chained audit log
(`runs/real-cycle1/events.jsonl`), and an offline replay viewer. 53 tests
pass, and it runs in a clean container with `--network none`. That run was
local, not BAND. I label it that way everywhere so nobody has to guess.

The video shows the empty room too. I'd rather submit the failure honestly
than dress it up.

## What's here

- `mandates/` — the three seat mandates. Generic on purpose; no task detail.
- `FACTORY.md` — how the seats, loop limits, and checks are supposed to work.
- `room.json` — dry-run room export (disclosed, incomplete pagination).
- `usage.json` — which harness/model the seats ran. No spend claimed.
- `factory.py`, `test_factory.py`, `examples/`, `runs/`, `replay-viewer.html`

## Run it

```bash
python3 test_factory.py
python3 factory.py run examples/demo-job.json --out /tmp/df-demo
```

MIT. No secrets in this repo.
