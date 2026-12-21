#!/usr/bin/env python3
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import factory
checks=[]
def ck(n,c): checks.append((n,bool(c)))
demo=json.loads((Path(__file__).parent/"examples/demo-job.json").read_text())
with tempfile.TemporaryDirectory() as td:
    rep=factory.run_job(demo, Path(td)/"run1")
    ck("demo-pass", rep["verdict"]=="PASS")
    ck("manifest-3-files", len(rep.get("manifest",{}))==3)
    ck("report-md", (Path(td)/"run1/REPORT.md").exists())
    ck("workspace-main", (Path(td)/"run1/workspace/main.py").exists())
bad={"name":"bad","stages":[{"name":"s","files":{"../evil.py":"x"},"checks":[["true"]]}]}
ck("planner-traversal", any("unsafe" in d for d in factory.plan(bad)[1]))
sec={"name":"sec","stages":[{"name":"s","files":{"a.txt":"sk-"+"A"*24},"checks":[["true"]]}]}
ck("planner-secret", any("secret" in d for d in factory.plan(sec)[1]))
fail={"name":"fail","stages":[{"name":"s","files":{"a.py":"x=1\n"},"checks":[["python3","-c","raise SystemExit(3)"]]}]}
with tempfile.TemporaryDirectory() as td:
    ck("builder-fail-verdict", factory.run_job(fail, Path(td)/"r")["verdict"]=="FAIL-blocked")  # D1: bounded loop verdict
ck("no-checks-defect", any("acceptance" in d for d in factory.plan({"name":"x","stages":[{"name":"s","files":{}}]})[1]))

# --- Upgrade tests 2026-12-18: replay, determinism, guards, diagnostics ---
import copy, os
def job_with(content, rel="a.txt"):
    return {"name":"t","stages":[{"name":"s","files":{rel:content},"checks":[["true"]]}]}
# secret breadth (fakes built dynamically so no literal lands in this file)
fakes = ["gh"+"p_"+"A"*24, "AK"+"IA"+"B"*16, "xox"+"b-"+"1"*12,
         "AI"+"za"+"C"*24, "ey"+"J"+"a"*12+"."+"b"*12+"."+"c"*12,
         "api_"+"key = '"+"x"*12+"'"]
for i, fake in enumerate(fakes):
    ck(f"secret-breadth-{i}", any("DF-SECRET-001" in d for d in factory.plan(job_with(fake))[1]))
ck("env-name-only-ok", factory.plan(job_with("set API_KEY in env\n"))[1] == [])
# path guards
for i, rel in enumerate(["/abs.py", "a\\b.py", "a:b.py", "./a.py", "a/../b.py", ""]):
    ck(f"path-guard-{i}", any("DF-PATH" in d for d in factory.plan(job_with("x", rel))[1]))
ck("dup-stage", any("DF-SPEC-006" in d for d in factory.plan(
    {"name":"t","stages":[{"name":"s","files":{},"checks":[["true"]]},
                          {"name":"s","files":{},"checks":[["true"]]}]})[1]))
ck("shell-string-check", any("DF-SPEC-008" in d for d in factory.plan(
    {"name":"t","stages":[{"name":"s","files":{},"checks":["python3 main.py"]}]})[1]))
# deterministic double-run: identical report bytes + replay pass/tamper
with tempfile.TemporaryDirectory() as td:
    r1 = factory.run_job(demo, Path(td)/"a"); r2 = factory.run_job(demo, Path(td)/"b")
    ck("deterministic-report", (Path(td)/"a/report.json").read_bytes()
       == (Path(td)/"b/report.json").read_bytes())
    ck("state-hash-stable", r1["state_hash"] == r2["state_hash"] and len(r1["state_hash"]) == 64)
    ck("replay-json", (Path(td)/"a/replay.json").exists())
    rep = factory.replay(Path(td)/"a/replay.json", Path(td)/"replayed")
    ck("replay-pass", rep["verdict"] == "PASS" and rep["problems"] == [])
    rec = json.loads((Path(td)/"a/replay.json").read_text())
    rec["job"]["stages"][0]["files"]["greeter.py"] = "def greet(n): return 'tampered'\n"
    (Path(td)/"tampered.json").write_text(json.dumps(rec))
    ck("replay-tamper-fails", factory.replay(Path(td)/"tampered.json", Path(td)/"t2")["verdict"] == "FAIL-replay")
    rec2 = json.loads((Path(td)/"a/replay.json").read_text()); rec2["verdict"] = "FAIL-checker"
    (Path(td)/"drift.json").write_text(json.dumps(rec2))
    ck("replay-drift-fails", factory.replay(Path(td)/"drift.json", Path(td)/"t3")["verdict"] == "FAIL-replay")
