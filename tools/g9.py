#!/usr/bin/env python3
"""Gate G9. Authoring evaluation: one corpus, two languages, one model.

`ROADMAP.md` owns the design. Forty small authoring tasks live in `eval/tasks`,
each with a prompt, visible cases, held-out cases, and two reference solutions.
This tool proves the corpus is well raised before spending a token: every
reference builds and passes every case in its own language.

A solver run gets a fresh directory with the prompt, an empty source file, the
check script, and the public cases only. The Boofhead arm also gets
`eval/manual.md`, the language reference, because a language nobody has been
taught is a language nobody can author in. The solver is one `pi` process with
tools, no session, no skills, and no MCP. A failed public run spends a repair
with the build output and the public report; a hidden failure stops the run and
is never shown. Hidden cases decide every metric.

Run from the repository root:

  python3 tools/g9.py --dry-run          # corpus integrity, no model calls
  python3 tools/g9.py --verify           # same, keep the build logs
  python3 tools/g9.py --pilot 3          # 3 tasks, both arms, 1 trial
  python3 tools/g9.py                    # 40 tasks, both arms, 3 trials
  python3 tools/g9.py --force            # rerun results already in the JSON
  python3 tools/g9.py --tasks a,b --dry-run   # authoring subset

Exit codes: 0 every check or run passed, 1 a failed check or an unsolved full
run, 3 a tooling failure.

Maintainer-only beyond `--dry-run`: a model run needs bubblewrap, the `pi`
CLI with opencode-go model access, and rustc on PATH (mise shims under
`~/.local/share/mise` are found automatically).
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
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
TASKS = EVAL / "tasks"
PROMPT_PATH = EVAL / "prompt.txt"
MANUAL_PATH = EVAL / "manual.md"
CHECK_PATH = EVAL / "check.sh"
GATES = ROOT / "gates"
BOOFHEAD = ROOT / "boofhead"
FULL_GATE = GATES / "G9.txt"
FULL_RESULTS = GATES / "g9-results.json"
PILOT_GATE = GATES / "G9-PILOT.txt"
PILOT_RESULTS = GATES / "g9-results-PILOT.json"

ARMS = ("boofhead", "rust")
SOURCE = {"boofhead": "main.bh", "rust": "main.rs"}
LANG = {"boofhead": "Boofhead", "rust": "Rust"}
# The manual line in the workspace listing. Rust is assumed known, so its arm gets
# no manual and an empty replacement keeps the bullet list intact.
DOCS = {"boofhead": "- manual.md: the Boofhead language reference. Read it before you "
                 "write any code.\n",
        "rust": ""}
PLACEHOLDERS = ("{{TASK}}", "{{LANG}}", "{{CHECK}}", "{{DOCS}}")
CHECK = "./check.sh"
CASE_TIMEOUT = 10.0
BUILD_TIMEOUT = 120.0
TASK_COUNT = 40
MIN_PUBLIC, MAX_PUBLIC = 2, 3
MIN_HIDDEN, MAX_HIDDEN = 5, 8
REF_MIN_LINES, REF_MAX_LINES = 60, 150
FAILURE_CLASSES = ("compile_error", "trap", "wrong_output", "timeout", "no_answer")
CASE_NAME = re.compile(r"^case-(\d+)\.in$")
BWRAP = None
RUSTC_PATH = None
PINNED_COMPILER: Path | None = None
COMPILER_SHA = "missing"
COMPILER_BYTES = 0


class Failure(Exception):
    """A corpus, build, or tooling failure. Reported, then exit 3."""


@dataclass
class Case:
    name: str
    stdin: bytes
    stdout: bytes


@dataclass
class Task:
    id: str
    difficulty: str
    constructs: list[str]
    brief: str
    public: list[Case]
    hidden: list[Case]
    ref_lines: dict[str, int]


@dataclass
class Settings:
    model: str
    thinking: str
    repairs: int
    timeout: float
    jobs: int
    trials: int
    keep: bool
    force: bool


def run(argv: list, cwd: Path, extra: dict | None = None, timeout: float = BUILD_TIMEOUT,
        stdin: bytes = b"") -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [str(a) for a in argv], cwd=str(cwd), env={**os.environ, **(extra or {})},
            input=stdin, capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, b"", b"timeout\n")
    except OSError as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")


def sha256(path: Path) -> str:
    if not path.exists():
        return "missing"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def sha256_full(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def text_of(data: bytes, limit: int = 800) -> str:
    body = data[:limit].decode("utf-8", "replace")
    if len(data) > limit:
        body += "\n[truncated]"
    return body


def read_preview(path: Path, limit: int = 800) -> str:
    """A bounded read of path formatted exactly like text_of."""
    with path.open("rb") as stream:
        return text_of(stream.read(limit + 1), limit)


def one_line(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}"


def median_spread(values: list[float], digits: int = 0) -> str:
    if not values:
        return "none"
    ordered = sorted(values)
    return (f"{one_line(statistics.median(ordered), digits)} "
            f"({one_line(ordered[0], digits)}..{one_line(ordered[-1], digits)})")


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * pct / 100.0
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    frac = pos - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac


def spread(values: list[float], digits: int) -> str:
    if not values:
        return "none"
    return (f"p25 {one_line(percentile(values, 25), digits)}, "
            f"p75 {one_line(percentile(values, 75), digits)}")


# ---------------------------------------------------------------- corpus

def load_prompt() -> str:
    if not PROMPT_PATH.exists():
        raise Failure(f"{PROMPT_PATH.relative_to(ROOT)} is missing")
    text = PROMPT_PATH.read_text(encoding="utf-8")
    for name in PLACEHOLDERS:
        count = text.count(name)
        if count != 1:
            raise Failure(f"prompt template has {count} copies of {name}, want 1")
    stripped = text
    for name in PLACEHOLDERS:
        stripped = stripped.replace(name, "")
    if re.search(r"\{\{[A-Z_]+\}\}", stripped):
        raise Failure("prompt template has a placeholder other than "
                      + ", ".join(name.strip("{}") for name in PLACEHOLDERS))
    return text


def render_prompt(template: str, task: Task, arm: str) -> str:
    prompt = template.replace("{{TASK}}", task.brief.rstrip("\n"))
    prompt = prompt.replace("{{LANG}}", LANG[arm])
    prompt = prompt.replace("{{DOCS}}", DOCS[arm])
    return prompt.replace("{{CHECK}}", CHECK)


def read_cases(directory: Path) -> list[Case]:
    if not directory.is_dir():
        raise Failure(f"missing {directory.relative_to(ROOT)}")
    inputs = sorted(directory.glob("case-*.in"))
    names = []
    for path in inputs:
        match = CASE_NAME.match(path.name)
        if not match:
            raise Failure(f"bad case name {path.relative_to(ROOT)}")
        names.append(int(match.group(1)))
    if sorted(names) != list(range(1, len(names) + 1)):
        raise Failure(f"case numbers are not 1..{len(names)} in {directory.relative_to(ROOT)}")
    cases = []
    for path in inputs:
        expect = path.with_suffix(".out")
        if not expect.exists():
            raise Failure(f"{path.relative_to(ROOT)} has no .out")
        cases.append(Case(path.stem, path.read_bytes(), expect.read_bytes()))
    for path in directory.glob("case-*.out"):
        if not path.with_suffix(".in").exists():
            raise Failure(f"{path.relative_to(ROOT)} has no .in")
    return cases


def load_task(directory: Path) -> Task:
    meta_path = directory / "meta.json"
    if not meta_path.exists():
        raise Failure(f"{directory.name}: no meta.json")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Failure(f"{directory.name}: meta.json is not JSON: {exc}")
    if meta.get("id") != directory.name:
        raise Failure(f"{directory.name}: meta.json id is {meta.get('id')!r}")
    if meta.get("difficulty") not in ("easy", "medium", "hard"):
        raise Failure(f"{directory.name}: difficulty is {meta.get('difficulty')!r}")
    constructs = meta.get("constructs")
    if not isinstance(constructs, list) or not constructs or not all(
            isinstance(c, str) and c for c in constructs):
        raise Failure(f"{directory.name}: constructs must be a non-empty list of strings")
    brief_path = directory / "task.md"
    if not brief_path.exists():
        raise Failure(f"{directory.name}: no task.md")
    public = read_cases(directory / "public")
    hidden = read_cases(directory / "hidden")
    if not MIN_PUBLIC <= len(public) <= MAX_PUBLIC:
        raise Failure(f"{directory.name}: {len(public)} public cases, want {MIN_PUBLIC}..{MAX_PUBLIC}")
    if not MIN_HIDDEN <= len(hidden) <= MAX_HIDDEN:
        raise Failure(f"{directory.name}: {len(hidden)} hidden cases, want {MIN_HIDDEN}..{MAX_HIDDEN}")
    if not all(c.stdout for c in public + hidden):
        raise Failure(f"{directory.name}: a case expects empty stdout")
    seen = {c.stdin for c in public}
    for case in hidden:
        if case.stdin in seen:
            raise Failure(f"{directory.name}: hidden {case.name} repeats a public input")
    refs = {}
    for arm in ARMS:
        path = directory / "ref" / SOURCE[arm]
        if not path.exists():
            raise Failure(f"{directory.name}: no ref/{SOURCE[arm]}")
        refs[arm] = len(path.read_text(encoding="utf-8").splitlines())
    return Task(directory.name, meta["difficulty"], constructs,
                brief_path.read_text(encoding="utf-8"), public, hidden, refs)


def load_corpus(only: list[str] | None = None) -> list[Task]:
    if not TASKS.is_dir():
        raise Failure(f"{TASKS.relative_to(ROOT)} is missing")
    dirs = sorted(path for path in TASKS.iterdir() if path.is_dir())
    problems = []
    if only:
        wanted = set(only)
        found = {path.name for path in dirs}
        for name in sorted(wanted - found):
            problems.append(f"{name}: no such task")
        dirs = [path for path in dirs if path.name in wanted]
    elif len(dirs) != TASK_COUNT:
        problems.append(f"eval/tasks holds {len(dirs)} tasks, want {TASK_COUNT}")
    tasks = []
    for directory in dirs:
        try:
            tasks.append(load_task(directory))
        except Failure as exc:
            problems.append(str(exc))
    if problems:
        raise Failure("\n".join(problems))
    return tasks


def check_sh() -> str:
    if not CHECK_PATH.exists():
        raise Failure(f"{CHECK_PATH.relative_to(ROOT)} is missing")
    return CHECK_PATH.read_text(encoding="utf-8")


def pin_compiler() -> tuple[str, int]:
    """Freeze the stage 0 compiler and return its hash and size.

    Every workspace gets this exact binary as ./boofhead, so a concurrent rebuild
    of the repository cannot change the treatment halfway through a run.
    """
    global PINNED_COMPILER, COMPILER_SHA, COMPILER_BYTES
    stage = ROOT / "build" / "boofhead-c"
    if not stage.exists():
        run([str(BOOFHEAD), "grammar"], ROOT, timeout=BUILD_TIMEOUT)
    if not stage.exists():
        raise Failure("build/boofhead-c is missing and the launcher did not build it")
    COMPILER_SHA = sha256_full(stage)
    COMPILER_BYTES = stage.stat().st_size
    holder = Path(tempfile.mkdtemp(prefix="g9-compiler-"))
    PINNED_COMPILER = holder / "boofhead"
    shutil.copyfile(stage, PINNED_COMPILER)
    PINNED_COMPILER.chmod(0o755)
    return COMPILER_SHA, COMPILER_BYTES


def find_bwrap() -> str:
    global BWRAP
    if BWRAP:
        return BWRAP
    found = shutil.which("bwrap")
    if not found or not Path(found).exists():
        raise Failure("bwrap not found; the solver sandbox needs bubblewrap")
    BWRAP = found
    return BWRAP


def sandbox_argv(where: Path, pi: str, settings: Settings, message: str) -> list:
    ws = str(where.resolve())
    home = Path.home()
    mise = str(home / ".local/share/mise")
    auth = home / ".pi/agent/auth.json"
    models = home / ".pi/agent/models.json"
    for path in (Path(mise), auth, models):
        if not path.exists():
            raise Failure(f"the sandbox needs {path}")
    return [
        find_bwrap(), "--unshare-all", "--share-net",
        "--ro-bind", "/usr", "/usr",
        "--ro-bind", "/bin", "/bin",
        "--ro-bind", "/lib", "/lib",
        "--ro-bind", "/lib64", "/lib64",
        "--ro-bind", "/etc", "/etc",
        "--ro-bind", "/run", "/run",
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--bind", ws, ws,
        "--ro-bind", mise, mise,
        "--ro-bind", str(home / ".cargo"), str(home / ".cargo"),
        "--ro-bind", str(home / ".rustup"), str(home / ".rustup"),
        "--tmpfs", "/opt", "--dir", "/opt/rust/bin",
        "--tmpfs", "/agent",
        "--ro-bind", str(auth), "/agent/auth.json",
        "--ro-bind", str(models), "/agent/models.json",
        "--tmpfs", str(home / ".pi"), "--dir", str(home / ".pi/agent/bin"),
        "--chdir", ws,
        "--setenv", "HOME", str(home),
        "--setenv", "PI_CODING_AGENT_DIR", "/agent",
        "--", pi,
        "--model", settings.model,
        "--thinking", settings.thinking,
        "--no-session", "--no-skills", "--no-mcp", "--no-context-files",
        "--mode", "json", "-p", message,
    ]


def write_workspace(task: Task, arm: str, where: Path) -> None:
    if where.exists():
        shutil.rmtree(where)
    (where / "public").mkdir(parents=True)
    (where / "scratch").mkdir()
    (where / "task.md").write_text(task.brief, encoding="utf-8")
    (where / SOURCE[arm]).write_text("", encoding="utf-8")
    if arm == "boofhead":
        compiler = PINNED_COMPILER or (ROOT / "build" / "boofhead-c")
        if not compiler.exists():
            raise Failure("no pinned compiler for the Boofhead workspace")
        shutil.copyfile(compiler, where / "boofhead")
        (where / "boofhead").chmod(0o755)
        if not MANUAL_PATH.exists():
            raise Failure(f"{MANUAL_PATH.relative_to(ROOT)} is missing; the Boofhead arm "
                          f"cannot be run without the language reference")
        shutil.copyfile(MANUAL_PATH, where / "manual.md")
    else:
        # Keep `rustc` a workspace-relative name, like ./boofhead, so no home
        # directory path appears in the solver's PATH or its commands.
        wrapper = where / "rustc"
        wrapper.write_text(f"#!/bin/sh\nexec {find_rustc()} \"$@\"\n", encoding="utf-8")
        wrapper.chmod(0o755)
    script = where / "check.sh"
    script.write_text(check_sh(), encoding="utf-8")
    script.chmod(0o755)
    for case in task.public:
        (where / "public" / f"{case.name}.in").write_bytes(case.stdin)
        (where / "public" / f"{case.name}.out").write_bytes(case.stdout)


def build_argv(arm: str, rustc: str) -> list:
    if arm == "boofhead":
        return ["./boofhead", "build", SOURCE["boofhead"], "--opt=2", "-o", "prog"]
    return [rustc, "-O", SOURCE["rust"], "-o", "prog"]


def build_env(where: Path, rustc_dir: str) -> dict:
    return {
        "BOOFHEAD_CACHE": str(where / ".boofhead-cache"),
        "PATH": (str(where) + os.pathsep + rustc_dir + os.pathsep
                 + os.environ.get("PATH", "")),
    }


def find_rustc() -> str:
    global RUSTC_PATH
    if RUSTC_PATH:
        return RUSTC_PATH
    # Keep the path as found. A rustup or mise shim decides what to run from
    # argv[0], so resolving the symlink to `rustup` breaks the driver.
    candidates = [str(Path.home() / ".local/share/mise/shims/rustc")]
    found = shutil.which("rustc")
    if found:
        candidates.append(found)
    candidates.extend(str(path) for path in (
        Path.home() / ".cargo/bin/rustc",
        Path("/usr/local/bin/rustc"), Path("/usr/bin/rustc")))
    for path in candidates:
        if not Path(path).exists():
            continue
        if run([path, "--version"], ROOT, timeout=30).returncode != 0:
            continue
        # A mise or rustup shim redirects through PATH, which would recurse
        # through the workspace wrapper. Use the real driver the shim picks.
        sysroot = run([path, "--print", "sysroot"], ROOT, timeout=30)
        if sysroot.returncode == 0:
            real = Path(sysroot.stdout.decode("utf-8", "replace").strip()) / "bin/rustc"
            if real.exists() and run([str(real), "--version"], ROOT, timeout=30).returncode == 0:
                RUSTC_PATH = str(real)
                return str(real)
        RUSTC_PATH = path
        return path
    raise Failure("rustc not found or not runnable; install it with `mise use -g rust@stable`")


def build(where: Path, arm: str, rustc: str) -> tuple[bool, str]:
    binary = where / "prog"
    if binary.exists():
        binary.unlink()
    result = run(build_argv(arm, rustc), where, build_env(where, str(Path(rustc).parent)),
                 BUILD_TIMEOUT)
    log = result.stdout + result.stderr
    return result.returncode == 0, text_of(log, 6000)


def score(where: Path, cases: list[Case]) -> tuple[int, str, list[dict]]:
    prog = where / "prog"
    passed = 0
    worst = "wrong_output"
    details = []
    for case in cases:
        try:
            result = subprocess.run([str(prog)], cwd=str(where), input=case.stdin,
                                    capture_output=True, timeout=CASE_TIMEOUT)
        except subprocess.TimeoutExpired:
            worst = "timeout"
            details.append({"case": case.name, "kind": "timeout"})
            continue
        kind = None
        if result.returncode != 0:
            if b"trap:" in result.stderr or b"panicked" in result.stderr or result.returncode == 101:
                kind = "trap"
                if worst != "timeout":
                    worst = "trap"
            else:
                kind = "exit"
        elif result.stdout != case.stdout:
            kind = "wrong_output"
        if kind is None:
            passed += 1
        else:
            details.append({"case": case.name, "kind": kind, "code": result.returncode,
                            "expected": text_of(case.stdout, 500),
                            "actual": text_of(result.stdout, 500),
                            "stderr": text_of(result.stderr, 300)})
    return passed, worst, details


def public_feedback(passed: int, total: int, details: list[dict]) -> str:
    lines = [f"public cases: {passed}/{total} passed"]
    for item in details:
        lines.append(f"case {item['case']}: {item['kind']} (exit {item.get('code')})")
        if item.get("expected") is not None:
            lines.append("expected:\n" + item["expected"])
            lines.append("actual:\n" + item["actual"])
        if item.get("stderr"):
            lines.append("stderr:\n" + item["stderr"])
    return "\n".join(lines)


# ---------------------------------------------------------------- reference check

def check_reference(task: Task, arm: str, root: Path, rustc: str,
                    keep: bool) -> tuple[list[str], list[str]]:
    where = root / f"{task.id}-{arm}"
    write_workspace(task, arm, where)
    shutil.copyfile(TASKS / task.id / "ref" / SOURCE[arm], where / SOURCE[arm])
    notes = [f"{task.id} {arm}: ref {task.ref_lines[arm]} lines"]
    problems = []
    if not REF_MIN_LINES <= task.ref_lines[arm] <= REF_MAX_LINES:
        problems.append(f"{task.id} {arm}: ref is {task.ref_lines[arm]} lines, "
                        f"want {REF_MIN_LINES}..{REF_MAX_LINES}")
    result = run(["./check.sh"], where, build_env(where, str(Path(rustc).parent)),
                 BUILD_TIMEOUT * 2)
    out = result.stdout.decode("utf-8", "replace")
    match = re.search(r"(\d+)/(\d+) public cases passed", out)
    if result.returncode != 0 or not match:
        problems.append(f"{task.id} {arm}: check.sh failed (exit {result.returncode})\n"
                        + text_of(result.stdout + result.stderr, 2000))
    elif int(match.group(1)) != len(task.public):
        problems.append(f"{task.id} {arm}: check.sh passed {match.group(1)} of {len(task.public)}")
    else:
        notes.append(f"  public {match.group(1)}/{match.group(2)}")
    if problems:
        return notes, problems
    passed, worst, details = score(where, task.hidden)
    if passed != len(task.hidden):
        problems.append(f"{task.id} {arm}: hidden {passed}/{len(task.hidden)} ({worst})\n"
                        + "\n".join(f"  {d['case']}: {d['kind']} expected {d.get('expected','')!r} "
                                    f"actual {d.get('actual','')!r}" for d in details[:3]))
    else:
        notes.append(f"  hidden {passed}/{len(task.hidden)}")
    if not keep:
        shutil.rmtree(where, ignore_errors=True)
    return notes, problems


def validate(tasks: list[Task], jobs: int, keep: bool, verify: bool) -> int:
    rustc = find_rustc()
    root = Path(tempfile.mkdtemp(prefix="g9-verify-" if verify else "g9-dry-"))
    started = time.monotonic()
    notes: list[str] = []
    problems: list[str] = []
    try:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(check_reference, task, arm, root, rustc, keep): (task, arm)
                       for task in tasks for arm in ARMS}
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
    counts = {d: sum(1 for t in tasks if t.difficulty == d) for d in ("easy", "medium", "hard")}
    public = sum(len(t.public) for t in tasks)
    hidden = sum(len(t.hidden) for t in tasks)
    for line in sorted(notes):
        print(line)
    if problems:
        for line in sorted(problems):
            print(f"FAIL {line}")
        print(f"corpus: {len(problems)} problem(s) across {len(tasks)} tasks")
        return 1
    print(f"corpus: {len(tasks)} tasks ({counts['easy']} easy, {counts['medium']} medium, "
          f"{counts['hard']} hard), {public} public and {hidden} hidden cases")
    print(f"references: {len(tasks) * 2} build, every public and hidden case passes")
    print(f"compiler: ./boofhead sha256:{COMPILER_SHA} ({COMPILER_BYTES} bytes)")
    print(f"time: {one_line(time.monotonic() - started)}s")
    return 0


# ---------------------------------------------------------------- solver run

def parse_usage(path: Path) -> dict:
    usage = {"input": 0, "output": 0, "cache_read": 0, "reasoning": 0, "events": 0}
    if not path.exists():
        return usage
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") != "message_end":
                continue
            message = event.get("message") or {}
            if message.get("role") != "assistant":
                continue
            counts = message.get("usage") or {}
            usage["input"] += int(counts.get("input") or 0)
            usage["output"] += int(counts.get("output") or 0)
            usage["cache_read"] += int(counts.get("cacheRead") or 0)
            usage["reasoning"] += int(counts.get("reasoning") or 0)
            usage["events"] += 1
    return usage


ABS_PATH = re.compile(r"(/[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*)")


def audit_calls(path: Path, where: Path) -> list[str]:
    """Absolute paths outside the workspace named by a tool call.

    The prompt forbids leaving the directory. This records the violation
    instead of silently trusting the model, so a full run can report it.
    """
    notes: list[str] = []
    if not path.exists():
        return notes
    root = str(where.resolve())
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") != "tool_execution_start":
                continue
            args = event.get("args") or {}
            text = str(args.get("command") or args.get("path") or "")
            for token in ABS_PATH.findall(text):
                if token.startswith(root) or token.startswith(("/dev/", "/proc/", "/sys/")):
                    continue
                if token.startswith("/agent/auth.json"):
                    notes.append(token)
                elif token.startswith(("/home/", "/tmp/", "/root/", "/opt/")):
                    notes.append(token)
    return sorted(set(notes))[:5]


def unmounted_paths(where: Path, notes: list[str]) -> list[str]:
    home = Path.home()
    visible = (str(where.resolve()), "/tmp", "/usr", "/bin", "/lib", "/lib64",
               "/etc", "/run", "/proc", "/dev", "/sys", "/agent", "/opt",
               str(home / ".local/share/mise"), str(home / ".cargo"),
               str(home / ".rustup"), str(home / ".pi"))
    return [note for note in notes if not note.startswith(visible)]


def invoke(message: str, where: Path, settings: Settings, pi: str, rustc: str,
           number: int) -> dict:
    prompt_path = where / "solver"
    prompt_path.mkdir(exist_ok=True)
    out_path = prompt_path / f"attempt-{number}.json"
    err_path = prompt_path / f"attempt-{number}.err"
    argv = sandbox_argv(where, pi, settings, message)
    env = {**os.environ, **build_env(where, str(Path(rustc).parent))}
    started = time.monotonic()
    timed_out = False
    with out_path.open("wb") as out, err_path.open("wb") as err:
        try:
            proc = subprocess.Popen(argv, cwd=str(where), env=env, stdout=out,
                                    stderr=err, start_new_session=True)
        except OSError as exc:
            raise Failure(f"cannot run {pi}: {exc}")
        try:
            proc.communicate(timeout=settings.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.wait()
    seconds = time.monotonic() - started
    usage = parse_usage(out_path)
    outside = audit_calls(out_path, where)
    unmounted = unmounted_paths(where, outside)
    return {
        "seconds": seconds,
        "timed_out": timed_out,
        "exit": None if timed_out else proc.returncode,
        "usage": usage,
        "json": str(out_path.relative_to(where)),
        "outside": outside,
        "unmounted": unmounted,
        "stderr": read_preview(err_path, 2000) if err_path.exists() else "",
    }


def attempt_class(source: Path, result: dict, build_ok: bool, details: list[dict],
                  hidden: bool) -> tuple[str | None, str]:
    """The failure class and the feedback the next repair gets."""
    if result["timed_out"]:
        return "timeout", (f"The previous attempt did not finish within "
                           f"{int(result['seconds'])} seconds.")
    if not source.exists() or source.stat().st_size == 0:
        return "no_answer", "No source file was written."
    if not build_ok:
        return "compile_error", ""
    kinds = [item["kind"] for item in details]
    if "timeout" in kinds:
        return "timeout", ""
    if "trap" in kinds:
        return "trap", ""
    return "wrong_output", ""


def run_one(task: Task, arm: str, trial: int, settings: Settings, root: Path,
            template: str, pi: str, rustc: str) -> dict:
    where = root / f"{task.id}-{arm}-t{trial}"
    write_workspace(task, arm, where)
    prompt = render_prompt(template, task, arm)
    source = where / SOURCE[arm]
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
                       "\n\nFix the program in place. The public cases in `public/` are "
                       "the only feedback you get.\n")
            kind = "repair"
        result = invoke(message, where, settings, pi, rustc, number)
        built = False
        public_passed = 0
        hidden_passed: int | None = None
        details: list[dict] = []
        failure = None
        if result["timed_out"]:
            failure, feedback = attempt_class(source, result, False, [], False)
        elif not source.exists() or source.stat().st_size == 0:
            failure, feedback = attempt_class(source, result, False, [], False)
        else:
            built, log = build(where, arm, rustc)
            if not built:
                failure = "compile_error"
                feedback = ("Build failed. The compiler said:\n```\n" + log +
                            "\n```\n")
            else:
                public_passed, worst, details = score(where, task.public)
                if public_passed != len(task.public):
                    failure, _ = attempt_class(source, result, True, details, False)
                    failure = failure or "wrong_output"
                    feedback = ("Build succeeded. " + public_feedback(
                        public_passed, len(task.public), details) +
                        "\nThe expected outputs are in `public/`.\n")
                else:
                    hidden_passed, worst, hidden_details = score(where, task.hidden)
                    if hidden_passed == len(task.hidden):
                        solved = True
                        if number == 0:
                            first_hidden = True
                    else:
                        failure = "trap" if worst == "trap" else (
                            "timeout" if worst == "timeout" else "wrong_output")
                    public_passed = len(task.public)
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
            "failure_class": failure,
            "outside": result.get("outside", []),
            "unmounted": result.get("unmounted", []),
            "exit": result["exit"],
        })
        if solved or public_passed == len(task.public):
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
        "failure_class": None if solved else last["failure_class"],
        "outside_calls": sorted({note for a in attempts for note in a.get("outside", [])}),
        "unmounted_paths": sorted({note for a in attempts for note in a.get("unmounted", [])}),
        "attempts": attempts,
    }
    if not settings.keep:
        shutil.rmtree(root, ignore_errors=True)
    return run


# ---------------------------------------------------------------- aggregate

def aggregate(runs: list[dict], arms: tuple[str, ...]) -> dict:
    table = {}
    for arm in arms:
        arm_runs = [r for r in runs if r["arm"] == arm]
        solved = [r for r in arm_runs if r["solved_after_repairs"]]
        first = [r for r in arm_runs if r["first_attempt_hidden_pass"]]
        tokens = [float(r["input_tokens"] + r["output_tokens"]) for r in solved]
        seconds = [float(r["seconds"]) for r in solved]
        repairs = [float(r["repairs_used"]) for r in solved]
        table[arm] = {
            "runs": len(arm_runs),
            "first_attempt_passes": len(first),
            "first_attempt_rate": len(first) / len(arm_runs) if arm_runs else None,
            "solved": len(solved),
            "solved_rate": len(solved) / len(arm_runs) if arm_runs else None,
            "mean_repairs_to_green": statistics.mean(repairs) if repairs else None,
            "tokens_per_solved": tokens,
            "seconds_per_solved": seconds,
            "total_input_tokens": sum(r["input_tokens"] for r in arm_runs),
            "total_output_tokens": sum(r["output_tokens"] for r in arm_runs),
            "total_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in arm_runs),
            "total_seconds": sum(r["seconds"] for r in arm_runs),
            "total_wall_seconds": sum(r["wall_seconds"] for r in arm_runs),
            "attempts": sum(len(r["attempts"]) for r in arm_runs),
            "attempt_classes": {name: sum(1 for r in arm_runs for a in r["attempts"]
                                          if (a["failure_class"] or "solved") == name)
                                for name in FAILURE_CLASSES + ("solved",)},
        }
    return table


def failure_table(runs: list[dict], arms: tuple[str, ...]) -> dict:
    table = {arm: {name: 0 for name in FAILURE_CLASSES + ("solved",)} for arm in arms}
    for run in runs:
        key = "solved" if run["solved_after_repairs"] else run["failure_class"]
        if key not in table[run["arm"]]:
            key = "no_answer"
        table[run["arm"]][key] += 1
    return table


def report(title: str, tasks: list[Task], runs: list[dict], settings: Settings,
           wall: float, pi: str, rustc: str, template: str, full: bool,
           task_note: str) -> str:
    lines = [title]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    counts = {d: sum(1 for t in tasks if t.difficulty == d) for d in ("easy", "medium", "hard")}
    public = sum(len(t.public) for t in tasks)
    hidden = sum(len(t.hidden) for t in tasks)
    arms = tuple(sorted({r["arm"] for r in runs})) if runs else ARMS
    stats = aggregate(runs, arms)
    failures = failure_table(runs, arms)
    lines.append(f"recorded: {now}")
    lines.append(f"corpus: {len(tasks)} tasks ({counts['easy']} easy, {counts['medium']} "
                 f"medium, {counts['hard']} hard), {public} public and {hidden} hidden cases")
    lines.append(f"task set: {task_note}")
    lines.append(f"model: {settings.model}, thinking {settings.thinking}")
    lines.append(f"pi: {pi_version(pi)}  rustc: {rustc_version(rustc)}  python: "
                 f"{platform.python_version()}")
    lines.append(f"boofhead: {sha256(ROOT / 'boofhead')} launcher, workspace ./boofhead "
                 f"sha256:{COMPILER_SHA} ({COMPILER_BYTES} bytes)")
    lines.append("sandbox: bwrap --unshare-all --share-net; the repository and ~/.pi are "
                 "not mounted")
    lines.append(f"check: {CHECK} ({sha256(CHECK_PATH)}), prompt {sha256(PROMPT_PATH)}, "
                 f"manual {sha256(MANUAL_PATH)}")
    lines.append(f"run: {len(tasks)} tasks x {len(arms)} arms x {settings.trials} trial(s), "
                 f"repairs {settings.repairs}, timeout {int(settings.timeout)}s, jobs {settings.jobs}")
    outside_total = sum(len(r.get("outside_calls", [])) for r in runs)
    unmounted = sorted({p for r in runs for p in r.get("unmounted_paths", [])})
    if unmounted:
        lines.append(f"outside paths named: {outside_total} (unmounted: {len(unmounted)})")
        lines.append("unmounted paths named: " + ", ".join(unmounted[:8]))
    else:
        lines.append(f"outside paths named: {outside_total} "
                     f"(all visible: toolchain and scratch)")
        lines.append("unmounted paths named: 0")
    lines.append("")
    lines.append("arm results")
    for arm in arms:
        item = stats[arm]
        runs_word = "run" if item["runs"] == 1 else "runs"
        lines.append(f"  {arm}: {item['runs']} {runs_word}")
        if item["runs"]:
            lines.append(f"    first attempt hidden pass: {item['first_attempt_passes']}/"
                         f"{item['runs']} ({100.0 * item['first_attempt_rate']:.1f}%)")
            lines.append(f"    solved after {settings.repairs} repair(s): {item['solved']}/"
                         f"{item['runs']} ({100.0 * item['solved_rate']:.1f}%)")
            green = item["mean_repairs_to_green"]
            lines.append("    mean repairs to green on solved: "
                         + ("none" if green is None else one_line(green, 2)))
            lines.append(f"    tokens per solved task: {median_spread(item['tokens_per_solved'])} "
                         f"[{spread(item['tokens_per_solved'], 0)}]")
            lines.append(f"    seconds per solved task: "
                         f"{median_spread(item['seconds_per_solved'])} "
                         f"[{spread(item['seconds_per_solved'], 1)}]")
            lines.append(f"    totals: {item['total_tokens']} tokens "
                         f"({item['total_input_tokens']} in, {item['total_output_tokens']} out), "
                         f"{one_line(item['total_seconds'])}s model, "
                         f"{one_line(item['total_wall_seconds'])}s run wall, "
                         f"{item['attempts']} attempts")
    lines.append("")
    lines.append("failure classes")
    header = "  arm    " + "".join(f"{name:<14}" for name in FAILURE_CLASSES + ("solved",))
    lines.append(header.rstrip())
    for arm in arms:
        row = f"  {arm:<7}" + "".join(f"{failures[arm][name]:<14}" for name in
                                      FAILURE_CLASSES + ("solved",))
        lines.append(row.rstrip())
    lines.append("")
    lines.append("attempt classes (every attempt, including repaired ones)")
    lines.append("  arm    " + "".join(f"{name:<14}" for name in
                                      FAILURE_CLASSES + ("solved",)).rstrip())
    for arm in arms:
        row = f"  {arm:<7}" + "".join(f"{stats[arm]['attempt_classes'][name]:<14}" for name in
                                      FAILURE_CLASSES + ("solved",))
        lines.append(row.rstrip())
    lines.append("")
    lines.append("per run")
    lines.append("  task                         arm    trial first solved repairs    in    out "
                 "seconds wall outside unm class")
    for item in sorted(runs, key=lambda r: (r["arm"], r["task"], r["trial"])):
        lines.append(
            f"  {item['task']:<28} {item['arm']:<6} {item['trial']:>5} "
            f"{str(item['first_attempt_hidden_pass'])[0]:>5} "
            f"{str(item['solved_after_repairs'])[0]:>6} {item['repairs_used']:>7} "
            f"{item['input_tokens']:>6} {item['output_tokens']:>6} "
            f"{one_line(item['seconds']):>9} {one_line(item['wall_seconds']):>4} "
            f"{len(item.get('outside_calls', [])):>7} "
            f"{len(item.get('unmounted_paths', [])):>3} {item['failure_class'] or '-'}")
    lines.append("")
    lines.append("commands")
    lines.append("  solver: " + solver_command(settings, pi, template))
    lines.append("  boofhead:  " + " ".join(map(str, build_argv("boofhead", rustc))))
    lines.append("  rust:   " + public_path(" ".join(map(str, build_argv("rust", rustc)))))
    lines.append(f"  check:  {CHECK} (public cases only)")
    lines.append("")
    if runs:
        model_seconds = sum(r["seconds"] for r in runs)
        run_wall = sum(r["wall_seconds"] for r in runs)
        share = 100.0 * model_seconds / run_wall if run_wall else 0.0
        parallel = run_wall / wall if wall else 0.0
        lines.append(f"wall: {one_line(wall)}s, summed run wall {one_line(run_wall)}s, "
                     f"model calls {one_line(model_seconds)}s "
                     f"({one_line(share)}% of run wall), parallelism {one_line(parallel, 2)}x")
        lines.append(limiter(stats, arms, share, settings))
    verdict = "corpus validated, no model calls" if not runs else (
        "full run recorded" if full else
        f"PILOT only ({len(tasks)} tasks, {settings.trials} trial(s)); not a G9 result")
    lines.append(f"verdict: {verdict}")
    return "\n".join(lines) + "\n"


def limiter(stats: dict, arms: tuple[str, ...], share: float, settings: Settings) -> str:
    if len(arms) < 2:
        return "limiter: one arm; no comparison"
    left, right = arms[0], arms[1]
    def per_solved(arm: str) -> float:
        values = stats[arm]["tokens_per_solved"]
        return statistics.median(values) if values else 0.0
    a, b = per_solved(left), per_solved(right)
    if a and b:
        ratio = max(a, b) / min(a, b)
        heavier = left if a > b else right
        cheaper = right if heavier == left else left
        token_note = (f"{heavier} costs {one_line(ratio, 2)}x {cheaper}'s tokens per "
                      f"solved task ({int(max(a, b))} against {int(min(a, b))})")
    else:
        token_note = "tokens per solved task are not comparable yet"
    if share >= 80.0:
        where = f"the model, {one_line(share)}% of wall in pi calls"
    elif share >= 50.0:
        where = f"shared between the model ({one_line(share)}% of wall) and harness overhead"
    else:
        where = f"harness overhead ({100.0 - share:.1f}% of wall); model calls are not the bound"
    attempts = sum(stats[arm]["attempts"] for arm in arms)
    runs = sum(stats[arm]["runs"] for arm in arms)
    timeouts = sum(stats[arm]["attempt_classes"]["timeout"] for arm in arms)
    timeout_note = ""
    if timeouts:
        timeout_note = (f"; {timeouts} attempt(s) hit the {int(settings.timeout)}s "
                        f"per-call cap")
    return (f"limiter: {where}{timeout_note}; {token_note}; "
            f"{one_line(attempts / runs, 2) if runs else '0'} attempts per run")


def pi_version(pi: str) -> str:
    result = run([pi, "--version"], ROOT, timeout=30)
    return (result.stdout or result.stderr).decode("utf-8", "replace").strip()[:80] or "unknown"


def rustc_version(rustc: str) -> str:
    result = run([rustc, "--version"], ROOT, timeout=30)
    return result.stdout.decode("utf-8", "replace").strip()[:80] or "unknown"


def solver_command(settings: Settings, pi: str, template: str) -> str:
    digest = hashlib.sha256(template.encode("utf-8")).hexdigest()[:16]
    home = Path.home()
    prefix = (f"{find_bwrap()} --unshare-all --share-net "
              f"--ro-bind /usr /usr --ro-bind /bin /bin --ro-bind /lib /lib "
              f"--ro-bind /lib64 /lib64 --ro-bind /etc /etc --ro-bind /run /run "
              f"--proc /proc --dev /dev --tmpfs /tmp --bind <workspace> <workspace> "
              f"--ro-bind {home}/.local/share/mise {home}/.local/share/mise "
              f"--ro-bind {home}/.cargo {home}/.cargo "
              f"--ro-bind {home}/.rustup {home}/.rustup "
              f"--tmpfs /opt --dir /opt/rust/bin "
              f"--tmpfs /agent --ro-bind {home}/.pi/agent/auth.json /agent/auth.json "
              f"--ro-bind {home}/.pi/agent/models.json /agent/models.json "
              f"--tmpfs {home}/.pi --dir {home}/.pi/agent/bin "
              f"--chdir <workspace> --setenv HOME {home} "
              f"--setenv PI_CODING_AGENT_DIR /agent -- ")
    shown_command = (f"{prefix}{pi} --model {settings.model} --thinking {settings.thinking} "
                     f"--no-session --no-skills --no-mcp --no-context-files --mode json -p "
                     f"<rendered eval/prompt.txt sha256:{digest}>")
    return public_path(shown_command)


def public_path(text: str) -> str:
    home = str(Path.home())
    if text == home:
        return "$HOME"
    if text.startswith(home + os.sep):
        return "$HOME" + text[len(home):]
    return text


# ---------------------------------------------------------------- main

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="g9.py", description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="validate the corpus and references, no model calls")
    parser.add_argument("--verify", action="store_true",
                        help="like --dry-run, keep the build logs")
    parser.add_argument("--pilot", type=int, metavar="N",
                        help="run N tasks, both arms, one trial")
    parser.add_argument("--tasks", metavar="IDS",
                        help="comma separated task ids for authoring and subsets")
    parser.add_argument("--jobs", type=int, default=6, help="parallel runs (default 6)")
    parser.add_argument("--trials", type=int, default=3, help="trials per task and arm")
    parser.add_argument("--repairs", type=int, default=5, help="repairs per run (default 5)")
    parser.add_argument("--timeout", type=float, default=600.0,
                        help="seconds for one solver call (default 600); the cap must be "
                             "out of reach, or a killed attempt measures the wall "
                             "instead of the language (ROADMAP M8)")
    parser.add_argument("--model", default="opencode-go/deepseek-v4.1-flash")
    parser.add_argument("--thinking", default="high")
    parser.add_argument("--record", dest="record", action="store_true", default=True,
                        help="write the gate record (default on)")
    parser.add_argument("--record-file", metavar="PATH",
                        help="write the results here instead of the gate's own file, "
                             "and name the record after it")
    parser.add_argument("--no-record", dest="record", action="store_false")
    parser.add_argument("--force", action="store_true", help="rerun results already recorded")
    parser.add_argument("--keep", action="store_true", help="keep the workspaces")
    return parser.parse_args(argv)


def select_pilot(tasks: list[Task], count: int) -> list[Task]:
    if count <= 0 or count > len(tasks):
        raise Failure(f"--pilot {count}: want 1..{len(tasks)}")
    return [tasks[(i * len(tasks)) // count] for i in range(count)]


def load_results(path: Path) -> tuple[dict, dict]:
    if not path.exists():
        return {}, {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Failure(f"{path.relative_to(ROOT)} is not JSON: {exc}")
    if isinstance(raw, dict):
        runs = raw.get("runs", [])
        meta = raw.get("meta", {})
    else:
        runs, meta = raw, {}
    return {f"{r['task']}|{r['arm']}|{r['trial']}": r for r in runs if "task" in r}, meta


def result_key(run: dict) -> str:
    return f"{run['task']}|{run['arm']}|{run['trial']}"


def main(argv: list[str]) -> int:
    opts = parse_args(argv)
    try:
        tasks = load_corpus([t.strip() for t in opts.tasks.split(",")] if opts.tasks else None)
        template = load_prompt()
        check_sh()
        rustc = find_rustc()
        pin_compiler()
    except Failure as exc:
        sys.stderr.write(f"g9: {exc}\n")
        return 3

    if opts.dry_run or opts.verify:
        if opts.pilot:
            sys.stderr.write("g9: --pilot and --dry-run are separate modes\n")
            return 3
        return validate(tasks, opts.jobs, opts.verify, opts.verify)

    if opts.pilot:
        tasks = select_pilot(tasks, opts.pilot)
        trials = 1
        note = f"pilot, {len(tasks)} tasks chosen evenly from the corpus"
    else:
        trials = opts.trials
        note = "all tasks" if not opts.tasks else "subset"
    settings = Settings(opts.model, opts.thinking, opts.repairs, opts.timeout,
                        opts.jobs, trials, opts.keep, opts.force)
    full = len(tasks) == TASK_COUNT and trials >= 3 and all(arm in ARMS for arm in ARMS)
    if opts.record_file:
        results_path = Path(opts.record_file).resolve()
        name = results_path.stem.replace("g9-results-", "").replace("g9-results", "")
        gate_path = results_path.with_name("G9-" + (name.upper() or "PRIMED") + ".txt")
        full = False
    else:
        gate_path = FULL_GATE if full else PILOT_GATE
        results_path = FULL_RESULTS if full else PILOT_RESULTS
    title = "G9 authoring evaluation" if full else "G9 authoring evaluation (PILOT)"
    if opts.pilot:
        title = f"G9 authoring evaluation (PILOT {len(tasks)})"

    pi = shutil.which("pi")
    if not pi:
        sys.stderr.write("g9: pi not found on PATH\n")
        return 3

    existing: dict = {}
    if not opts.force:
        existing, meta = load_results(results_path)
        if meta and meta.get("compiler_sha") not in (None, COMPILER_SHA):
            raise Failure(f"{results_path.relative_to(ROOT)} was recorded with compiler "
                          f"{meta.get('compiler_sha')}; the pinned compiler is {COMPILER_SHA}. "
                          f"Pass --force to replace it")
        if meta and any(meta.get(key) != value for key, value in (
                ("model", settings.model), ("thinking", settings.thinking),
                ("repairs", settings.repairs), ("timeout", settings.timeout),
                ("manual_sha", sha256(MANUAL_PATH)))):
            raise Failure(f"{results_path.relative_to(ROOT)} was recorded with "
                          f"different settings; pass --force to replace it")
    selected = {task.id for task in tasks}
    jobs = []
    for task in tasks:
        for arm in ARMS:
            for trial in range(1, trials + 1):
                run = {"task": task.id, "arm": arm, "trial": trial}
                if result_key(run) in existing:
                    continue
                jobs.append(run)
    if not jobs:
        print(f"nothing to do: {len(existing)} result(s) in {results_path.relative_to(ROOT)}")
    print(f"g9: {len(jobs)} run(s), {settings.jobs} job(s) in parallel, "
          f"model {settings.model} thinking {settings.thinking}")

    started = time.monotonic()
    completed = dict(existing)
    failed = False
    with ThreadPoolExecutor(max_workers=settings.jobs) as pool:
        futures = {
            pool.submit(run_one, next(t for t in tasks if t.id == job["task"]),
                        job["arm"], job["trial"], settings, Path(tempfile.mkdtemp(
                            prefix=f"g9-run-{job['task']}-{job['arm']}-{job['trial']}-")),
                        template, pi, rustc): job
            for job in jobs
        }
        for future in as_completed(futures):
            job = futures[future]
            try:
                run = future.result()
            except Failure as exc:
                sys.stderr.write(f"g9: {job['task']} {job['arm']} trial {job['trial']}: {exc}\n")
                failed = True
                continue
            completed[result_key(run)] = run
            if opts.record:
                write_results(results_path, completed, settings, len(tasks), trials)
            state = "solved" if run["solved_after_repairs"] else (run["failure_class"] or "?")
            print(f"  {run['task']:<28} {run['arm']:<6} t{run['trial']} "
                  f"{run['repairs_used']} repair(s) {run['seconds']:6.1f}s "
                  f"{run['input_tokens']:>6}+{run['output_tokens']:<5} {state}")
    wall = time.monotonic() - started

    runs = sorted((r for r in completed.values()
                   if r["task"] in selected and r["trial"] <= trials),
                  key=lambda r: (r["arm"], r["task"], r["trial"]))
    if failed:
        sys.stderr.write("g9: a run failed at the harness level; no record written\n")
        return 3
    if opts.record:
        write_results(results_path, completed, settings, len(tasks), trials)
        record = report(title, tasks, runs, settings, wall, pi, rustc, template, full, note)
        gate_path.write_text(record, encoding="utf-8")
        print(f"recorded {results_path.relative_to(ROOT)} and {gate_path.relative_to(ROOT)}")
    print(report(title, tasks, runs, settings, wall, pi, rustc, template, full, note))

    if not runs:
        return 0
    if full:
        solved = sum(1 for r in runs if r["solved_after_repairs"])
        return 0 if solved == len(runs) else 1
    return 0


def write_results(path: Path, runs: dict, settings: Settings, task_count: int,
                  trials: int) -> None:
    payload = {
        "meta": {
            "model": settings.model,
            "thinking": settings.thinking,
            "repairs": settings.repairs,
            "timeout": settings.timeout,
            "trials": trials,
            "tasks": task_count,
            "compiler_sha": COMPILER_SHA,
            "compiler_bytes": COMPILER_BYTES,
            "manual_sha": sha256(MANUAL_PATH),
            "sandbox": "bwrap",
            "written": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "runs": sorted(runs.values(), key=lambda r: (r["arm"], r["task"], r["trial"])),
    }
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    tmp.replace(path)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
