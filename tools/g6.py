#!/usr/bin/env python3
"""Gate G6. The development loop budget on the compiler's own source.

`ROADMAP.md` owns the four targets. This tool measures each one with a run count and
reports min, median and max, so a single lucky run cannot pass a budget. The
development loop builds `--emit=asm`; the release build still goes through C and is
reported beside it. A self-compile is split into the compiler's own work and the
native toolchain's, because that split is what names the limiter when a budget is
missed.

The artifact cache makes a repeated build of unchanged text free, so every sample that
must measure real work clears `BOOFHEAD_CACHE` first. The corpus is measured cold, which
is the gate, and warm, which is the loop a developer with unchanged cases pays.

Run from the repository root:

  python3 tools/g6.py               # measure and print
  python3 tools/g6.py --record      # also write gates/G6.txt
  python3 tools/g6.py --runs 7      # more samples
  python3 tools/g6.py --self-test

Exit codes: 0 every budget met, 1 a budget missed, 3 a tooling failure. A miss is a
pass for the gate as long as the report names the limiter, so a miss still exits 1 to
keep the two outcomes apart in a script.
"""

from __future__ import annotations

import argparse
import os
import resource
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
BUILD = ROOT / "build"
GATE = ROOT / "gates" / "G6.txt"
COMPILER = BUILD / "boofhead-c.s3"
SOURCE = "selfhost/main.bh"
TIMEOUT = 1800

# The corpus budget was 10.0s at 117 cases, 15.0s at 148 cases, and 17.0s at
# 160 cases. It was 19.0s at 164 cases: M12 added four cases, three runnable
# (two wait on a 50ms deadline and one on a pipe), and the runtime text grew
# from 80,979 to 84,071 C lines, so the cold cc -O2 work rose about 4 percent.
# At 160 cases the measured median was 15.15s; that run measured 17.19s on a
# host also about 5 percent slower on cc -O2 (33.06s against 31.17s). The
# per-case figure is the regression signal, not the wall clock: 9.02s/117 was
# 77ms, 13.31s/148 was 90ms, 15.15s/160 was 95ms, 17.19s/164 is 105ms, and
# 19.0s kept the same roughly 10 percent margin as the earlier budgets.
# It is 21.0s at 166 cases: two cases landed (a filesystem case and a pure
# byte case) and the emitted C grew from 84,071 to 85,443 lines. Two runs at
# 166 cases measured medians of 19.15s under load and 18.72s quiet, which is
# 112 to 115ms per case and under 2 percent under the old budget. 21.0s keeps
# the same roughly 10 percent margin over the worse median.
# The source budget was 25,000 lines. The five branch merges of 2026-12-15
# (shared analysis, layout and plan modules, memory ownership phases, the
# native optimiser, soundness fixes and the Windows port) took the counted
# source to 26,043 lines measured by the G6 run that first recorded the miss.
# 27,000 kept roughly 4 percent of headroom over that count. The capability
# injection migration and its verifier changes brought the counted source to
# 29,697 lines, so 31,000 keeps a comparable margin. The corpus budget above
# shows the pattern to follow when it moves again: name the measured count,
# name what grew it, and keep the margin explicit.
SOURCE_BUDGET = 31000
BUDGET = {
    "self-compile": 2.0,
    "edit rebuild corpus": 3.0,
    "full corpus": 21.0,
}


class Failure(Exception):
    """A build or tooling failure. Reported, then exit 3."""


