#!/usr/bin/env python3
"""Dark Factory core: planner -> builder -> checker, local, no network.

A job is JSON: {"name": str, "seed": int (optional),
  "stages": [{"name": str, "files": {"rel/path": "content"},
              "checks": [["python3","-c","..."]]}]}
Planner validates the spec and the generic mandates. Builder writes one
stage at a time into the run workspace (path-traversal + symlink guarded)
and runs its checks in a deterministic environment. Checker copies the
workspace to a clean temp dir, re-runs every check there, audits hashes,
extra files, symlinks and secrets, and signs off or fails with structured
defects. The Checker/Builder defect loop is bounded: per stage, structured
defects feed the next Builder pass (applying a matching declared repair),
max 3 passes, then BLOCKED escalation (verdict FAIL-blocked). Evidence:
report.json + REPORT.md + replay.json + append-only events.jsonl audit
trail (hash-chained, seat/stage/pass attributed) + room-export.md
transcript generated from that trail in the run dir.
`factory.py replay replay.json --out DIR` re-runs the recorded job and
verifies manifest, verdict and state hash match the recording exactly.
No secrets: spec files, mandates and the built workspace are scanned.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Named secret patterns: (kind, regex). Patterns are written so their own
# source text never matches itself (character classes break the literal).
SECRET_PATTERNS = [
    ("openai-style key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("github token", re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("aws access key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")),
    ("slack token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("google api key", re.compile(r"AIza[0-9A-Za-z_-]{20,}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("bearer token", re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{20,}")),
    ("credential assignment",
     re.compile(r"(?i)(?:api[_-]?key|secret|password|passwd|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]")),
]
TASK_WORDS = ["dark factory", "starfield", "burn the chat", "lumiere", "hackathon submission"]
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 200
MAX_PASSES = 3  # bounded Checker feedback loop: passes per stage

def sha(b): return hashlib.sha256(b).hexdigest()
def canonical(obj): return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
def secret_hits(text):
    return [kind for kind, pat in SECRET_PATTERNS if pat.search(text)]

def defect(code, message, hint, stage=None, severity="blocker"):
    return {"code": code, "severity": severity, "stage": stage,
            "message": message, "hint": hint}
def defect_str(d):
    where = f" stage={d['stage']}" if d.get("stage") else ""
    return f"[{d['code']}]{where} {d['message']} (hint: {d['hint']})"

def path_defect(rel):
    """Return a defect dict if rel is not a safe relative workspace path."""
    if not isinstance(rel, str) or not rel or rel.strip() != rel:
        return defect("DF-PATH-001", f"unsafe path {rel!r}", "use a non-empty relative path")
    if "\x00" in rel or "\\" in rel or ":" in rel:
        return defect("DF-PATH-002", f"unsafe path {rel}: backslash/colon/NUL not allowed",
                      "use forward-slash relative paths only")
    p = Path(rel)
    segments = rel.split("/")
    if (p.is_absolute() or ".." in segments or "." in segments
            or "" in segments or rel.endswith("/")):
        return defect("DF-PATH-003", f"unsafe path {rel}",
                      "paths must stay inside the workspace, no '..' or '.' segments")
    return None

def plan_detailed(job, mandates_dir=HERE / "mandates"):
    """Planner seat: validate spec + mandates. Returns (stages, [defect])."""
    defects = []
    if not isinstance(job, dict):
        return [], [defect("DF-SPEC-001", "job is not a JSON object", "pass a job object")]
    if not job.get("name"):
        defects.append(defect("DF-SPEC-002", "job.name missing", "name the job"))
    if "seed" in job and not isinstance(job["seed"], int):
        defects.append(defect("DF-SPEC-003", "job.seed must be an integer",
                              "use an int seed or omit it (derived from job hash)"))
    stages = job.get("stages") or []
    if not stages:
        defects.append(defect("DF-SPEC-004", "job.stages empty", "add at least one stage"))
    seen_names, total_files = set(), 0
    for i, st in enumerate(stages):
        name = st.get("name") if isinstance(st, dict) else None
        if not name:
            defects.append(defect("DF-SPEC-005", f"stage[{i}].name missing", "name every stage"))
            name = f"stage[{i}]"
        elif name in seen_names:
            defects.append(defect("DF-SPEC-006", f"duplicate stage name {name}",
                                  "stage names must be unique for diagnostics", stage=name))
        seen_names.add(name)
        checks = st.get("checks") if isinstance(st, dict) else None
        if not checks:
            defects.append(defect("DF-SPEC-007", f"stage[{i}] has no acceptance checks",
                                  "every stage needs >=1 argv check", stage=name))
        else:
            for argv in checks:
                if (not isinstance(argv, list) or not argv
                        or not all(isinstance(a, str) and a for a in argv)):
                    defects.append(defect(
                        "DF-SPEC-008", f"malformed check {argv!r}: checks are argv lists, never shell strings",
                        'use e.g. ["python3", "-c", "..."]', stage=name))
        files = (st.get("files") or {}) if isinstance(st, dict) else {}
        total_files += len(files)
        for rel, content in sorted(files.items()):
            pd = path_defect(rel)
            if pd:
                pd["stage"] = name; defects.append(pd)
            if not isinstance(content, str):
                defects.append(defect("DF-SPEC-009", f"file {rel} content is not text",
                                      "file contents must be strings", stage=name)); continue
            if len(content.encode()) > MAX_FILE_BYTES:
                defects.append(defect("DF-SPEC-010", f"file {rel} exceeds {MAX_FILE_BYTES} bytes",
                                      "split or shrink the file", stage=name))
            for kind in secret_hits(content):
                defects.append(defect("DF-SECRET-001", f"secret-like content in {rel} ({kind})",
                                      "reference config by env-var name only, never a value",
                                      stage=name))
            for kind in secret_hits(rel):
                defects.append(defect("DF-SECRET-002", f"secret-like file name {rel} ({kind})",
                                      "rename the file; never embed a credential in a path",
                                      stage=name))
    for st in stages:
        if not isinstance(st, dict):
            continue
        name = st.get("name") or "stage"
        repairs = st.get("repairs") or []
        if not isinstance(repairs, list):
            defects.append(defect("DF-SPEC-012", f"stage {name} repairs is not a list",
                                  "repairs: [{when_code, files, remove}]", stage=name))
            continue
        for ri, repair in enumerate(repairs):
            if not isinstance(repair, dict):
                defects.append(defect("DF-SPEC-012", f"stage {name} repair[{ri}] is not an object",
                                      "repairs: [{when_code, files, remove}]", stage=name))
                continue
            wc = repair.get("when_code")
            if wc is not None and not (isinstance(wc, str) or
                                       (isinstance(wc, list) and all(isinstance(c, str) for c in wc))):
                defects.append(defect("DF-SPEC-012", f"stage {name} repair[{ri}].when_code malformed",
                                      "when_code is a defect code or list of codes", stage=name))
            for rel, content in sorted((repair.get("files") or {}).items()):
                pd = path_defect(rel)
                if pd:
                    pd["stage"] = name; defects.append(pd)
                if not isinstance(content, str):
                    defects.append(defect("DF-SPEC-009", f"repair file {rel} content is not text",
                                          "file contents must be strings", stage=name)); continue
                for kind in secret_hits(content):
                    defects.append(defect("DF-SECRET-001", f"secret-like content in repair {rel} ({kind})",
                                          "reference config by env-var name only, never a value",
                                          stage=name))
            for rel in repair.get("remove") or []:
                pd = path_defect(rel)
                if pd:
                    pd["stage"] = name; defects.append(pd)
    if total_files > MAX_FILES:
        defects.append(defect("DF-SPEC-011", f"job writes {total_files} files > {MAX_FILES}",
                              "split the job into smaller stages/jobs"))
    mandates = sorted(Path(mandates_dir).glob("*.md"))
    if len(mandates) != 3:
        defects.append(defect("DF-MANDATE-001", f"expected 3 mandates, found {len(mandates)}",
                              "planner/builder/checker mandates must all be present"))
    for m in mandates:
        t = m.read_text(errors="replace")
        if len(t.encode()) <= 500:
            defects.append(defect("DF-MANDATE-002", f"mandate {m.name} is trivial (<=500B)",
                                  "mandates must carry the full seat contract"))
        hits = [w for w in TASK_WORDS if w in t.lower()]
        if hits:
            defects.append(defect("DF-MANDATE-003", f"mandate {m.name} not generic: {hits}",
                                  "remove all task-specific detail from mandates"))
        for kind in secret_hits(t):
            defects.append(defect("DF-MANDATE-004", f"secret-like content in mandate {m.name} ({kind})",
                                  "mandates reference config by env-var name only"))
    return stages, defects

def plan(job, mandates_dir=HERE / "mandates"):
    """Backward-compatible wrapper: defects as '[CODE] message (hint: ...)'."""
    stages, defects = plan_detailed(job, mandates_dir)
    return stages, [defect_str(d) for d in defects]

def deterministic_env(seed):
    env = dict(os.environ)
    env.update({"PYTHONHASHSEED": str(seed), "TZ": "UTC", "LC_ALL": "C",
                "PYTHONDONTWRITEBYTECODE": "1",
                "SOURCE_DATE_EPOCH": "0", "DF_SEED": str(seed)})
    return env

def run_checks(checks, cwd, timeout=60, seed=0):
    results = []
    for argv in checks:
        try:
            p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                               timeout=timeout, env=deterministic_env(seed))
            results.append({"argv": argv, "rc": p.returncode,
                            "stdout_tail": p.stdout[-500:], "stderr_tail": p.stderr[-500:]})
        except subprocess.TimeoutExpired:
            results.append({"argv": argv, "rc": -1, "stdout_tail": "",
                            "stderr_tail": f"timeout after {timeout}s"})
        except (FileNotFoundError, PermissionError) as e:
            results.append({"argv": argv, "rc": 127, "stdout_tail": "",
                            "stderr_tail": f"cannot execute {argv[0]}: {e.strerror or e}"})
    return results

def _write_files(files, workspace, manifest, stage_name):
    """Write declared files into the workspace (traversal+symlink guarded)."""
    ws = Path(workspace).resolve()
    Path(workspace).mkdir(parents=True, exist_ok=True)
    for rel, content in sorted((files or {}).items()):
        pd = path_defect(rel)
        if pd:
            raise ValueError(defect_str(pd))
        cur = ws
        for part in Path(rel).parts:
            cur = cur / part
            if cur.is_symlink():
                raise ValueError(defect_str(defect(
                    "DF-SYM-001", f"refusing to write through symlink {rel}",
                    "remove the symlink; the workspace must contain real files only",
                    stage=stage_name)))
        dest = (ws / rel).resolve()
        if ws not in dest.parents and dest != ws:
            raise ValueError(defect_str(defect(
                "DF-PATH-004", f"path escapes workspace: {rel}",
                "paths must stay inside the workspace", stage=stage_name)))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content)
        manifest[rel] = {"bytes": len(content.encode()), "sha256": sha(content.encode())}

def _remove_files(remove, workspace, manifest, stage_name):
    """Builder cleanup declared by a repair: unlink regular files only,
    inside the workspace, never through a symlink, never a directory."""
    ws = Path(workspace).resolve()
    removed = []
    for rel in remove or []:
        pd = path_defect(rel)
        if pd:
            raise ValueError(defect_str(pd))
        dest = ws / rel
        if dest.is_symlink() or not dest.is_file():
            continue
        if ws not in dest.resolve().parents:
            raise ValueError(defect_str(defect(
                "DF-PATH-004", f"path escapes workspace: {rel}",
                "paths must stay inside the workspace", stage=stage_name)))
        dest.unlink()
        manifest.pop(rel, None)
        removed.append(rel)
    return removed

def build_stage_attempt(stage, workspace, manifest, seed=0, repair=None):
    """One Builder pass for one stage. Pass 1 writes the stage files; a
    repair pass writes only the repair files (and declared removals) so a
    fix is never overwritten by the original content. Returns
    (check_results, [structured defect]) — defects feed the next pass."""
    if repair is None:
        _write_files(stage.get("files") or {}, workspace, manifest, stage["name"])
    else:
        _remove_files(repair.get("remove") or [], workspace, manifest, stage["name"])
        _write_files(repair.get("files") or {}, workspace, manifest, stage["name"])
    results = run_checks(stage["checks"], workspace, seed=seed)
    defects = [defect(
        "DF-BUILD-001",
        f"builder check failed at stage {stage['name']}: {r['argv']} rc={r['rc']} "
        f"stderr_tail={r['stderr_tail'][-200:]!r}",
        "fix the stage so its own acceptance checks pass, then re-run",
        stage=stage["name"]) for r in results if r["rc"] != 0]
    return results, defects

def select_repair(stage, defects, used):
    """Pick the first unused declared repair whose when_code matches a fed
    defect code; fall back to the first unused unconditional repair.
    Returns (index, repair) or (None, None). This is the mechanical
    defect -> Builder feedback channel of the bounded loop."""
    codes = {d["code"] for d in defects}
    fallback = (None, None)
    for i, repair in enumerate(stage.get("repairs") or []):
        if i in used or not isinstance(repair, dict):
            continue
        wc = repair.get("when_code")
        if wc is None:
            if fallback[0] is None:
                fallback = (i, repair)
        elif codes & ({wc} if isinstance(wc, str) else set(wc)):
            return i, repair
    return fallback

def build(stages, workspace, seed=0):
    """Builder seat (single pass, backward compatible): write files stage
    by stage, run stage checks, stop at the first failing stage."""
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    manifest, log = {}, []
    for st in stages:
        results, defects = build_stage_attempt(st, workspace, manifest, seed=seed)
        ok = not defects
        log.append({"stage": st["name"], "builder_checks_ok": ok, "results": results})
        if not ok:
            return manifest, log, defect_str(defects[0])
    return manifest, log, None

def check_detailed(stages, workspace, manifest, seed=0, known_files=None):
    """Checker seat: clean-copy re-verification + audits. No fixes."""
    defects = []
    workspace = Path(workspace)
    # Audit the real workspace first: symlinks, extras, secrets.
    on_disk = set()
    for p in sorted(workspace.rglob("*")):
        rel = str(p.relative_to(workspace))
        if p.is_symlink():
            defects.append(defect("DF-SYM-002", f"symlink in workspace: {rel}",
                                  "replace symlinks with real files before sign-off"))
        elif p.is_file():
            on_disk.add(rel)
            for kind in secret_hits(p.read_text(errors="replace")):
                defects.append(defect("DF-SECRET-003",
                                      f"secret-like content in workspace file {rel} ({kind})",
                                      "remove the credential; reference env-var names only"))
    for rel in sorted(on_disk - set(manifest) - set(known_files or ())):
        if "__pycache__" in Path(rel).parts or rel.endswith(".pyc"):
            continue
        defects.append(defect("DF-EXTRA-001", f"file not in builder manifest: {rel}",
                              "every workspace file must be declared in a stage",
                              severity="major"))
    with tempfile.TemporaryDirectory(prefix="df-check-") as td:
        clean = Path(td) / "clean"
        shutil.copytree(workspace, clean, symlinks=True)
        for rel, meta in sorted(manifest.items()):
            f = clean / rel
            if not f.exists() or f.is_symlink():
                defects.append(defect("DF-MISS-001", f"missing in clean copy: {rel}",
                                      "builder must produce every manifest file"))
                continue
            if sha(f.read_bytes()) != meta["sha256"]:
                defects.append(defect("DF-HASH-001", f"hash mismatch: {rel}",
                                      "file changed after build; rebuild from the job spec"))
        for st in stages:
            for r in run_checks(st["checks"], clean, seed=seed):
                if r["rc"] != 0:
                    code = "DF-TIMEOUT-001" if r["rc"] == -1 else "DF-CHK-001"
                    defects.append(defect(
                        code,
                        f"checker: stage {st['name']} check {r['argv']} rc={r['rc']} "
                        f"stderr_tail={r['stderr_tail'][-200:]!r}",
                        "reproduce from a clean copy with only the documented setup",
                        stage=st["name"]))
    return defects

def check(stages, workspace, manifest, seed=0):
    return [defect_str(d) for d in check_detailed(stages, workspace, manifest, seed=seed)]

def job_identity(job):
    job_hash = sha(canonical(job))
    seed = job["seed"] if isinstance(job.get("seed"), int) else int(job_hash[:8], 16)
    return job_hash, seed

class EventLog:
    """Append-only events.jsonl audit trail. Never truncates: seq and the
    hash chain continue from any existing file, so a second run into the
    same out dir appends. Fields are fixed-order via sort_keys; every
    event carries timestamp, seat, stage, pass and artifact sha256s."""
    def __init__(self, path, run_id):
        self.path = Path(path); self.run_id = run_id
        self.events = []; self.seq = 0; self.prev_hash = "0" * 64
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if not line.strip():
                    continue
                self.seq += 1
                try:
                    self.prev_hash = json.loads(line).get("event_hash", self.prev_hash)
                except json.JSONDecodeError:
                    pass
    def emit(self, seat, stage, pass_no, event, artifacts=None, detail=None):
        base = {"seq": self.seq + 1, "run_id": self.run_id,
                "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "seat": seat, "stage": stage, "pass": pass_no, "event": event,
                "artifacts": dict(sorted((artifacts or {}).items())),
                "detail": detail or {}, "prev_hash": self.prev_hash}
        base["event_hash"] = sha(canonical(base))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as fh:  # append-only, never "w"
            fh.write(json.dumps(base, sort_keys=True) + "\n")
        self.seq += 1; self.prev_hash = base["event_hash"]
        self.events.append(base)
        return base

def manifest_hashes(manifest):
    return {rel: m["sha256"] for rel, m in sorted((manifest or {}).items())}

def export_room(out_dir, report):
    """Room transcript generated FROM events.jsonl: every event,
    seat-attributed, plus manifest and defects. This is the local run
    trace; it does not claim any external recording session."""
    out = Path(out_dir)
    events = []
    ep = out / "events.jsonl"
    if ep.exists():
        events = [json.loads(l) for l in ep.read_text().splitlines() if l.strip()]
    lines = [f"# Room export — {report.get('job')}", "",
             "Generated from `events.jsonl` (append-only audit trail of this "
             "local run). Seat-attributed transcript; not a recording.", "",
             f"Verdict: **{report.get('verdict')}**  Run id: `{report.get('run_id')}`  "
             f"Seed: `{report.get('seed')}`  State hash: `{report.get('state_hash')}`",
             f"Attempts per stage: `{json.dumps(report.get('attempts', {}), sort_keys=True)}`",
             f"Events in trail: {len(events)}", "", "## Summary", "",
             "| Seq | Seat | Stage | Pass | Event | Result |",
             "|---:|---|---|---:|---|---|"]
    for e in events:
        d = e.get("detail", {}) or {}
        codes = d.get("defect_codes") or [x.get("code") for x in d.get("defects", [])]
        result = ("FAIL " + ",".join(c for c in codes if c)) if codes else (
            "ok" if d.get("ok", True) else "not ok")
        if e["event"] == "run_finished":
            result = str(d.get("verdict", result))
        lines.append(f"| {e['seq']} | {e['seat']} | {e.get('stage') or '-'} "
                     f"| {e['pass']} | `{e['event']}` | {result} |")
    lines += ["", "## Transcript", "",
              "Full detail per event is collapsed; expand only what you audit.", ""]
    for e in events:
        detail = json.dumps(e.get("detail", {}), sort_keys=True, indent=2)
        lines.append(f"- `{e['ts']}` seq={e['seq']} seat=**{e['seat']}** "
                     f"stage={e.get('stage') or '-'} pass={e['pass']} "
                     f"event=`{e['event']}` hash=`{e['event_hash'][:12]}` "
                     f"artifacts={len(e.get('artifacts', {}))}")
        lines += ["", "  <details><summary>detail</summary>", "",
                  "  ```json", detail, "  ```", "", "  </details>", ""]
    if report.get("manifest"):
        lines += ["", "## Artifacts", "", "| File | Bytes | sha256 |", "|---|---:|---|"]
        for rel, m in sorted(report["manifest"].items()):
            lines.append(f"| `{rel}` | {m['bytes']} | `{m['sha256']}` |")
    if report.get("defects"):
        lines += ["", "## Structured defects", ""]
        for d in report["defects"]:
            lines.append(f"- `{d['code']}` stage={d.get('stage') or '-'} "
                         f"severity={d['severity']}: {d['message']} (hint: {d['hint']})")
    lines.append("")
    path = out / "room-export.md"
    path.write_text("\n".join(lines))
    return path

def run_job(job, out_dir):
    """Planner -> per-stage bounded Builder/Checker loop (max MAX_PASSES
    passes per stage, structured defects feed the next Builder pass,
    then BLOCKED escalation) -> evidence files + events.jsonl trail."""
    out = Path(out_dir); workspace = out / "workspace"
    out.mkdir(parents=True, exist_ok=True)
    job_hash, seed = job_identity(job)
    log = EventLog(out / "events.jsonl", job_hash[:12])
    stages, pdef = plan_detailed(job)
    report = {"job": job.get("name"), "job_sha256": job_hash, "seed": seed,
              "run_id": job_hash[:12], "max_passes": MAX_PASSES,
              "attempts": {}, "blocked": False,
              "planner_defects": [defect_str(d) for d in pdef],
              "diagnostics": list(pdef), "defects": list(pdef),
              "events_file": "events.jsonl", "room_export_file": "room-export.md"}
    log.emit("planner", None, 0, "run_started",
             artifacts={"job": job_hash},
             detail={"job": job.get("name"), "stages": [st.get("name") for st in stages],
                     "seed": seed})
    manifest, builder_log, checker_log = {}, [], []
    if pdef:
        report["verdict"] = "FAIL-planner"
        log.emit("planner", None, 0, "planner_defects",
                 detail={"defects": pdef})
    else:
        log.emit("planner", None, 0, "planner_pass",
                 detail={"stages": [st["name"] for st in stages]})
        final_defects, last_checker = [], []
        stages_so_far = []
        for st in stages:
            stages_so_far.append(st)
            used, fed = set(), []
            passed = False
            for pass_no in range(1, MAX_PASSES + 1):
                repair, repair_idx = None, None
                if pass_no > 1:
                    repair_idx, repair = select_repair(st, fed, used)
                    if repair is not None:
                        used.add(repair_idx)
                        log.emit("builder", st["name"], pass_no, "repair_applied",
                                 artifacts=manifest_hashes(manifest),
                                 detail={"repair_index": repair_idx,
                                         "defect_codes_fed": [d["code"] for d in fed],
                                         "files": sorted((repair.get("files") or {}).keys()),
                                         "remove": list(repair.get("remove") or [])})
                    else:
                        log.emit("builder", st["name"], pass_no, "retry_without_repair",
                                 artifacts=manifest_hashes(manifest),
                                 detail={"defect_codes_fed": [d["code"] for d in fed]})
                results, bdef = build_stage_attempt(st, workspace, manifest,
                                                    seed=seed, repair=repair)
                builder_log.append({"stage": st["name"], "pass": pass_no,
                                    "builder_checks_ok": not bdef, "results": results,
                                    "defects_fed": [d["code"] for d in fed],
                                    "repair_index": repair_idx})
                log.emit("builder", st["name"], pass_no, "builder_result",
                         artifacts=manifest_hashes(manifest),
                         detail={"ok": not bdef,
                                 "checks": [{"argv": r["argv"], "rc": r["rc"]} for r in results],
                                 "defect_codes": [d["code"] for d in bdef]})
                if bdef:
                    fed, final_defects = bdef, bdef
                    log.emit("builder", st["name"], pass_no, "defect_feedback",
                             artifacts=manifest_hashes(manifest),
                             detail={"defects": bdef, "next_pass": pass_no + 1
                                     if pass_no < MAX_PASSES else None})
                    continue
                known = {rel for st2 in stages for rel in (st2.get("files") or {})}
                known |= {rel for st2 in stages for rp in (st2.get("repairs") or [])
                          for rel in (rp.get("files") or {})}
                cdef = check_detailed(stages_so_far, workspace, manifest, seed=seed,
                                      known_files=known)
                last_checker = cdef
                checker_log.append({"stage": st["name"], "pass": pass_no,
                                    "defects": [defect_str(d) for d in cdef],
                                    "diagnostics": cdef})
                log.emit("checker", st["name"], pass_no, "checker_result",
                         artifacts=manifest_hashes(manifest),
                         detail={"ok": not cdef,
                                 "defect_codes": [d["code"] for d in cdef]})
                if not cdef:
                    report["attempts"][st["name"]] = pass_no
                    final_defects = []
                    passed = True
                    log.emit("checker", st["name"], pass_no, "stage_passed",
                             artifacts=manifest_hashes(manifest),
                             detail={"attempts": pass_no})
                    break
                fed, final_defects = cdef, cdef
                log.emit("checker", st["name"], pass_no, "defect_feedback",
                         artifacts=manifest_hashes(manifest),
                         detail={"defects": cdef, "next_pass": pass_no + 1
                                 if pass_no < MAX_PASSES else None})
            if not passed:
                report["attempts"][st["name"]] = MAX_PASSES
                report["blocked"] = True
                log.emit("planner", st["name"], MAX_PASSES, "blocked_escalation",
                         artifacts=manifest_hashes(manifest),
                         detail={"status": "BLOCKED", "attempts": MAX_PASSES,
                                 "defects": final_defects})
                break
        report["manifest"] = dict(sorted(manifest.items()))
        report["builder_log"] = builder_log
        report["checker_log"] = checker_log
        report["checker_defects"] = [defect_str(d) for d in last_checker]
        report["defects"] = final_defects
        report["diagnostics"] += final_defects
        report["verdict"] = "FAIL-blocked" if report["blocked"] else "PASS"
        if report["blocked"]:
            report["error"] = ("BLOCKED after " + str(MAX_PASSES) + " passes: " +
                               "; ".join(defect_str(d) for d in final_defects))
    report["state_hash"] = sha(canonical({
        "job_sha256": job_hash, "seed": seed, "verdict": report["verdict"],
        "attempts": report["attempts"], "blocked": report["blocked"],
        "manifest": report.get("manifest", {}),
        "planner_defects": report["planner_defects"],
        "checker_defects": report.get("checker_defects", [])}))
    report["events_written"] = len(log.events) + 1  # + run_finished below
    (out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    replay = {"version": 2, "job": job, "job_sha256": job_hash, "seed": seed,
              "verdict": report["verdict"], "manifest": report.get("manifest", {}),
              "attempts": report["attempts"], "state_hash": report["state_hash"]}
    (out / "replay.json").write_text(json.dumps(replay, indent=2, sort_keys=True) + "\n")
    (out / "defects.json").write_text(
        json.dumps(report["defects"], indent=2, sort_keys=True) + "\n")
    log.emit("planner", None, 0, "run_finished",
             artifacts={"report.json": sha((out / "report.json").read_bytes()),
                        "replay.json": sha((out / "replay.json").read_bytes()),
                        "defects.json": sha((out / "defects.json").read_bytes()),
                        **manifest_hashes(report.get("manifest", {}))},
             detail={"verdict": report["verdict"], "blocked": report["blocked"],
                     "attempts": report["attempts"], "state_hash": report["state_hash"]})
    lines = [f"# Dark Factory run — {report['job']}", "",
             f"Verdict: **{report['verdict']}**"
             + (" (BLOCKED escalation after " + str(MAX_PASSES) + " passes)"
                if report["blocked"] else ""), "",
             f"Run id: `{report['run_id']}`  Seed: `{seed}`  "
             f"Job sha256: `{job_hash}`  State hash: `{report['state_hash']}`",
             f"Attempts per stage: `{json.dumps(report['attempts'], sort_keys=True)}`"
             f" (max {MAX_PASSES} passes/stage)", "",
             f"Planner defects: {report['planner_defects'] or 'none'}",
             f"Checker defects: {report.get('checker_defects', 'n/a')}", "",
             "Audit trail: `events.jsonl` (append-only, hash-chained). "
             "Transcript: `room-export.md`.", "",
             "Replay: `python3 factory.py replay replay.json --out <dir>` "
             "re-runs the recorded job and verifies manifest + verdict + state hash.",
             "", "## Timeline (this run, from events.jsonl)", "",
             "| Seq | Timestamp (UTC) | Seat | Stage | Pass | Event |",
             "|---:|---|---|---|---:|---|"]
    for e in log.events:
        lines.append(f"| {e['seq']} | {e['ts']} | {e['seat']} | "
                     f"{e.get('stage') or '-'} | {e['pass']} | `{e['event']}` |")
    if report.get("manifest"):
        lines += ["", "| File | Bytes | sha256 |", "|---|---:|---|"]
        for rel, m in sorted(report["manifest"].items()):
            lines.append(f"| `{rel}` | {m['bytes']} | `{m['sha256']}` |")
    if report["diagnostics"]:
        lines += ["", "## Diagnostics", "", "| Code | Stage | Message | Hint |",
                  "|---|---|---|---|"]
        for d in report["diagnostics"]:
            lines.append(f"| `{d['code']}` | {d.get('stage') or '-'} | "
                         f"{d['message']} | {d['hint']} |")
    (out / "REPORT.md").write_text("\n".join(lines) + "\n")
    export_room(out, report)
    return report

def replay(recording_path, out_dir):
    """Re-run a recorded job; verify hash, manifest, verdict, state hash."""
    rec = json.loads(Path(recording_path).read_text())
    problems = []
    if rec.get("version") != 2:
        problems.append(f"unsupported replay version {rec.get('version')!r}")
    job = rec.get("job") or {}
    if sha(canonical(job)) != rec.get("job_sha256"):
        problems.append("recorded job does not match job_sha256 (tampered recording)")
        return {"verdict": "FAIL-replay", "problems": problems}
    report = run_job(job, out_dir)
    if report["verdict"] != rec.get("verdict"):
        problems.append(f"verdict drift: recorded {rec.get('verdict')} replayed {report['verdict']}")
    if report.get("manifest", {}) != rec.get("manifest", {}):
        problems.append("manifest drift: replayed files differ from recording")
    if report["state_hash"] != rec.get("state_hash"):
        problems.append("state hash drift: replay is not identical to recording")
    return {"verdict": "PASS" if not problems else "FAIL-replay",
            "problems": problems, "report": report}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "replay"])
    ap.add_argument("job", help="job JSON (run) or replay.json (replay)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "replay":
        result = replay(a.job, a.out)
        for p in result["problems"]:
            print(f"REPLAY-PROBLEM {p}")
        print(f"REPLAY {result['verdict']} out={a.out}")
        return 0 if result["verdict"] == "PASS" else 1
    job = json.loads(Path(a.job).read_text())
    report = run_job(job, a.out)
    print(f"VERDICT {report['verdict']} job={report['job']} out={a.out} "
          f"run_id={report['run_id']} seed={report['seed']} state={report['state_hash'][:12]}")
    return 0 if report["verdict"] == "PASS" else 1

if __name__ == "__main__":
    sys.exit(main())
