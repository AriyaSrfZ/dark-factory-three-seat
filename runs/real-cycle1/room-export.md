# Room export — logstats-cli

Generated from `events.jsonl` (append-only audit trail of this local run). Seat-attributed transcript; not a recording.

Verdict: **PASS**  Run id: `7bb7387c77bc`  Seed: `2075605116`  State hash: `b25816e1902f430b30d59974fc405e18129aafe68f96d11576c6c5ac33eaa50f`
Attempts per stage: `{"aggregation": 2, "cli": 1, "core-parser": 1}`
Events in trail: 15

## Summary

| Seq | Seat | Stage | Pass | Event | Result |
|---:|---|---|---:|---|---|
| 1 | planner | - | 0 | `run_started` | ok |
| 2 | planner | - | 0 | `planner_pass` | ok |
| 3 | builder | core-parser | 1 | `builder_result` | ok |
| 4 | checker | core-parser | 1 | `checker_result` | ok |
| 5 | checker | core-parser | 1 | `stage_passed` | ok |
| 6 | builder | aggregation | 1 | `builder_result` | FAIL DF-BUILD-001 |
| 7 | builder | aggregation | 1 | `defect_feedback` | FAIL DF-BUILD-001 |
| 8 | builder | aggregation | 2 | `repair_applied` | ok |
| 9 | builder | aggregation | 2 | `builder_result` | ok |
| 10 | checker | aggregation | 2 | `checker_result` | ok |
| 11 | checker | aggregation | 2 | `stage_passed` | ok |
| 12 | builder | cli | 1 | `builder_result` | ok |
| 13 | checker | cli | 1 | `checker_result` | ok |
| 14 | checker | cli | 1 | `stage_passed` | ok |
| 15 | planner | - | 0 | `run_finished` | PASS |

## Transcript

Full detail per event is collapsed; expand only what you audit.

- `2026-12-18T08:38:38.986692Z` seq=1 seat=**planner** stage=- pass=0 event=`run_started` hash=`5bfe9d3fbf52` artifacts=1

  <details><summary>detail</summary>

  ```json
{
  "job": "logstats-cli",
  "seed": 2075605116,
  "stages": [
    "core-parser",
    "aggregation",
    "cli"
  ]
}
  ```

  </details>

- `2026-12-18T08:38:38.987291Z` seq=2 seat=**planner** stage=- pass=0 event=`planner_pass` hash=`866a4e289e5c` artifacts=0

  <details><summary>detail</summary>

  ```json
{
  "stages": [
    "core-parser",
    "aggregation",
    "cli"
  ]
}
  ```

  </details>

- `2026-12-18T08:38:39.573806Z` seq=3 seat=**builder** stage=core-parser pass=1 event=`builder_result` hash=`3bba196e3ecc` artifacts=3

  <details><summary>detail</summary>

  ```json
{
  "checks": [
    {
      "argv": [
        "python3",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests"
      ],
      "rc": 0
    },
    {
      "argv": [
        "python3",
        "-c",
        "from logstats import parse_line; r=parse_line('2026-12-18T08:00:01Z INFO api ok ms=5'); assert r.ms==5 and r.service=='api'"
      ],
      "rc": 0
    }
  ],
  "defect_codes": [],
  "ok": true
}
  ```

  </details>

- `2026-12-18T08:38:40.112519Z` seq=4 seat=**checker** stage=core-parser pass=1 event=`checker_result` hash=`b649f9e06be6` artifacts=3

  <details><summary>detail</summary>

  ```json
{
  "defect_codes": [],
  "ok": true
}
  ```

  </details>

- `2026-12-18T08:38:40.113667Z` seq=5 seat=**checker** stage=core-parser pass=1 event=`stage_passed` hash=`7f3113fac170` artifacts=3

  <details><summary>detail</summary>

  ```json
{
  "attempts": 1
}
  ```

  </details>

- `2026-12-18T08:38:40.704306Z` seq=6 seat=**builder** stage=aggregation pass=1 event=`builder_result` hash=`b1923b04b41d` artifacts=5

  <details><summary>detail</summary>

  ```json
{
  "checks": [
    {
      "argv": [
        "python3",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests"
      ],
      "rc": 1
    },
    {
      "argv": [
        "python3",
        "-c",
        "from logstats.aggregate import summarize; assert summarize([])['total']==0"
      ],
      "rc": 0
    }
  ],
  "defect_codes": [
    "DF-BUILD-001"
  ],
  "ok": false
}
  ```

  </details>

- `2026-12-18T08:38:40.704757Z` seq=7 seat=**builder** stage=aggregation pass=1 event=`defect_feedback` hash=`8f1db4b1b307` artifacts=5

  <details><summary>detail</summary>

  ```json
{
  "defects": [
    {
      "code": "DF-BUILD-001",
      "hint": "fix the stage so its own acceptance checks pass, then re-run",
      "message": "builder check failed at stage aggregation: ['python3', '-m', 'unittest', 'discover', '-s', 'tests'] rc=1 stderr_tail='test_summary\\n    self.assertEqual(s[\"error_rate\"], 0.25)\\nAssertionError: 0.5 != 0.25\\n\\n----------------------------------------------------------------------\\nRan 5 tests in 0.002s\\n\\nFAILED (failures=1)\\n'",
      "severity": "blocker",
      "stage": "aggregation"
    }
  ],
  "next_pass": 2
}
  ```

  </details>

