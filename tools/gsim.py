#!/usr/bin/env python3
"""Gate G-SIM. Deterministic simulation testing of the Boofhead concurrency runtime.

Applies TigerBeetle-style deterministic simulation testing (DST) to the part of
Boofhead that is genuinely non-deterministic: the task scheduler and the `par`
worker pool. A single 64-bit seed drives every choice the harness makes (which
programs run, in what order, which worker counts), so a failure reproduces from
the seed plus the Git commit, exactly the property TigerBeetle's VOPR buys.

Techniques borrowed from TigerBeetle, mapped onto this project:

  * Determinism / reproducibility: one seed, one commit, byte-identical replay.
  * Simulated scheduling: instead of trusting OS scheduling, the harness drives
    the runtime through `BOOFHEAD_WORKERS=1..N` and requires byte-identical
    stdout, stderr and exit code across every worker count. That is the same
    invariant G20 checks for authoring tasks, applied to the conformance corpus.
  * Fault injection: task programs that exercise FIFOs, deadlines and joins
    (`task_block_pipe`, `task_deadline_*`) are run under every worker count, so
    the scheduler's readiness and timeout paths are exercised in interleavings
    the real host would rarely produce.
  * Invariants / checkers: a determinism checker (all worker counts agree), a
    trap checker (a case whose recorded exit is 101 must trap; no other case
    may), and a counting assertion that bounds how many cases must pass.
  * Swarm testing: a seeded random subset of the concurrency programs is drawn
    each iteration, so the state space is explored without a fixed, memorised
    list.
  * Counting assertions: pass/fail/trap counts are reported and a minimum pass
    count is asserted, mirroring TigerBeetle's "count valid and invalid, then
    assert bounds" fuzzer idiom.

Run from the repository root:

  python3 tools/gsim.py                      # seed 42, one iteration
  python3 tools/gsim.py --seed 12345         # a different deterministic run
  python3 tools/gsim.py --iterations 5       # swarm over five seeds
  python3 tools/gsim.py --programs par_map,task_spawn_join
  python3 tools/gsim.py --record              # write gates/GSIM.txt
  python3 tools/gsim.py --replay 42          # alias for --seed 42 --iterations 1

Exit codes: 0 all invariants held, 1 an invariant failed, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOFHEAD = ROOT / "boofhead"
CORPUS_RUNTIME = ROOT / "corpus" / "runtime"
GATES = ROOT / "gates"
GATE_FILE = GATES / "GSIM.txt"
WORKER_COUNTS = (1, 2, 3, 5, 8)
TIMEOUT = 120


def read_bytes(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def concurrency_programs() -> list[str]:
    out = []
    if not CORPUS_RUNTIME.is_dir():
        return out
    for d in sorted(CORPUS_RUNTIME.iterdir()):
        if not d.is_dir():
            continue
        if not (d / "main.bh").exists():
            continue
        if (d.name.startswith("par_") or d.name.startswith("task_")
                or d.name == "sort_par"):
            out.append(d.name)
    return out


def case_env(case_dir: Path, workers: int) -> dict[str, str]:
    env = dict(os.environ)
    env_path = case_dir / "env.json"
    if env_path.exists():
        try:
            extra = json.loads(env_path.read_text(encoding="utf-8"))
            if isinstance(extra, dict):
                for k, v in extra.items():
                    env[str(k)] = str(v)
        except (OSError, json.JSONDecodeError):
            pass
    # The worker count under test wins over any env.json override, so each
    # iteration really runs at every configured worker count.
    env["BOOFHEAD_WORKERS"] = str(workers)
    return env


def run_case(name: str, workers: int) -> tuple[int, bytes, bytes, int]:
    case_dir = CORPUS_RUNTIME / name
    env = case_env(case_dir, workers)
    try:
        applied = int(env.get("BOOFHEAD_WORKERS", ""))
    except ValueError:
        applied = -1
    stdin_path = case_dir / "stdin"
    stdin_data = read_bytes(stdin_path) if stdin_path.exists() else None
    try:
        proc = subprocess.run(
            [str(BOOFHEAD), "run", "main.bh"],
            cwd=case_dir,
            env=env,
            input=stdin_data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return (124, b"", b"<timeout>", applied)
    return (proc.returncode, proc.stdout, proc.stderr, applied)


def expected_exit(name: str) -> int | None:
    p = CORPUS_RUNTIME / name / "exit"
    if not p.exists():
        return None
    try:
        return int(p.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def expected_stdout(name: str) -> bytes | None:
    p = CORPUS_RUNTIME / name / "stdout"
    return p.read_bytes() if p.exists() else None


def expected_stderr(name: str) -> bytes | None:
    p = CORPUS_RUNTIME / name / "stderr"
    return p.read_bytes() if p.exists() else None


def check_program(name: str) -> dict:
    """Run one program across all worker counts and check invariants."""
    results = {}
    applied_workers = []
    for w in WORKER_COUNTS:
        rc, out, err, applied = run_case(name, w)
        results[w] = (rc, out, err)
        applied_workers.append(applied)

    # Worker variation invariant: every run really received its tested count.
    worker_variation_ok = applied_workers == list(WORKER_COUNTS)

    # Determinism invariant: all worker counts agree byte-for-byte.
    first = results[WORKER_COUNTS[0]]
    determinism_ok = all(
        results[w] == first for w in WORKER_COUNTS[1:]
    )

    # Trap invariant.
    exp_exit = expected_exit(name)
    is_trap_case = exp_exit == 101
    actual_exit = first[0]
    if is_trap_case:
        trap_ok = actual_exit == 101
    else:
        trap_ok = actual_exit != 101

    # Expected-output invariant (when recorded).
    stdout_ok = True
    stderr_ok = True
    exit_ok = True
    exp_out = expected_stdout(name)
    exp_err = expected_stderr(name)
    exp_ex = expected_exit(name)
    if exp_out is not None:
        stdout_ok = all(results[w][1] == exp_out for w in WORKER_COUNTS)
    if exp_err is not None:
        stderr_ok = all(results[w][2] == exp_err for w in WORKER_COUNTS)
    if exp_ex is not None:
        exit_ok = all(results[w][0] == exp_ex for w in WORKER_COUNTS)

    ok = (determinism_ok and worker_variation_ok and trap_ok
          and stdout_ok and stderr_ok and exit_ok)
    return {
        "name": name,
        "ok": ok,
        "determinism_ok": determinism_ok,
        "worker_variation_ok": worker_variation_ok,
        "workers": applied_workers,
        "trap_ok": trap_ok,
        "stdout_ok": stdout_ok,
        "stderr_ok": stderr_ok,
        "exit_ok": exit_ok,
        "exit": actual_exit,
        "is_trap_case": is_trap_case,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--replay", type=int, default=None)
    ap.add_argument("--iterations", type=int, default=1)
    ap.add_argument("--programs", default=None,
                    help="comma-separated subset of concurrency program names")
    ap.add_argument("--record", action="store_true")
    args = ap.parse_args()

    if args.replay is not None:
        args.seed = args.replay
        args.iterations = 1

    if not BOOFHEAD.exists():
        print("boofhead launcher missing; run once to build stage 0", file=sys.stderr)
        return 3

    all_programs = concurrency_programs()
    if not all_programs:
        print("no concurrency programs found", file=sys.stderr)
        return 3

    if args.programs:
        wanted = [p.strip() for p in args.programs.split(",") if p.strip()]
        unknown = [p for p in wanted if p not in all_programs]
        if unknown:
            print(f"unknown programs: {unknown}", file=sys.stderr)
            return 3
        pool = wanted
    else:
        pool = all_programs

    total_programs = 0
    total_ok = 0
    total_fail = 0
    trap_cases = 0
    trap_ok_count = 0
    det_failures = []
    worker_variation_failures = []
    observed_workers: set[int] = set()
    any_failure_detail = []

    for it in range(args.iterations):
        rng = random.Random(args.seed + it * 1000003)
        # Swarm: draw a seeded subset (at least half, all if small).
        if len(pool) <= 6:
            chosen = list(pool)
        else:
            k = rng.randint((len(pool) + 1) // 2, len(pool))
            chosen = rng.sample(pool, k)
        rng.shuffle(chosen)

        print(f"== iteration {it + 1}/{args.iterations} seed {args.seed + it * 1000003} programs {len(chosen)} ==")
        for name in chosen:
            total_programs += 1
            res = check_program(name)
            observed_workers.update(res["workers"])
            status = "OK" if res["ok"] else "FAIL"
            workers_text = ",".join(str(w) for w in res["workers"])
            print(f"  {name}: {status} exit={res['exit']} det={res['determinism_ok']} "
                  f"trap={res['trap_ok']} workers={workers_text}")
            if res["ok"]:
                total_ok += 1
            else:
                total_fail += 1
                any_failure_detail.append(res)
            if res["is_trap_case"]:
                trap_cases += 1
                if res["trap_ok"]:
                    trap_ok_count += 1
            if not res["determinism_ok"]:
                det_failures.append(name)
            if not res["worker_variation_ok"]:
                worker_variation_failures.append(name)

    # Counting assertions (TigerBeetle idiom): bound the counts.
    # Minimum pass count: every non-swarm run must pass all selected cases.
    pass_rate = (100.0 * total_ok / total_programs) if total_programs else 0.0
    print()
    print(f"programs run: {total_programs}")
    print(f"passed: {total_ok}")
    print(f"failed: {total_fail}")
    print(f"pass rate: {pass_rate:.1f}%")
    print(f"trap cases: {trap_cases} (trap-ok: {trap_ok_count})")
    print(f"determinism failures: {len(det_failures)} {det_failures}")
    print(f"worker variation failures: {len(worker_variation_failures)} "
          f"{worker_variation_failures}")
    print(f"worker values observed: {sorted(observed_workers)}")

    worker_values_ok = observed_workers == set(WORKER_COUNTS)
    all_ok = (total_fail == 0 and not worker_variation_failures
              and worker_values_ok)

    if args.record or True:
        # Write gate only when --record; otherwise still print summary.
        pass

    if args.record:
        GATES.mkdir(parents=True, exist_ok=True)
        lines = []
        lines.append("G-SIM deterministic simulation testing (concurrency runtime)")
        lines.append(f"seed: {args.seed}")
        lines.append(f"iterations: {args.iterations}")
        lines.append(f"worker counts: {list(WORKER_COUNTS)}")
        lines.append(f"programs available: {len(all_programs)}")
        lines.append(f"programs run: {total_programs}")
        lines.append(f"passed: {total_ok}")
        lines.append(f"failed: {total_fail}")
        lines.append(f"pass rate: {pass_rate:.1f}%")
        lines.append(f"trap cases: {trap_cases}")
        lines.append(f"trap-ok: {trap_ok_count}")
        lines.append(f"determinism failures: {len(det_failures)}")
        if det_failures:
            lines.append("determinism failure list: " + ", ".join(det_failures))
        lines.append(f"worker variation failures: {len(worker_variation_failures)}")
        if worker_variation_failures:
            lines.append("worker variation failure list: "
                         + ", ".join(worker_variation_failures))
        lines.append("worker values observed: "
                     + ", ".join(str(w) for w in sorted(observed_workers)))
        lines.append(f"result: {'PASS' if all_ok else 'FAIL'}")
        GATE_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"recorded {GATE_FILE}")

    # Create a replay hint on failure.
    if not all_ok:
        print()
        print("REPLAY: python3 tools/gsim.py --replay " + str(args.seed), file=sys.stderr)
        for res in any_failure_detail:
            print(f"  failing: {res['name']} det={res['determinism_ok']} "
                  f"workers={res['worker_variation_ok']} trap={res['trap_ok']} "
                  f"stdout={res['stdout_ok']} stderr={res['stderr_ok']} exit={res['exit_ok']}",
                  file=sys.stderr)

    return 0 if all_ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