# seeded env reaches checks
seeded = {"name":"seeded","seed":42,"stages":[{"name":"s","files":{"a.txt":"x"},
  "checks":[["python3","-c","import os; assert os.environ['DF_SEED']=='42' and os.environ['PYTHONHASHSEED']=='42'"]]}]}
with tempfile.TemporaryDirectory() as td:
    ck("seeded-env", factory.run_job(seeded, Path(td)/"r")["verdict"] == "PASS")
# checker diagnostics: extra file, hash mismatch, symlink, secret in workspace
with tempfile.TemporaryDirectory() as td:
    ws = Path(td)/"ws"; ws.mkdir(); (ws/"a.txt").write_text("hello")
    man = {"a.txt": {"bytes": 5, "sha256": factory.sha(b"hello")}}
    stages = [{"name":"s","files":{"a.txt":"hello"},"checks":[["true"]]}]
    ck("checker-clean", factory.check(stages, ws, man) == [])
    (ws/"extra.txt").write_text("surprise")
    ck("checker-extra-code", any("DF-EXTRA-001" in d for d in factory.check(stages, ws, man)))
    (ws/"extra.txt").unlink(); (ws/"a.txt").write_text("changed")
    ck("checker-hash-code", any("DF-HASH-001" in d for d in factory.check(stages, ws, man)))
    (ws/"a.txt").write_text("hello"); os.symlink("/etc/hostname", ws/"link.txt")
    ck("checker-symlink-code", any("DF-SYM-002" in d for d in factory.check(stages, ws, man)))
# builder refuses to write through a pre-planted symlink
with tempfile.TemporaryDirectory() as td:
    ws = Path(td)/"ws"; ws.mkdir(); os.symlink("/tmp", ws/"sub")
    try:
        factory.build([{"name":"s","files":{"sub/evil.txt":"x"},"checks":[["true"]]}], ws)
        ck("builder-symlink-refused", False)
    except ValueError as e:
        ck("builder-symlink-refused", "DF-SYM-001" in str(e))
# structured diagnostics land in report
with tempfile.TemporaryDirectory() as td:
    rep = factory.run_job({"name":"bad","stages":[{"name":"s","files":{"../e.py":"x"},
                           "checks":[["true"]]}]}, Path(td)/"r")
    ck("diagnostics-structured", rep["diagnostics"] and
       rep["diagnostics"][0]["code"].startswith("DF-") and rep["diagnostics"][0]["hint"])
ck("missing-exe-rc127", factory.run_checks([["df-no-such-exe-xyz"]], ".")[0]["rc"] == 127)

# --- D1 bounded Checker feedback loop + D3 events.jsonl (2026-12-18) ---
# pass on 1st: attempts recorded per stage
with tempfile.TemporaryDirectory() as td:
    rep = factory.run_job(demo, Path(td)/"r")
    ck("d1-pass-first-attempts", rep["verdict"]=="PASS" and rep["attempts"]=={"module":1,"cli":1}
       and rep["blocked"] is False)
    ev = [json.loads(l) for l in (Path(td)/"r/events.jsonl").read_text().splitlines()]
    ck("d3-events-exist-ordered", [e["seq"] for e in ev]==list(range(1,len(ev)+1))
       and ev[0]["event"]=="run_started" and ev[-1]["event"]=="run_finished")
    ck("d3-event-fields", all(e["ts"].endswith("Z") and e["seat"] in ("planner","builder","checker")
       and "stage" in e and isinstance(e["pass"],int) and len(e["event_hash"])==64 for e in ev))
    ck("d3-hash-chain", all(ev[i]["prev_hash"]==ev[i-1]["event_hash"] for i in range(1,len(ev))))
    fin = ev[-1]["artifacts"]
    ck("d3-artifact-hashes-match", fin["report.json"]==factory.sha((Path(td)/"r/report.json").read_bytes())
       and fin["greeter.py"]==rep["manifest"]["greeter.py"]["sha256"])
    ck("d3-report-timeline", "## Timeline" in (Path(td)/"r/REPORT.md").read_text()
       and "checker_result" in (Path(td)/"r/REPORT.md").read_text())
    ck("d3-room-export", (Path(td)/"r/room-export.md").stat().st_size>500
       and "seat=**checker**" in (Path(td)/"r/room-export.md").read_text())
    # append-only: second run into same dir appends, never truncates
    n1 = len(ev); first_line = (Path(td)/"r/events.jsonl").read_text().splitlines()[0]
    factory.run_job(demo, Path(td)/"r")
    ev2 = [json.loads(l) for l in (Path(td)/"r/events.jsonl").read_text().splitlines()]
    ck("d3-append-only", len(ev2)==2*n1 and ev2[0]==ev[0]
       and (Path(td)/"r/events.jsonl").read_text().splitlines()[0]==first_line
       and ev2[n1]["seq"]==n1+1 and ev2[n1]["prev_hash"]==ev[-1]["event_hash"])
