#!/usr/bin/env python3
"""Gate G20. Authoring cost does not regress.

Twelve L0 concurrency tasks live in `eval/par-tasks`. They use the same M8
protocol as G9: a fresh sandboxed workspace with the task, public cases, the
language manual, and `check.sh`; hidden cases decide the result; the model is
fixed to the A1 model and thinking level; each run gets the same five repairs
and 600 second cap.

Each task asks for L0 concurrency: Boofhead uses `par` or `task` over `pure`
kernels or moved task arguments, and Rust uses scoped threads. Race freedom is
a pass condition. For every built candidate the tool audits the source (no
L1 modules in kernels or tasks, no `unsafe` or `static mut` in Rust) and runs
the public and hidden cases across worker counts 1, 2, 3, 5, 8 (or repeated
runs for Rust), requiring byte identical stdout, stderr, and exit.

The sequential baseline is A1, read from `gates/g9-results-a1.json`. G20 is
accepted when the Boofhead first-attempt hidden pass rate is within ten
percentage points of A1's Boofhead rate (that is, at least 90 percent when A1
is 100 percent) and no race condition is found. A refusal is recorded with
the measured numbers.

Run from the repository root:

  python3 tools/g20.py --dry-run              # corpus, references, no model
  python3 tools/g20.py --verify               # same, keep build logs
  python3 tools/g20.py                        # 12 tasks x 2 arms x 3 trials
  python3 tools/g20.py --force                # ignore recorded results
  python3 tools/g20.py --tasks a,b --no-record --trials 1   # smoke run

Maintainer-only beyond `--dry-run`: a model run needs bubblewrap, the `pi`
CLI with opencode-go model access, and rustc on PATH.

Exit codes: 0 a completed recording (accepted or refused), 1 a failed check
or reference, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import g9  # noqa: E402

PAR_TASKS = ROOT / "eval" / "par-tasks"
PAR_CHECK = ROOT / "eval" / "par-check.sh"
GATES = ROOT / "gates"
G20_GATE = GATES / "G20.txt"
G20_RESULTS = GATES / "g20-results.json"
A1_RESULTS = GATES / "g9-results-a1.json"
PAR_TASK_COUNT = 12
COUNTS = (1, 2, 3, 5, 8)
RUST_RUNS = 2
FAILURE_CLASSES = ("compile_error", "trap", "wrong_output", "timeout",
                   "no_answer", "l0", "race")
THRESHOLD_POINTS = 10.0

FORBIDDEN_USE = re.compile(r"^\s*use\s+(os|time|rand)\s*;", re.M)
PAR_CALL = re.compile(r"\bpar\.(map|update|chunks)\b")
TASK_CALL = re.compile(r"\btask\.(spawn|join|join_all)\b")
L1_CALL = re.compile(r"\b(io|os|time|rand)\.")
FUNC_HEAD = re.compile(r"\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\s*->[^{]*\{")
SPAWN_TARGET = re.compile(r"\btask\.spawn\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)")
UNSAFE = re.compile(r"\bunsafe\b|\bstatic\s+mut\b")
THREAD_USE = re.compile(r"std::thread|thread::")


class Failure(Exception):
    """A corpus, build, or tooling failure. Reported, then exit 3."""


def configure_g9() -> None:
    g9.TASKS = PAR_TASKS
    g9.TASK_COUNT = PAR_TASK_COUNT
    g9.CHECK_PATH = PAR_CHECK


def load_tasks(only: list[str] | None = None):
    configure_g9()
    return g9.load_corpus(only)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def file_sha(path: Path) -> str:
    if not path.exists():
        return "missing"
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()[:16]


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------- L0 / race audit

def strip_source(text: str) -> str:
    text = re.sub(r"//[^\n]*", "", text)
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', text)


def function_bodies(clean: str) -> dict[str, tuple[str, bool]]:
    bodies: dict[str, tuple[str, bool]] = {}
    for match in FUNC_HEAD.finditer(clean):
        name = match.group(1)
        head = clean[match.start():match.end()]
        is_pure = re.search(r"->\s*[^{]*\bpure\b", head) is not None
        start = match.end() - 1
        depth = 0
        end = start
        while end < len(clean):
            ch = clean[end]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            end += 1
        bodies[name] = (clean[start + 1:end], is_pure)
    return bodies


def audit_boofhead(source: str) -> tuple[bool, str]:
    if FORBIDDEN_USE.search(source):
        return False, "imports an L1 module (os, time, or rand)"
    if not PAR_CALL.search(source) and not TASK_CALL.search(source):
        return False, "uses no par or task construct"
    clean = strip_source(source)
    bodies = function_bodies(clean)
    targets = set(SPAWN_TARGET.findall(clean))
    for name, (body, is_pure) in bodies.items():
        if is_pure and L1_CALL.search(body):
            return False, f"pure function {name} calls an L1 module"
        if name in targets and L1_CALL.search(body):
            return False, f"spawned task function {name} calls an L1 module"
    return True, ""


def audit_rust(source: str) -> tuple[bool, str]:
    if UNSAFE.search(source):
        return False, "uses unsafe or static mut"
    if not THREAD_USE.search(source):
        return False, "uses no std::thread construct"
    return True, ""


def audit_source(source: Path, arm: str) -> tuple[bool, str]:
    if not source.exists():
        return False, "source file is missing"
    text = source.read_text(encoding="utf-8", errors="replace")
    return audit_boofhead(text) if arm == "boofhead" else audit_rust(text)


def run_prog(where: Path, extra_env: dict, case, timeout: float):
    try:
        return subprocess.run(
            [str(where / "prog")], cwd=str(where),
            env={**os.environ, **extra_env}, input=case.stdin,
            capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None


def runtime_race(where: Path, arm: str, cases, timeout: float = g9.CASE_TIMEOUT
                 ) -> tuple[bool, list[str]]:
    """Every case must produce identical bytes at all counts or repeated runs."""
    problems: list[str] = []
    if not (where / "prog").exists():
        return False, ["no binary"]
    for case in cases:
        envs = ([{"BOOFHEAD_WORKERS": str(count)} for count in COUNTS]
                if arm == "boofhead" else [{} for _ in range(RUST_RUNS)])
        seen = []
        labels = COUNTS if arm == "boofhead" else tuple(range(1, RUST_RUNS + 1))
        for label, extra in zip(labels, envs):
            result = run_prog(where, extra, case, timeout)
            if result is None:
                problems.append(f"{case.name} run {label}: timeout")
                seen = []
                break
            seen.append((result.stdout, result.stderr, result.returncode))
        if not seen:
            continue
        first = seen[0]
        for label, current in zip(labels[1:], seen[1:]):
            if current != first:
                problems.append(
                    f"{case.name}: run {labels[0]} differs from run {label} "
                    f"(exit {first[2]} vs {current[2]}, "
                    f"stdout {first[0]!r} vs {current[0]!r}, "
                    f"stderr {first[1]!r} vs {current[1]!r})")
                break
    return not problems, problems


# --------------------------------------------------------------- reference check

def check_reference(task, arm: str, root: Path, rustc: str, keep: bool):
    where = root / f"{task.id}-{arm}"
    configure_g9()
    g9.write_workspace(task, arm, where)
    shutil.copyfile(PAR_TASKS / task.id / "ref" / g9.SOURCE[arm],
                    where / g9.SOURCE[arm])
    notes = [f"{task.id} {arm}: ref {task.ref_lines[arm]} lines"]
    problems: list[str] = []
    ok, reason = audit_source(where / g9.SOURCE[arm], arm)
    if not ok:
        problems.append(f"{task.id} {arm}: L0 audit failed: {reason}")
    built, log = g9.build(where, arm, rustc)
    if not built:
        problems.append(f"{task.id} {arm}: build failed\n{log}")
    else:
        for group, cases in (("public", task.public), ("hidden", task.hidden)):
            passed, worst, details = g9.score(where, cases)
            if passed != len(cases):
                problems.append(
                    f"{task.id} {arm}: {group} {passed}/{len(cases)} ({worst})\n"
                    + "\n".join(f"  {d['case']}: {d['kind']}" for d in details[:3]))
            else:
                notes.append(f"  {group} {passed}/{len(cases)}")
        race_ok, race_details = runtime_race(where, arm, task.public + task.hidden)
        if not race_ok:
            problems.append(f"{task.id} {arm}: race matrix failed\n"
                            + "\n".join("  " + line for line in race_details[:4]))
        else:
            notes.append("  race matrix equal")
    if not keep:
        shutil.rmtree(where, ignore_errors=True)
    return notes, problems


def validate(tasks, jobs: int, keep: bool, verify: bool) -> int:
    rustc = g9.find_rustc()
    g9.pin_compiler()
    root = Path(tempfile.mkdtemp(prefix="g20-verify-" if verify else "g20-dry-"))
    started = time.monotonic()
    notes: list[str] = []
    problems: list[str] = []
    try:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {
                pool.submit(check_reference, task, arm, root, rustc, keep): (task, arm)
                for task in tasks for arm in g9.ARMS
            }
            for future in as_completed(futures):
                task, arm = futures[future]
                try:
                    task_notes, task_problems = future.result()
                except Failure as exc:
                    task_notes, task_problems = [], [f"{task.id} {arm}: {exc}"]
                notes.extend(task_notes)
                problems.extend(task_problems)
    finally:
        if keep:
            print(f"logs: {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    for line in sorted(notes):
        print(line)
    if problems:
        for line in sorted(problems):
            print(f"FAIL {line}")
        print(f"corpus: {len(problems)} problem(s) across {len(tasks)} tasks")
        return 1
    counts = {d: sum(1 for t in tasks if t.difficulty == d)
              for d in ("easy", "medium", "hard")}
    public = sum(len(t.public) for t in tasks)
    hidden = sum(len(t.hidden) for t in tasks)
    print(f"corpus: {len(tasks)} tasks ({counts['easy']} easy, "
          f"{counts['medium']} medium, {counts['hard']} hard), "
          f"{public} public and {hidden} hidden cases")
    print(f"references: {len(tasks) * 2} build, pass every case, L0 audit and "
          f"race matrix clean")
    print(f"compiler: ./boofhead sha256:{g9.COMPILER_SHA} ({g9.COMPILER_BYTES} bytes)")
    print(f"time: {g9.one_line(time.monotonic() - started)}s")
    return 0


# --------------------------------------------------------------- solver run

def attempt_class(source: Path, result: dict, build_ok: bool, l0_ok: bool,
                  race_ok: bool, public_ok: bool, hidden_ok: bool) -> str | None:
    if result["timed_out"]:
        return "timeout"
    if not source.exists() or source.stat().st_size == 0:
        return "no_answer"
    if not build_ok:
        return "compile_error"
    if not l0_ok:
        return "l0"
    if not race_ok:
        return "race"
    if not public_ok:
        return "wrong_output"
    if not hidden_ok:
        return "wrong_output"
    return None


def run_one(task, arm: str, trial: int, settings, root: Path, template: str,
            pi: str, rustc: str) -> dict:
    where = root / f"{task.id}-{arm}-t{trial}"
    configure_g9()
    g9.write_workspace(task, arm, where)
    prompt = g9.render_prompt(template, task, arm)
    source = where / g9.SOURCE[arm]
    started = time.monotonic()
    attempts: list[dict] = []
    solved = False
    first_hidden = False
    feedback = ""
    for number in range(settings.repairs + 1):
        if number == 0:
            message = prompt
            kind = "initial"
        else:
            message = (prompt + "\n\n## Repair attempt\n\n" + feedback +
                       "\n\nFix the program in place. The public cases in `public/` "
                       "are the only feedback you get.\n")
            kind = "repair"
        result = g9.invoke(message, where, settings, pi, rustc, number)
        built = False
        public_passed = 0
        hidden_passed = None
        l0_ok = False
        l0_reason = ""
        race_ok = False
        race_details: list[str] = []
        details: list[dict] = []
        public_ok = False
        hidden_ok = False
        failure = None
        if result["timed_out"]:
            failure = "timeout"
        elif not source.exists() or source.stat().st_size == 0:
            failure = "no_answer"
            feedback = "No source file was written."
        else:
            built, log = g9.build(where, arm, rustc)
            if not built:
                failure = "compile_error"
                feedback = ("Build failed. The compiler said:\n```\n" + log + "\n```\n")
            else:
                l0_ok, l0_reason = audit_source(source, arm)
                public_passed, worst, details = g9.score(where, task.public)
                race_pub_ok, race_pub_details = runtime_race(where, arm, task.public)
                public_ok = (public_passed == len(task.public) and l0_ok and
                             race_pub_ok)
                race_ok = race_pub_ok
                race_details = list(race_pub_details)
                if not public_ok:
                    failure = attempt_class(source, result, True, l0_ok, race_pub_ok,
                                            False, False)
                    if not l0_ok:
                        feedback = (
                            "The L0 concurrency requirement failed: " + l0_reason +
                            ".\nUse Boofhead `par`/`task` with `pure` kernels or moved "
                            "arguments, and keep `os`, `time`, `rand`, and `io` out "
                            "of kernels and tasks.\n")
                        if arm == "rust":
                            feedback = (
                                "The concurrency requirement failed: " + l0_reason +
                                ".\nUse `std::thread` and no `unsafe` or mutable "
                                "statics.\n")
                    elif not race_pub_ok:
                        feedback = ("The race-freedom check failed across worker "
                                    "counts or repeated runs:\n" +
                                    "\n".join(race_pub_details[:6]) + "\n")
                    else:
                        feedback = ("Build succeeded. " + g9.public_feedback(
                            public_passed, len(task.public), details) +
                            "\nThe expected outputs are in `public/`.\n")
                else:
                    hidden_passed, worst, hidden_details = g9.score(where, task.hidden)
                    race_hid_ok, race_hid_details = runtime_race(
                        where, arm, task.hidden)
                    race_ok = race_ok and race_hid_ok
                    if not race_hid_ok:
                        race_details.extend(race_hid_details)
                    hidden_ok = hidden_passed == len(task.hidden) and race_hid_ok
                    if hidden_ok:
                        solved = True
                        if number == 0:
                            first_hidden = True
                    elif hidden_passed == len(task.hidden):
                        failure = "race"
                    else:
                        failure = "trap" if worst == "trap" else (
                            "timeout" if worst == "timeout" else "wrong_output")
        race_free = bool(built and l0_ok and race_ok)
        attempts.append({
            "index": number,
            "kind": kind,
            "seconds": round(result["seconds"], 3),
            "input_tokens": result["usage"]["input"],
            "output_tokens": result["usage"]["output"],
            "cache_read_tokens": result["usage"]["cache_read"],
            "build_ok": built,
            "public_passed": public_passed,
            "public_total": len(task.public),
            "hidden_passed": hidden_passed,
            "hidden_total": len(task.hidden) if hidden_passed is not None else None,
            "l0_ok": l0_ok,
            "l0_reason": l0_reason,
            "race_ok": race_ok,
            "race_free": race_free,
            "race_details": race_details[:6],
            "failure_class": failure,
            "outside": result.get("outside", []),
            "unmounted": result.get("unmounted", []),
            "exit": result["exit"],
        })
        if solved or public_ok:
            break
    wall = time.monotonic() - started
    last = attempts[-1]
    run = {
        "task": task.id,
        "arm": arm,
        "trial": trial,
        "first_attempt_hidden_pass": first_hidden,
        "solved_after_repairs": solved,
        "repairs_used": len(attempts) - 1,
        "input_tokens": sum(a["input_tokens"] for a in attempts),
        "output_tokens": sum(a["output_tokens"] for a in attempts),
        "cache_read_tokens": sum(a["cache_read_tokens"] for a in attempts),
        "seconds": round(sum(a["seconds"] for a in attempts), 3),
        "wall_seconds": round(wall, 3),
        "race_free": last["race_free"],
        "first_attempt_race_free": attempts[0]["race_free"],
        "failure_class": None if solved else last["failure_class"],
        "outside_calls": sorted({n for a in attempts for n in a.get("outside", [])}),
        "unmounted_paths": sorted({n for a in attempts
                                   for n in a.get("unmounted", [])}),
        "attempts": attempts,
    }
    if not settings.keep:
        shutil.rmtree(root, ignore_errors=True)
    return run


# --------------------------------------------------------------- aggregate / report

def load_a1() -> dict:
    if not A1_RESULTS.exists():
        raise Failure(f"{A1_RESULTS.relative_to(ROOT)} is missing; G20 compares "
                      "against the A1 sequential instrument")
    try:
        payload = json.loads(A1_RESULTS.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Failure(f"{A1_RESULTS.relative_to(ROOT)} is not JSON: {exc}")
    runs = payload.get("runs", [])
    out = {}
    for arm in g9.ARMS:
        arm_runs = [r for r in runs if r.get("arm") == arm]
        passes = sum(1 for r in arm_runs if r.get("first_attempt_hidden_pass"))
        out[arm] = {
            "runs": len(arm_runs),
            "passes": passes,
            "rate": passes / len(arm_runs) if arm_runs else None,
            "meta": payload.get("meta", {}),
        }
    return out


def aggregate(runs: list[dict]) -> dict:
    table = {}
    for arm in g9.ARMS:
        arm_runs = [r for r in runs if r["arm"] == arm]
        solved = [r for r in arm_runs if r["solved_after_repairs"]]
        first = [r for r in arm_runs if r["first_attempt_hidden_pass"]]
        race_runs = [r for r in arm_runs if r.get("race_free")]
        first_race = [r for r in arm_runs if r.get("first_attempt_race_free")]
        attempts = [a for r in arm_runs for a in r.get("attempts", [])]
        tokens = [float(r["input_tokens"] + r["output_tokens"]) for r in solved]
        seconds = [float(r["seconds"]) for r in solved]
        repairs = [float(r["repairs_used"]) for r in solved]
        table[arm] = {
            "runs": len(arm_runs),
            "first_passes": len(first),
            "first_rate": len(first) / len(arm_runs) if arm_runs else None,
            "solved": len(solved),
            "solved_rate": len(solved) / len(arm_runs) if arm_runs else None,
            "race_free_runs": len(race_runs),
            "first_race_free_runs": len(first_race),
            "race_attempts": sum(1 for a in attempts if a.get("race_free")),
            "built_attempts": sum(1 for a in attempts if a.get("build_ok")),
            "built_race_attempts": sum(1 for a in attempts
                                       if a.get("build_ok") and a.get("race_free")),
            "attempts": len(attempts),
            "first_classes": {
                name: sum(1 for r in arm_runs
                          if ((r.get("attempts") or [{}])[0].get("failure_class")
                              or "solved") == name)
                for name in FAILURE_CLASSES + ("solved",)
            },
            "race_violations": [
                f"{r['task']} {r['arm']} t{r['trial']} attempt {a['index']}: "
                + ("; ".join(a.get("race_details", [])) or a.get("l0_reason") or
                   "race check failed")
                for r in arm_runs for a in r.get("attempts", [])
                if a.get("build_ok") and not a.get("race_free")
            ],
            "mean_repairs_to_green": statistics.mean(repairs) if repairs else None,
            "tokens_per_solved": tokens,
            "seconds_per_solved": seconds,
            "total_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in arm_runs),
            "total_seconds": sum(r["seconds"] for r in arm_runs),
            "total_wall_seconds": sum(r["wall_seconds"] for r in arm_runs),
            "attempt_classes": {
                name: sum(1 for a in attempts
                          if (a["failure_class"] or "solved") == name)
                for name in FAILURE_CLASSES + ("solved",)
            },
        }
    return table


def failure_table(runs: list[dict]) -> dict:
    table = {arm: {name: 0 for name in FAILURE_CLASSES + ("solved",)}
             for arm in g9.ARMS}
    for run in runs:
        key = "solved" if run["solved_after_repairs"] else run["failure_class"]
        if key not in table[run["arm"]]:
            key = "no_answer"
        table[run["arm"]][key] += 1
    return table


def report(tasks, runs, settings, wall, pi, rustc, template, a1, full) -> str:
    lines = ["G20 authoring cost does not regress"]
    lines.append(f"recorded: {today()}")
    counts = {d: sum(1 for t in tasks if t.difficulty == d)
              for d in ("easy", "medium", "hard")}
    public = sum(len(t.public) for t in tasks)
    hidden = sum(len(t.hidden) for t in tasks)
    stats = aggregate(runs)
    failures = failure_table(runs)
    lines.append(f"corpus: {len(tasks)} tasks ({counts['easy']} easy, "
                 f"{counts['medium']} medium, {counts['hard']} hard), "
                 f"{public} public and {hidden} hidden cases")
    lines.append("task set: twelve L0 concurrency tasks under the M8 protocol")
    lines.append(f"model: {settings.model}, thinking {settings.thinking}")
    lines.append(f"pi: {g9.pi_version(pi)}  rustc: {g9.rustc_version(rustc)}  "
                 f"python: {platform.python_version()}")
    lines.append(f"boofhead: {g9.sha256(ROOT / 'boofhead')} launcher, workspace "
                 f"./boofhead sha256:{g9.COMPILER_SHA} ({g9.COMPILER_BYTES} bytes)")
    lines.append("sandbox: bwrap --unshare-all --share-net; the repository and "
                 "~/.pi are not mounted")
    lines.append(f"check: ./check.sh ({file_sha(PAR_CHECK)}), prompt "
                 f"{file_sha(g9.PROMPT_PATH)}, manual {file_sha(g9.MANUAL_PATH)}")
    lines.append(f"run: {len(tasks)} tasks x {len(g9.ARMS)} arms x "
                 f"{settings.trials} trial(s), repairs {settings.repairs}, "
                 f"timeout {int(settings.timeout)}s, jobs {settings.jobs}")
    a1_meta = next(iter(a1.values())).get("meta", {})
    lines.append(
        f"baseline A1: gates/G9-A1.txt, gates/g9-results-a1.json "
        f"({a1_meta.get('written', 'unknown')}), "
        f"model {a1_meta.get('model', 'unknown')} thinking "
        f"{a1_meta.get('thinking', 'unknown')}, manual "
        f"{a1_meta.get('manual_sha', 'unknown')}, "
        f"compiler {str(a1_meta.get('compiler_sha', 'unknown'))[:16]}")
    outside_total = sum(len(r.get("outside_calls", [])) for r in runs)
    unmounted = sorted({p for r in runs for p in r.get("unmounted_paths", [])})
    lines.append(f"outside paths named: {outside_total} "
                 f"(all visible: toolchain and scratch)"
                 if not unmounted else
                 f"outside paths named: {outside_total} (unmounted: {len(unmounted)})")
    lines.append(f"unmounted paths named: {len(unmounted)}")
    lines.append("")
    lines.append("arm results")
    for arm in g9.ARMS:
        item = stats[arm]
        runs_word = "run" if item["runs"] == 1 else "runs"
        lines.append(f"  {arm}: {item['runs']} {runs_word}")
        if item["runs"]:
            lines.append(f"    first attempt hidden pass: {item['first_passes']}/"
                         f"{item['runs']} ({100.0 * item['first_rate']:.1f}%)")
            lines.append(f"    solved after {settings.repairs} repair(s): "
                         f"{item['solved']}/{item['runs']} "
                         f"({100.0 * item['solved_rate']:.1f}%)")
            green = item["mean_repairs_to_green"]
            lines.append("    mean repairs to green on solved: "
                         + ("none" if green is None else g9.one_line(green, 2)))
            lines.append(f"    tokens per solved task: "
                         f"{g9.median_spread(item['tokens_per_solved'])} "
                         f"[{g9.spread(item['tokens_per_solved'], 0)}]")
            lines.append(f"    seconds per solved task: "
                         f"{g9.median_spread(item['seconds_per_solved'])} "
                         f"[{g9.spread(item['seconds_per_solved'], 1)}]")
            lines.append(f"    totals: {item['total_tokens']} tokens, "
                         f"{g9.one_line(item['total_seconds'])}s model, "
                         f"{g9.one_line(item['total_wall_seconds'])}s run wall, "
                         f"{item['attempts']} attempts")
    lines.append("")
    lines.append(f"tasks ({settings.trials} trial(s) per arm)")
    lines.append("  task                         arm    first  solved  race-free")
    for task in tasks:
        for arm in g9.ARMS:
            subset = [r for r in runs if r["task"] == task.id and r["arm"] == arm]
            first = sum(1 for r in subset if r["first_attempt_hidden_pass"])
            solved = sum(1 for r in subset if r["solved_after_repairs"])
            race = sum(1 for r in subset if r.get("race_free"))
            lines.append(f"  {task.id:<28} {arm:<6} {first}/{len(subset):<4} "
                         f"{solved}/{len(subset):<4}  {race}/{len(subset)}")
    lines.append("")
    lines.append("race freedom (pass condition)")
    lines.append("  method: source audit plus runtime matrix; Boofhead runs every "
                 "public and hidden case at worker counts 1 2 3 5 8 and compares "
                 "stdout, stderr, and exit bytes; Rust runs every case twice and "
                 "rejects unsafe and static mut")
    lines.append("  source audit: Boofhead requires par or task calls, rejects os, "
                 "time, and rand imports, and rejects L1 calls in pure functions "
                 "and spawned task functions; Rust requires std::thread and rejects "
                 "unsafe and static mut")
    lines.append("  compiler isolation: gates/G11.txt records that shared mutable "
                 "locations are rejected and pure kernels receive copy-shaped values "
                 "and return pointer-free results")
    for arm in g9.ARMS:
        item = stats[arm]
        lines.append(
            f"  {arm}: final runs race-free {item['race_free_runs']}/"
            f"{item['runs']}, built attempts race-free "
            f"{item['built_race_attempts']}/{item['built_attempts']} of "
            f"{item['attempts']} attempts, first attempts race-free "
            f"{item['first_race_free_runs']}/{item['runs']}, race violations "
            f"{len(item['race_violations'])}")
        for line in item["race_violations"][:12]:
            lines.append("    violation: " + line)
    race_pass = all(not stats[arm]["race_violations"] for arm in g9.ARMS)
    lines.append(f"  race freedom verdict: {'PASS' if race_pass else 'FAIL'}")
    lines.append("")
    lines.append("failure classes (final run)")
    header = "  arm       " + "".join(f"{name:<14}" for name in
                                       FAILURE_CLASSES + ("solved",))
    lines.append(header.rstrip())
    for arm in g9.ARMS:
        row = f"  {arm:<10}" + "".join(
            f"{failures[arm][name]:<14}" for name in FAILURE_CLASSES + ("solved",))
        lines.append(row.rstrip())
    lines.append("")
    lines.append("first attempt classes")
    lines.append(header)
    for arm in g9.ARMS:
        row = f"  {arm:<10}" + "".join(
            f"{stats[arm]['first_classes'][name]:<14}"
            for name in FAILURE_CLASSES + ("solved",))
        lines.append(row.rstrip())
    lines.append("")
    lines.append("attempt classes (every attempt)")
    lines.append(header)
    for arm in g9.ARMS:
        row = f"  {arm:<10}" + "".join(
            f"{stats[arm]['attempt_classes'][name]:<14}"
            for name in FAILURE_CLASSES + ("solved",))
        lines.append(row.rstrip())
    lines.append("")
    lines.append("per run")
    lines.append("  task                         arm    trial first solved race "
                 "repairs    in    out seconds wall class")
    for item in sorted(runs, key=lambda r: (r["arm"], r["task"], r["trial"])):
        lines.append(
            f"  {item['task']:<28} {item['arm']:<6} {item['trial']:>5} "
            f"{str(item['first_attempt_hidden_pass'])[0]:>5} "
            f"{str(item['solved_after_repairs'])[0]:>6} "
            f"{str(bool(item.get('race_free')))[0]:>4} "
            f"{item['repairs_used']:>7} {item['input_tokens']:>6} "
            f"{item['output_tokens']:>6} {g9.one_line(item['seconds']):>7} "
            f"{g9.one_line(item['wall_seconds']):>4} "
            f"{item['failure_class'] or '-'}")
    lines.append("")
    lines.append("commands")
    lines.append("  solver: " + g9.solver_command(settings, pi, template))
    lines.append("  boofhead:  " + " ".join(map(str, g9.build_argv("boofhead", rustc))))
    lines.append("  rust:   " + " ".join(map(str, g9.build_argv("rust", rustc))))
    lines.append("  check:  ./check.sh (public cases and worker matrix)")
    lines.append("")
    if runs:
        model_seconds = sum(r["seconds"] for r in runs)
        run_wall = sum(r["wall_seconds"] for r in runs)
        share = 100.0 * model_seconds / run_wall if run_wall else 0.0
        if wall is not None:
            parallel = run_wall / wall if wall else 0.0
            lines.append(f"wall: {g9.one_line(wall)}s, summed run wall "
                         f"{g9.one_line(run_wall)}s, model calls "
                         f"{g9.one_line(model_seconds)}s ({g9.one_line(share)}% of run "
                         f"wall), parallelism {g9.one_line(parallel, 2)}x")
        else:
            lines.append(f"wall: results loaded from gates/g20-results.json; summed "
                         f"run wall {g9.one_line(run_wall)}s, model calls "
                         f"{g9.one_line(model_seconds)}s ({g9.one_line(share)}% of "
                         f"run wall)")
        if wall is not None:
            lines.append(g9.limiter(stats, g9.ARMS, share, settings))
        else:
            a = statistics.median(stats["boofhead"]["tokens_per_solved"] or [0.0])
            b = statistics.median(stats["rust"]["tokens_per_solved"] or [0.0])
            ratio = max(a, b) / min(a, b) if a and b else 0.0
            total_runs = sum(stats[arm]["runs"] for arm in g9.ARMS)
            total_attempts = sum(stats[arm]["attempts"] for arm in g9.ARMS)
            lines.append(f"limiter: model calls are {g9.one_line(share)}% of summed "
                         f"run wall; boofhead costs {g9.one_line(ratio, 2)}x rust's "
                         f"tokens per solved task ({int(a)} against {int(b)}); "
                         f"{g9.one_line(total_attempts / max(1, total_runs), 2)} "
                         f"attempts per run")
    lines.append("")
    lines.append("acceptance")
    seq = a1.get("boofhead", {})
    par = stats["boofhead"]
    seq_rate = seq.get("rate")
    par_rate = par.get("first_rate")
    lines.append(f"  sequential instrument A1 (boofhead): "
                 f"{seq.get('passes', 0)}/{seq.get('runs', 0)} "
                 f"({100.0 * seq_rate:.1f}%)" if seq_rate is not None else
                 "  sequential instrument A1 (boofhead): unavailable")
    if par_rate is not None:
        delta = 100.0 * (par_rate - (seq_rate or 0.0))
        floor = 100.0 * ((seq_rate or 0.0) - THRESHOLD_POINTS / 100.0)
        within = par_rate >= (seq_rate or 0.0) - THRESHOLD_POINTS / 100.0
        lines.append(f"  L0 par arm first-attempt rate: {par['first_passes']}/"
                     f"{par['runs']} ({100.0 * par_rate:.1f}%)")
        lines.append(f"  difference: {delta:+.1f} points; required at least "
                     f"{floor:.1f}% (within {THRESHOLD_POINTS:.0f} points of A1)")
        accepted = within and race_pass
        if accepted:
            lines.append("verdict: accepted (first-attempt rate within ten points "
                         "of A1 and race freedom passes)")
        else:
            reasons = []
            if not within:
                reasons.append(
                    f"first-attempt rate {100.0 * par_rate:.1f}% falls "
                    f"{abs(delta):.1f} points below the sequential A1 rate "
                    f"{100.0 * seq_rate:.1f}%")
            if not race_pass:
                reasons.append("race freedom failed")
            lines.append("verdict: refused (" + "; ".join(reasons) + ")")
    else:
        lines.append("verdict: incomplete")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------- main

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="g20.py", description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="validate the corpus and references, no model calls")
    parser.add_argument("--verify", action="store_true",
                        help="like --dry-run, keep the build logs")
    parser.add_argument("--tasks", metavar="IDS",
                        help="comma separated task ids for subsets or smoke runs")
    parser.add_argument("--jobs", type=int, default=12,
                        help="parallel runs (default 12)")
    parser.add_argument("--trials", type=int, default=3,
                        help="trials per task and arm (default 3)")
    parser.add_argument("--repairs", type=int, default=5,
                        help="repairs per run (default 5)")
    parser.add_argument("--timeout", type=float, default=600.0,
                        help="seconds for one solver call (default 600)")
    parser.add_argument("--model", default="opencode-go/deepseek-v4.1-flash")
    parser.add_argument("--thinking", default="high")
    parser.add_argument("--record", dest="record", action="store_true",
                        default=True, help="write the gate record (default on)")
    parser.add_argument("--no-record", dest="record", action="store_false")
    parser.add_argument("--force", action="store_true",
                        help="rerun results already recorded")
    parser.add_argument("--keep", action="store_true", help="keep the workspaces")
    return parser.parse_args(argv)


def result_key(run: dict) -> str:
    return f"{run['task']}|{run['arm']}|{run['trial']}"


def load_results(path: Path):
    if not path.exists():
        return {}, {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Failure(f"{path.relative_to(ROOT)} is not JSON: {exc}")
    runs = raw.get("runs", []) if isinstance(raw, dict) else raw
    meta = raw.get("meta", {}) if isinstance(raw, dict) else {}
    return {result_key(r): r for r in runs if "task" in r}, meta


def write_results(path: Path, runs: dict, settings, task_count: int, trials: int):
    payload = {
        "meta": {
            "model": settings.model,
            "thinking": settings.thinking,
            "repairs": settings.repairs,
            "timeout": settings.timeout,
            "trials": trials,
            "tasks": task_count,
            "compiler_sha": g9.COMPILER_SHA,
            "compiler_bytes": g9.COMPILER_BYTES,
            "manual_sha": file_sha(g9.MANUAL_PATH),
            "check_sha": file_sha(PAR_CHECK),
            "prompt_sha": file_sha(g9.PROMPT_PATH),
            "sandbox": "bwrap",
            "written": today(),
        },
        "runs": sorted(runs.values(),
                       key=lambda r: (r["arm"], r["task"], r["trial"])),
    }
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=False) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def settings_key(settings, template_sha: str) -> dict:
    return {
        "model": settings.model,
        "thinking": settings.thinking,
        "repairs": settings.repairs,
        "timeout": settings.timeout,
        "manual_sha": file_sha(g9.MANUAL_PATH),
        "check_sha": file_sha(PAR_CHECK),
        "prompt_sha": template_sha,
    }


def main(argv: list[str]) -> int:
    opts = parse_args(argv)
    try:
        tasks = load_tasks([t.strip() for t in opts.tasks.split(",")]
                           if opts.tasks else None)
        template = g9.load_prompt()
        g9.check_sh()
        if not PAR_CHECK.exists():
            raise Failure(f"{PAR_CHECK.relative_to(ROOT)} is missing")
        g9.find_rustc()
        g9.pin_compiler()
    except Failure as exc:
        sys.stderr.write(f"g20: {exc}\n")
        return 3

    if opts.dry_run or opts.verify:
        return validate(tasks, opts.jobs, opts.verify, opts.verify)

    try:
        a1 = load_a1()
    except Failure as exc:
        sys.stderr.write(f"g20: {exc}\n")
        return 3
    settings = g9.Settings(opts.model, opts.thinking, opts.repairs, opts.timeout,
                           opts.jobs, opts.trials, opts.keep, opts.force)
    full = (len(tasks) == PAR_TASK_COUNT and opts.trials >= 3 and
            all(arm in g9.ARMS for arm in g9.ARMS))
    template_sha = file_sha(g9.PROMPT_PATH)
    existing: dict = {}
    if opts.record and not opts.force:
        try:
            existing, meta = load_results(G20_RESULTS)
        except Failure as exc:
            sys.stderr.write(f"g20: {exc}\n")
            return 3
        if meta:
            wanted = settings_key(settings, template_sha)
            if meta.get("compiler_sha") not in (None, g9.COMPILER_SHA):
                raise Failure(
                    f"{G20_RESULTS.relative_to(ROOT)} was recorded with compiler "
                    f"{meta.get('compiler_sha')}; the pinned compiler is "
                    f"{g9.COMPILER_SHA}. Pass --force to replace it")
            for key, value in wanted.items():
                if meta.get(key) != value:
                    raise Failure(
                        f"{G20_RESULTS.relative_to(ROOT)} was recorded with "
                        f"different {key}; pass --force to replace it")
    pi = shutil.which("pi")
    if not pi:
        sys.stderr.write("g20: pi not found on PATH\n")
        return 3
    rustc = g9.find_rustc()

    selected = {task.id for task in tasks}
    jobs = []
    for task in tasks:
        for arm in g9.ARMS:
            for trial in range(1, opts.trials + 1):
                probe = {"task": task.id, "arm": arm, "trial": trial}
                if result_key(probe) in existing:
                    continue
                jobs.append(probe)
    if not jobs:
        print(f"nothing to do: {len(existing)} result(s) in "
              f"{G20_RESULTS.relative_to(ROOT)}")
    print(f"g20: {len(jobs)} run(s), {settings.jobs} job(s) in parallel, "
          f"model {settings.model} thinking {settings.thinking}")

    started = time.monotonic()
    completed = dict(existing)
    failed = False
    work_root = Path(tempfile.mkdtemp(prefix="g20-work-"))
    with ThreadPoolExecutor(max_workers=settings.jobs) as pool:
        futures = {
            pool.submit(
                run_one, next(t for t in tasks if t.id == job["task"]),
                job["arm"], job["trial"], settings,
                Path(tempfile.mkdtemp(
                    prefix=f"g20-run-{job['task']}-{job['arm']}-{job['trial']}-")),
                template, pi, rustc): job
            for job in jobs
        }
        for future in as_completed(futures):
            job = futures[future]
            try:
                run = future.result()
            except Failure as exc:
                sys.stderr.write(
                    f"g20: {job['task']} {job['arm']} trial {job['trial']}: "
                    f"{exc}\n")
                failed = True
                continue
            completed[result_key(run)] = run
            if opts.record:
                write_results(G20_RESULTS, completed, settings, len(tasks),
                              opts.trials)
            state = "solved" if run["solved_after_repairs"] else (
                run["failure_class"] or "?")
            print(f"  {run['task']:<28} {run['arm']:<6} t{run['trial']} "
                  f"{run['repairs_used']} repair(s) "
                  f"race={'Y' if run.get('race_free') else 'N'} "
                  f"{run['seconds']:6.1f}s "
                  f"{run['input_tokens']:>6}+{run['output_tokens']:<5} {state}")
    shutil.rmtree(work_root, ignore_errors=True)
    wall = time.monotonic() - started if jobs else None
    runs = sorted((r for r in completed.values()
                   if r["task"] in selected and r["trial"] <= opts.trials),
                  key=lambda r: (r["arm"], r["task"], r["trial"]))
    if failed:
        sys.stderr.write("g20: a run failed at the harness level; no record written\n")
        return 3
    if opts.record:
        write_results(G20_RESULTS, completed, settings, len(tasks), opts.trials)
        record = report(tasks, runs, settings, wall, pi, rustc, template, a1,
                        full)
        G20_GATE.write_text(record, encoding="utf-8")
        print(f"recorded {G20_RESULTS.relative_to(ROOT)} and "
              f"{G20_GATE.relative_to(ROOT)}")
    print(report(tasks, runs, settings, wall, pi, rustc, template, a1, full))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