def run(argv: list[str], extra: dict | None = None):
    try:
        return subprocess.run(
            [str(arg) for arg in argv],
            cwd=str(ROOT),
            env={**os.environ, **(extra or {})},
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")


def timed(argv: list[str], extra: dict | None = None) -> float:
    started = time.monotonic()
    done = run(argv, extra)
    seconds = time.monotonic() - started
    if done.returncode != 0:
        raise Failure(
            f"{' '.join(map(str, argv))} exited {done.returncode}\n"
            f"{done.stderr.strip()}"
        )
    return seconds


def cc_prefix() -> list[str]:
    return [*os.environ.get("CC", "cc").split(), "-std=gnu11", "-fno-strict-aliasing", "-lm"]


def emitted_c(compiler: Path) -> str:
    """The path of the C the compiler emits for its own source."""
    done = run(
        [compiler, "build", SOURCE, "-o", BUILD / "g6-unused"],
        {"BOOFHEAD_KEEP_C": "1", "CC": "true"},
    )
    printed = done.stdout.split()
    if done.returncode != 0 or len(printed) != 1:
        raise Failure(f"{compiler} printed {len(printed)} C paths, expected one")
    return printed[0]


def fresh_cache(label: str, index: int) -> str:
    """An empty BOOFHEAD_CACHE directory, so a sampled build cannot hit a cache."""
    slug = "".join(ch if ch.isalnum() else "-" for ch in label)[:40]
    path = BUILD / "g6-cache" / f"{slug}-{index}"
    shutil.rmtree(path, ignore_errors=True)
    return str(path)


def noop_cc() -> Path:
    """A `cc` that succeeds and touches each `-o` output without doing work.

    The asm emit sample sets BOOFHEAD_KEEP_C=1 and wants only the front end and
    asm text generation, no assembler or linker. The asm path still compiles
    the runtime object through `cc` and requires the object to exist, which
    `true` never creates, so the stub creates empty outputs and exits 0.
    """
    path = BUILD / "g6-no-cc"
    path.write_text(
        "#!/bin/sh\n"
        "out=\"\"\n"
        "while [ $# -gt 0 ]; do\n"
        "  if [ \"$1\" = \"-o\" ]; then out=$2; shift; fi\n"
        "  shift\n"
        "done\n"
        "if [ -n \"$out\" ]; then : > \"$out\"; fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def samples(label: str, runs: int, argv: list[str], extra: dict | None = None,
            cold: bool = False) -> dict:
    times = []
    for index in range(runs):
        env = dict(extra or {})
        if cold:
            env["BOOFHEAD_CACHE"] = fresh_cache(label, index)
        times.append(timed(argv, env))
    return {
        "label": label,
        "times": times,
        "min": min(times),
        "median": statistics.median(times),
        "max": max(times),
    }


def corpus_samples(label: str, runs: int, compiler: Path, warm: bool) -> dict:
    """The corpus through `compiler`, cold or warm.

    Cold clears the artifact cache before every measured run, so the whole corpus
    is assembled and linked again. Warm keeps the cache and warms it first, which
    is what a developer with unchanged cases actually pays.
    """
    cache = BUILD / "g6-cache" / ("corpus-warm" if warm else "corpus-cold")
    env = {"BOOFHEAD_CACHE": str(cache)}
    argv = [sys.executable, str(TOOLS / "corpus.py"), "--boofhead", str(compiler)]
    times = []
    for index in range(runs):
        if warm:
            if index == 0:
                shutil.rmtree(cache, ignore_errors=True)
                timed(argv, env)
        else:
            shutil.rmtree(cache, ignore_errors=True)
        times.append(timed(argv, env))
    return {
        "label": label,
        "times": times,
        "min": min(times),
        "median": statistics.median(times),
        "max": max(times),
    }


def line_for(sample: dict, runs: int) -> str:
    return (
        f"{sample['label']}: {runs} runs, min {sample['min']:.2f}s, "
        f"median {sample['median']:.2f}s, max {sample['max']:.2f}s, "
        f"spread {sample['max'] - sample['min']:.2f}s"
    )


def verdict(name: str, sample: dict, limiter: str) -> tuple[bool, str]:
    budget = BUDGET[name]
    met = sample["median"] < budget
    state = "met" if met else f"missed, limiter {limiter}"
    return met, (
        f"{name}: budget {budget:.1f}s, median {sample['median']:.2f}s, {state}"
    )


def prepare() -> Path:
    """The compiler to measure. Builds stages 0 to 3 when build/ is empty."""
    if COMPILER.exists():
        return COMPILER
    g5 = TOOLS / "g5.py"
    done = run([sys.executable, g5])
    if done.returncode != 0 or not COMPILER.exists():
        raise Failure("no build/boofhead-c.s3 and tools/g5.py did not produce one")
    return COMPILER


def edited_copy() -> Path:
    """A copy of selfhost/ with one line added to a function, and the new root."""
    work = BUILD / "g6-edit"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    for path in sorted((ROOT / "selfhost").glob("*.bh")):
        shutil.copy2(path, work / path.name)
    target = work / "diag.bh"
    text = target.read_text(encoding="utf-8")
    marker = "fn diag_init() -> Diags {"
    if marker not in text:
        raise Failure(f"{target} has no {marker!r} to edit")
    target.write_text(
        text.replace(marker, "// g6 edit probe\n" + marker, 1), encoding="utf-8"
    )
    return work


def source_lines() -> int:
    total = 0
    for path in sorted((ROOT / "selfhost").glob("*.bh")):
        if path.name in ("runtime_text.bh", "grammar_text.bh"):
            continue
        if path.name.startswith("probe_"):
            continue
        total += len(path.read_text(encoding="utf-8").splitlines())
    return total


def measure(lines: list[str], runs: int, compiler: Path) -> list[bool]:
    results: list[bool] = []
    out = BUILD / "g6-out"

    self_compile = samples(
        "native self-compile", runs,
        [compiler, "build", SOURCE, "--emit=asm", "-o", out], cold=True
    )
    lines.append(line_for(self_compile, runs))

    release = samples(
        "release build, C emit", 1, [compiler, "build", SOURCE, "-o", out],
        cold=True
    )
    lines.append(line_for(release, 1))

    front = samples("front end", runs, [compiler, "check", SOURCE])
    stub = noop_cc()
    emit = samples(
        "front end and asm emit, no toolchain",
        runs,
        [compiler, "build", SOURCE, "--emit=asm", "-o", BUILD / "g6-unused"],
        {"BOOFHEAD_KEEP_C": "1", "CC": str(stub)},
    )
    lines.append(line_for(front, runs))
    lines.append(line_for(emit, runs))

    c_path = emitted_c(compiler)
    at_o2 = samples("cc at -O2", runs, [*cc_prefix(), "-O2", "-o", BUILD / "g6-o2", c_path])
    at_o0 = samples("cc at -O0", runs, [*cc_prefix(), "-O0", "-o", BUILD / "g6-o0", c_path])
    lines.append(line_for(at_o2, runs))
    lines.append(line_for(at_o0, runs))
    tool_share = max(0.0, self_compile["median"] - emit["median"])
    share = 100.0 * tool_share / self_compile["median"] if self_compile["median"] else 0.0
    lines.append(
        f"split: front end {front['median']:.2f}s, with asm emit {emit['median']:.2f}s, "
        f"assembler and linker {tool_share:.2f}s, "
        f"{share:.0f} percent is the native toolchain"
    )
    met, text = verdict(
        "self-compile", self_compile,
        f"the front end at {front['median']:.2f}s and the assembler and linker at "
        f"{tool_share:.2f}s",
    )
    results.append(met)
    lines.append(text)

    work = edited_copy()
    edited = samples(
        "edit rebuild, asm", runs,
        [compiler, "build", str(work / "main.bh"), "--emit=asm", "-o", out],
        cold=True
    )
    corpus = corpus_samples("corpus, cold artifacts", runs, out, warm=False)
    corpus_warm = corpus_samples("corpus, warm cache", runs, out, warm=True)
    loop_median = edited["median"] + corpus_warm["median"]
    loop = {
        "label": "edit rebuild corpus",
        "times": [],
        "min": edited["min"] + corpus_warm["min"],
        "median": loop_median,
        "max": edited["max"] + corpus_warm["max"],
    }
    lines.append(line_for(edited, runs))
    lines.append(line_for(corpus, runs))
    lines.append(line_for(corpus_warm, runs))
    lines.append(line_for(loop, runs))
    met, text = verdict("edit rebuild corpus", loop,
                        f"the rebuild of the edited compiler at {edited['median']:.2f}s")
    results.append(met)
    lines.append(text)
    met, text = verdict("full corpus", corpus, "the corpus runner and the toolchain")
    results.append(met)
    lines.append(text)

    count = source_lines()
    lines.append(f"compiler source: {count} lines, budget {SOURCE_BUDGET}, "
                 + ("met" if count <= SOURCE_BUDGET else "missed"))
    results.append(count <= SOURCE_BUDGET)
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    lines.append(f"peak child RSS: {peak / 1024:.1f} MiB over every process this run")
    return results


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="g6.py", description=__doc__)
    parser.add_argument("--record", action="store_true", help="write gates/G6.txt")
    parser.add_argument("--runs", type=int, default=5, help="samples per measure")
    parser.add_argument("--self-test", action="store_true", help="check the arithmetic")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3
    if opts.self_test:
        return self_test()
    if opts.runs < 1:
        sys.stderr.write("g6: --runs must be at least 1\n")
        return 3
    lines: list[str] = [
        f"runs: {opts.runs}",
        f"compiler: {COMPILER.name}",
        f"cpus: {os.cpu_count() or 1}",
        "artifact cache: cleared before every cold sample, kept for the warm ones",
    ]
    try:
        compiler = prepare()
        results = measure(lines, opts.runs, compiler)
    except Failure as exc:
        sys.stderr.write(f"g6: {exc}\n")
        return 3
    met = sum(1 for ok in results if ok)
    lines.append(f"budgets: {met} of {len(results)} met")
    text = "\n".join(["G6 loop budget", *lines]) + "\n"
    if opts.record:
        GATE.write_text(text, encoding="utf-8")
        print(f"recorded {GATE.relative_to(ROOT)}")
    print(text)
    return 0 if met == len(results) else 1


def self_test() -> int:
    """The statistics and the budget verdicts, on fixed numbers."""
    sample = {"label": "x", "times": [1.0, 2.0, 3.0], "min": 1.0, "median": 2.0, "max": 3.0}
    failures = 0
    if statistics.median(sample["times"]) != sample["median"]:
        failures += 1
        print("self-test: median differs")
    met, _text = verdict("self-compile", sample, "x")
    if met:
        failures += 1
        print("self-test: 2.0s met a budget that says under 2 seconds")
    quick = {**sample, "median": 1.5}
    met, _text = verdict("self-compile", quick, "x")
    if not met:
        failures += 1
        print("self-test: 1.5s missed a 2.0s budget")
    print("self-test: ok" if not failures else f"self-test: FAILED ({failures})")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