# fix after Builder defect: repair selected by fed defect code, PASS attempts=2
fixjob = {"name":"fix","stages":[{"name":"s","files":{"a.py":"VALUE=1\n"},
  "checks":[["python3","-c","import a; assert a.VALUE==2"]],
  "repairs":[{"when_code":"DF-BUILD-001","files":{"a.py":"VALUE=2\n"}}]}]}
with tempfile.TemporaryDirectory() as td:
    rep = factory.run_job(fixjob, Path(td)/"r")
    ev = [json.loads(l) for l in (Path(td)/"r/events.jsonl").read_text().splitlines()]
    ck("d1-fix-after-defect-pass", rep["verdict"]=="PASS" and rep["attempts"]=={"s":2})
    ck("d1-defects-fed-to-builder", any(e["event"]=="repair_applied"
       and e["detail"]["defect_codes_fed"]==["DF-BUILD-001"] and e["pass"]==2 for e in ev)
       and rep["builder_log"][1]["defects_fed"]==["DF-BUILD-001"])
# fix after Checker defect: builder check leaves an unmanifested file,
# Checker files DF-EXTRA-001, repair removes it + declares the fix marker
chkjob = {"name":"chkfix","stages":[{"name":"s","files":{"gen.py":
  "import pathlib\nif not pathlib.Path('fixed.txt').exists():\n    pathlib.Path('extra.txt').write_text('x')\n"},
  "checks":[["python3","gen.py"]],
  "repairs":[{"when_code":"DF-EXTRA-001","files":{"fixed.txt":"done\n"},"remove":["extra.txt"]}]}]}
with tempfile.TemporaryDirectory() as td:
    rep = factory.run_job(chkjob, Path(td)/"r")
    ev = [json.loads(l) for l in (Path(td)/"r/events.jsonl").read_text().splitlines()]
    ck("d1-checker-defect-fix-pass", rep["verdict"]=="PASS" and rep["attempts"]=={"s":2})
    ck("d1-checker-defect-fed", any(e["event"]=="defect_feedback" and e["seat"]=="checker"
       and e["detail"]["defects"][0]["code"]=="DF-EXTRA-001" for e in ev))
# BLOCKED after exactly 3 failed passes, structured defects, no 4th attempt
with tempfile.TemporaryDirectory() as td:
    rep = factory.run_job(fail, Path(td)/"r")
    ev = [json.loads(l) for l in (Path(td)/"r/events.jsonl").read_text().splitlines()]
    ck("d1-blocked-after-3", rep["verdict"]=="FAIL-blocked" and rep["blocked"] is True
       and rep["attempts"]=={"s":3})
    ck("d1-no-fourth-attempt", max(e["pass"] for e in ev)==3
       and len([e for e in ev if e["event"]=="builder_result"])==3
       and len(rep["builder_log"])==3)
    ck("d1-blocked-structured-defects", rep["defects"] and rep["defects"][0]["code"]=="DF-BUILD-001"
       and rep["defects"][0]["stage"]=="s" and rep["defects"][0]["hint"]
       and json.loads((Path(td)/"r/defects.json").read_text())==rep["defects"]
       and any(e["event"]=="blocked_escalation" and e["detail"]["status"]=="BLOCKED" for e in ev))
# planner rejects secret in a repair file (fix channel cannot smuggle secrets)
ck("d1-repair-secret-planner", any("DF-SECRET-001" in d for d in factory.plan(
    {"name":"t","stages":[{"name":"s","files":{},"checks":[["true"]],
     "repairs":[{"files":{"a.txt":"sk-"+"A"*24}}]}]})[1]))
for n,ok in checks: print(("PASS " if ok else "FAIL ")+n)
badn=[n for n,ok in checks if not ok]
print(f"RESULT {len(checks)-len(badn)} passed, {len(badn)} failed")
sys.exit(1 if badn else 0)