- `2026-12-18T08:38:40.704938Z` seq=8 seat=**builder** stage=aggregation pass=2 event=`repair_applied` hash=`7727f58f7e78` artifacts=5

  <details><summary>detail</summary>

  ```json
{
  "defect_codes_fed": [
    "DF-BUILD-001"
  ],
  "files": [
    "logstats/aggregate.py"
  ],
  "remove": [],
  "repair_index": 0
}
  ```

  </details>

- `2026-12-18T08:38:41.331616Z` seq=9 seat=**builder** stage=aggregation pass=2 event=`builder_result` hash=`c853e15c2bdc` artifacts=5

  <details><summary>detail</summary>

  ```json
{
  "checks": [
    {
      "argv": [
        "python3",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests"
      ],
      "rc": 0
    },
    {
      "argv": [
        "python3",
        "-c",
        "from logstats.aggregate import summarize; assert summarize([])['total']==0"
      ],
      "rc": 0
    }
  ],
  "defect_codes": [],
  "ok": true
}
  ```

  </details>

- `2026-12-18T08:38:42.561409Z` seq=10 seat=**checker** stage=aggregation pass=2 event=`checker_result` hash=`bbb5b04534c5` artifacts=5

  <details><summary>detail</summary>

  ```json
{
  "defect_codes": [],
  "ok": true
}
  ```

  </details>

- `2026-12-18T08:38:42.562617Z` seq=11 seat=**checker** stage=aggregation pass=2 event=`stage_passed` hash=`81891d531df0` artifacts=5

  <details><summary>detail</summary>

  ```json
{
  "attempts": 2
}
  ```

  </details>

- `2026-12-18T08:38:43.413253Z` seq=12 seat=**builder** stage=cli pass=1 event=`builder_result` hash=`ba0a1a5dbe48` artifacts=9

  <details><summary>detail</summary>

  ```json
{
  "checks": [
    {
      "argv": [
        "python3",
        "-m",
        "logstats",
        "data/sample.log"
      ],
      "rc": 0
    },
    {
      "argv": [
        "python3",
        "-c",
        "import json,subprocess,sys; o=subprocess.check_output([sys.executable,'-m','logstats','--format','json','data/sample.log']); s=json.loads(o); assert s['total']==7 and s['skipped']==1 and s['by_level']['ERROR']==2, s"
      ],
      "rc": 0
    },
    {
      "argv": [
        "python3",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests"
      ],
      "rc": 0
    }
  ],
  "defect_codes": [],
  "ok": true
}
  ```

  </details>

- `2026-12-18T08:38:45.174843Z` seq=13 seat=**checker** stage=cli pass=1 event=`checker_result` hash=`8fd3adbf363c` artifacts=9

  <details><summary>detail</summary>

  ```json
{
  "defect_codes": [],
  "ok": true
}
  ```

  </details>

- `2026-12-18T08:38:45.175411Z` seq=14 seat=**checker** stage=cli pass=1 event=`stage_passed` hash=`a50859366300` artifacts=9

  <details><summary>detail</summary>

  ```json
{
  "attempts": 1
}
  ```

  </details>

- `2026-12-18T08:38:45.176958Z` seq=15 seat=**planner** stage=- pass=0 event=`run_finished` hash=`72b40af53ad7` artifacts=12

  <details><summary>detail</summary>

  ```json
{
  "attempts": {
    "aggregation": 2,
    "cli": 1,
    "core-parser": 1
  },
  "blocked": false,
  "state_hash": "b25816e1902f430b30d59974fc405e18129aafe68f96d11576c6c5ac33eaa50f",
  "verdict": "PASS"
}
  ```

  </details>


## Artifacts

| File | Bytes | sha256 |
|---|---:|---|
| `README.md` | 599 | `6d58ecf2a7fb9a4c8bcffdf2e064bba676f87766563cc01f07b0dd5794c7fd15` |
| `data/sample.log` | 393 | `8619ac21430ffec557a5942069511355ac1ab31aeee87bbff96a2462f9864528` |
| `logstats/__init__.py` | 192 | `1300a93731ad1512f332c165f01d57dd834405fcceee689db0ac978c0ed2ea98` |
| `logstats/__main__.py` | 79 | `307299fda7b77d22c64cb51430ec75e5f59d78e9c948786afb3b2544fe45e4b7` |
| `logstats/aggregate.py` | 674 | `5c8acf0ae7464904b7108a5e5b332c08583b612f0fcf69c600ee518803d4aad5` |
| `logstats/cli.py` | 1076 | `a2bf42d8de3438c6073197ec414b288bf089fd23d21088f8efb6ee006d94c6b3` |
| `logstats/parser.py` | 983 | `0d0a91fc5694c9308c6bbe8e48f8addd63369129a01485ceaa9a904dba9306e1` |
| `tests/test_aggregate.py` | 902 | `4a921d58af98784859e9a1af558b14c91680bbaeffff6815ee5e582182cb07af` |
| `tests/test_parser.py` | 789 | `96e15bba379982c3297a8bbcc49546efd137751958bc7b3142d918c667238639` |
