#!/usr/bin/env python3
"""The fast iteration suite: six scaled C pairs, three scaled tool rows, and
the compiler check workload. Every output is compared before anything is timed.

The rows and their measured costs live in BENCHMARKING.md. This script scales
the existing bench pairs at build time so the benchmark sources keep one owner,
builds every binary in parallel, and times from fork to wait4 inside
bench/measure.c so short workloads are not charged for Python process startup.

    python3 tools/quickbench.py
    python3 tools/quickbench.py --runs 2
    python3 tools/quickbench.py --filter arith
    python3 tools/quickbench.py --no-tools --no-check
    python3 tools/quickbench.py --emit=asm --opt=2 --cc clang

The suite is for iteration, not for recording gates. Record with
`python3 tools/bench.py --record` and `python3 tools/toolbench.py --record`.
"""

from __future__ import annotations

import argparse
import os
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"
BUILD = ROOT / "build" / "quick"
LAUNCHER = BUILD / "measure"
SELFHOST = ROOT / "selfhost" / "main.bh"
COMPILER = ROOT / "boofhead"
CC_FLAGS = ["-std=gnu11", "-O2", "-fno-strict-aliasing"]
MIN_RUNS = 1
DEFAULT_RUNS = 3
BUILD_WORKERS = 8
TREE = Path("/usr/include")
FD_PATTERN = "struct"
QUICK_JSON_RECORDS = 20000
QUICK_AWK_LINES = 100000
QUICK_TAG = "quickbench-v1"

# Each replacement narrows one workload without changing which phase it runs.
# Values stay close to the full pair's ratio; the doc names the few that shift.
PAIR_SCALE = {
    "arith": [
        ("main.bh", [
            ("const outer: u64 = 40000000;", "const outer: u64 = 10000000;"),
            ("const inner: u64 = 2000000;", "const inner: u64 = 500000;"),
        ]),
        ("main.c", [
            ("#define OUTER 40000000", "#define OUTER 10000000"),
            ("#define INNER 2000000", "#define INNER 500000"),
        ]),
    ],
    "array_access": [
        ("main.bh", [
            ("const passes: u64 = 32;", "const passes: u64 = 16;"),
        ]),
        ("main.c", [
            ("#define PASSES 32", "#define PASSES 16"),
        ]),
    ],
    "map_ops": [
        ("main.bh", [
            ("const n: u64 = 100000;", "const n: u64 = 25000;"),
        ]),
        ("main.c", [
            ("#define N 100000", "#define N 25000"),
        ]),
    ],
    "map_random": [
        ("main.bh", [
            ("const n: u64 = 100000;", "const n: u64 = 25000;"),
        ]),
        ("main.c", [
            ("#define N 100000", "#define N 25000"),
        ]),
    ],
    "small_regions": [
        ("main.bh", [
            ("const iters: u64 = 2000000;", "const iters: u64 = 500000;"),
        ]),
        ("main.c", [
            ("#define ITERS 2000000", "#define ITERS 500000"),
        ]),
    ],
    "string_scan": [
        ("main.bh", [
            ("const bytes: u64 = 16777216;", "const bytes: u64 = 4194304;"),
        ]),
        ("main.c", [
            ("#define BYTES (16 * 1024 * 1024)",
             "#define BYTES (4 * 1024 * 1024)"),
        ]),
    ],
}

JQ_ARRAY_FILTER = (
    '.[] | select(.active and .score >= 50) | "\\(.name) \\(.score)"'
)
AWK_PROGRAM = (
    '{ n[$2] += 1; total[$2] += $6; if ($5 >= 500) errors++ } '
    'END { PROCINFO["sorted_in"] = "@ind_str_asc"; '
    'for (h in n) printf "%s %d %d\\n", h, n[h], total[h]; '
    'printf "errors %d\\n", errors }'
)


class Failure(Exception):
    """A build, verification, or measurement failed."""


def run(argv, **kw):
    return subprocess.run([str(a) for a in argv], capture_output=True, **kw)


def fail(msg):
    raise Failure(msg)


def cpu_model():
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown"


def load_avg():
    return " ".join(f"{v:.2f}" for v in os.getloadavg())


def ms(seconds):
    return seconds * 1000


def stats(values):
    return {
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
        "spread": ((max(values) - min(values)) / statistics.median(values) * 100)
                  if len(values) > 1 and statistics.median(values) else 0.0,
    }


# ------------------------------------------------------------------- sources


def write_if_changed(path, text):
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def scaled_pair(name):
    """Write the scaled copy of bench/<name> under build/quick/src and return it."""
    src = BENCH / name
    dst = BUILD / "src" / name
    dst.mkdir(parents=True, exist_ok=True)
    paths = {}
    for filename, replacements in PAIR_SCALE[name]:
        text = (src / filename).read_text()
        for old, new in replacements:
            if text.count(old) != 1:
                fail(f"bench/{name}/{filename}: expected one {old!r} for the "
                     f"quick scale, found {text.count(old)}")
            text = text.replace(old, new)
        target = dst / filename
        write_if_changed(target, text)
        paths[filename] = target
    write_if_changed(BUILD / "src" / "arena.h", (BENCH / "arena.h").read_text())
    return paths["main.bh"], paths["main.c"]


# ------------------------------------------------------------------ building


def boofhead_build_argv(compiler, args, cc, src, out):
    argv = [str(compiler), "build", str(src), "-o", str(out),
            f"--emit={args.emit}", "--cc", cc]
    if args.opt:
        argv.append(f"--opt={args.opt}")
    return argv


def build_all(tasks):
    started = time.perf_counter()
    failures = []
    with ThreadPoolExecutor(max_workers=min(BUILD_WORKERS, os.cpu_count() or 1)) as pool:
        futures = {pool.submit(run, argv): (label, argv) for label, argv in tasks}
        for future, (label, argv) in futures.items():
            try:
                done = future.result()
            except OSError as exc:
                failures.append(f"{label}: {exc}")
                continue
            if done.returncode != 0:
                failures.append(f"{label}:\n{done.stderr.decode(errors='replace')}")
    if failures:
        fail("\n".join(failures))
    return time.perf_counter() - started


# --------------------------------------------------------------- measuring


def one(argv):
    """One run through the timing launcher: elapsed seconds from fork to wait4."""
    done = run([LAUNCHER, "--time", *argv])
    fields = done.stdout.split()
    if done.returncode == 2 or len(fields) != 3:
        fail(f"measure {argv[0]}: {done.stderr.decode(errors='replace').strip()}")
    rss = int(fields[0])
    code = int(fields[1])
    elapsed = int(fields[2]) / 1e9
    if code != 0:
        fail(f"{argv[0]} exited {code}")
    return elapsed, rss


def verify_output(label, left_argv, right_argv, ordered=True):
    sides = []
    for key, argv in (("left", left_argv), ("right", right_argv)):
        done = run(argv)
        if done.returncode != 0:
            fail(f"{label} {key} exited {done.returncode}: "
                 f"{done.stderr.decode(errors='replace')[:400]}")
        sides.append(done.stdout)
    left, right = sides
    if not ordered:
        left = b"".join(sorted(left.splitlines(keepends=True)))
        right = b"".join(sorted(right.splitlines(keepends=True)))
    if left != right:
        at = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b),
                  min(len(left), len(right)))
        fail(f"{label}: output differs at byte {at}\n"
             f"  left:  {left[at:at + 120]!r}\n"
             f"  right: {right[at:at + 120]!r}")


def time_pair(left_argv, right_argv, runs):
    """Alternate side order and return per-side samples and per-round ratios."""
    samples = {"left": [], "right": []}
    ratios = []
    for index in range(runs):
        sides = (("left", left_argv), ("right", right_argv))
        if index % 2:
            sides = (sides[1], sides[0])
        elapsed = {}
        for key, argv in sides:
            seconds, _rss = one(argv)
            elapsed[key] = seconds
            samples[key].append(seconds)
        ratios.append(elapsed["left"] / elapsed["right"])
    return samples, ratios


# ------------------------------------------------------------------- driver


def main(argv):
    parser = argparse.ArgumentParser(
        description="Fast benchmark suite for iteration; see BENCHMARKING.md.")
    parser.add_argument("--filter", default="", metavar="TEXT",
                        help="only rows whose name contains TEXT")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS, metavar="N",
                        help=f"timed runs per row (default {DEFAULT_RUNS})")
    parser.add_argument("--emit", choices=("c", "asm", "native"), default="c",
                        help="backend for the Boofhead binaries, default c")
    parser.add_argument("--opt", default="", metavar="LEVEL",
                        help="pass --opt=LEVEL to the Boofhead builds")
    parser.add_argument("--compiler", default=str(COMPILER), metavar="PATH",
                        help="Boofhead compiler, default ./boofhead")
    parser.add_argument("--cc", default="", metavar="PATH",
                        help="C compiler for the twins and Boofhead builds")
    parser.add_argument("--no-tools", action="store_true",
                        help="skip the toolbench rows")
    parser.add_argument("--no-check", action="store_true",
                        help="skip the compiler check row")
    parser.add_argument("--cpu", type=int, default=None, metavar="N",
                        help="CPU to pin measurements to; default is the first "
                             "allowed CPU, -1 leaves it unpinned")
    args = parser.parse_args(argv)
    if args.runs < MIN_RUNS:
        parser.error(f"--runs must be at least {MIN_RUNS}")

    started = time.perf_counter()
    original_affinity = (os.sched_getaffinity(0)
                         if hasattr(os, "sched_getaffinity") else None)
    compiler = Path(args.compiler).resolve()
    if not compiler.exists():
        fail(f"{compiler} is missing")
    cc = args.cc or shutil.which("cc") or "cc"
    cc = shutil.which(cc) or cc
    if not Path(cc).exists() and shutil.which(cc) is None:
        fail(f"no compiler at {cc}")
    cc = shutil.which(cc) or cc

    pattern = args.filter.lower()
    def selected(name):
        return not pattern or pattern in name.lower()

    pair_names = [n for n in PAIR_SCALE if selected(n)]
    tool_names = [] if args.no_tools else [
        n for n in ("fd", "jq-array", "awk") if selected(n)]
    want_check = (not args.no_check) and selected("check")
    if not pair_names and not tool_names and not want_check:
        fail(f"no quickbench row matches {args.filter!r}")

    BUILD.mkdir(parents=True, exist_ok=True)
    if compiler == COMPILER.resolve():
        stage0 = ROOT / "build" / "boofhead-c"
        bootstrap = ROOT / "bootstrap" / "boofhead-c.c"
        if not stage0.exists() or bootstrap.stat().st_mtime > stage0.stat().st_mtime:
            done = run([compiler, "check", SELFHOST])
            if done.returncode != 0:
                fail(f"cannot warm the compiler launcher:\n"
                     f"{done.stderr.decode(errors='replace')}")

    pair_sources = {name: scaled_pair(name) for name in pair_names}
    tool_sources = {
        "fd": BENCH / "fd" / "fd.bh",
        "jq-array": BENCH / "jq" / "jq.bh",
        "awk": BENCH / "awk" / "awk.bh",
    }
    reference_tools = {}
    for tool, command in (("fd", "fd"), ("jq-array", "jq"), ("awk", "gawk")):
        if tool not in tool_names:
            continue
        path = shutil.which(command)
        if path is None:
            fail(f"{command} is not installed (needed for the {tool} row)")
        reference_tools[tool] = path

    corpus = None
    if "jq-array" in tool_names or "awk" in tool_names:
        import toolbench as tb
        array, _ndjson, log = tb.make_corpora(
            BUILD / "corpus", records=QUICK_JSON_RECORDS,
            lines=QUICK_AWK_LINES, tag=QUICK_TAG)
        corpus = (array, log)

    tasks = [("measure", [cc, "-std=gnu11", "-O2", "-o", LAUNCHER,
                          BENCH / "measure.c"])]
    pair_bins = {}
    for name in pair_names:
        bh_src, c_src = pair_sources[name]
        bh_bin = BUILD / f"{name}-boofhead"
        c_bin = BUILD / f"{name}-c"
        pair_bins[name] = (bh_bin, c_bin)
        tasks.append((f"build {name}",
                       boofhead_build_argv(compiler, args, cc, bh_src, bh_bin)))
        tasks.append((f"cc {name}",
                       [cc, *CC_FLAGS, "-o", c_bin, c_src, "-lm"]))
    tool_bins = {}
    for tool in tool_names:
        out = BUILD / f"bh-{tool}"
        tool_bins[tool] = out
        tasks.append((f"build {tool}",
                       [str(compiler), "build", str(tool_sources[tool]),
                        "-o", str(out), "--cc", cc]))
    build_seconds = build_all(tasks)

    pinned = None
    if args.cpu != -1 and original_affinity:
        allowed = sorted(original_affinity)
        pinned = allowed[0] if args.cpu is None else args.cpu
        if pinned not in allowed:
            fail(f"CPU {pinned} is not allowed; allowed CPUs are {allowed}")

    def use_affinity(pinned_cpu):
        if original_affinity is None:
            return
        os.sched_setaffinity(0, {pinned_cpu} if pinned_cpu is not None
                             else original_affinity)

    def say(line=""):
        print(line)

    say(f"command: python3 tools/quickbench.py {' '.join(argv)}".rstrip())
    say(f"suite: {len(pair_names)} pairs, {len(tool_names)} tool rows, "
        f"compiler check {'on' if want_check else 'off'}; {args.runs} timed "
        f"runs, median, alternating order, ns timed inside measure.c")
    opt = f" --opt={args.opt}" if args.opt else ""
    say(f"flags: pairs {compiler} build --emit={args.emit}{opt} --cc {cc}; "
        f"tools C emitter; C twins {' '.join(CC_FLAGS)} -lm")
    pin_note = (f", pairs and check pinned to CPU {pinned} (tools unpinned)"
                if pinned is not None else "")
    say(f"cpu: {cpu_model()}{pin_note}; load at start: {load_avg()}")
    say(f"build: {build_seconds * 1000:.0f} ms, {len(tasks)} jobs in parallel")

    verified = 0
    use_affinity(pinned)
    for name in pair_names:
        bh_bin, c_bin = pair_bins[name]
        verify_output(name, [bh_bin], [c_bin])
        verified += 1
    use_affinity(None)
    tool_commands = {}
    for tool in tool_names:
        bh_bin = tool_bins[tool]
        if tool == "fd":
            tool_argv = [reference_tools[tool], "-t", "f", "-H", "-I", "-F",
                         "-s", "--color=never", "-j1", FD_PATTERN, str(TREE)]
            bh_argv = [str(bh_bin), FD_PATTERN, str(TREE)]
            verify_output(tool, tool_argv, bh_argv, ordered=False)
        elif tool == "jq-array":
            array, _log = corpus
            tool_argv = [reference_tools[tool], "-r", JQ_ARRAY_FILTER, str(array)]
            bh_argv = [str(bh_bin), "array", str(array)]
            verify_output(tool, tool_argv, bh_argv)
        else:
            _array, log = corpus
            tool_argv = [reference_tools[tool], "-F,", AWK_PROGRAM, str(log)]
            bh_argv = [str(bh_bin), str(log)]
            verify_output(tool, tool_argv, bh_argv)
        tool_commands[tool] = (tool_argv, bh_argv)
        verified += 1
    if want_check:
        use_affinity(pinned)
        done = run([compiler, "check", SELFHOST])
        if done.returncode != 0:
            fail(f"compiler check failed:\n{done.stderr.decode(errors='replace')}")
        verified += 1
    use_affinity(None)
    say(f"outputs: {verified} of {verified} rows matched")

    noise = []
    if pair_names:
        say()
        header = (f"{'pair':14} {'boofhead ms':>12} {'c ms':>8} {'ratio':>6} "
                  f"{'spread':>7}")
        say(header)
        use_affinity(pinned)
        for name in pair_names:
            bh_bin, c_bin = pair_bins[name]
            samples, ratios = time_pair([bh_bin], [c_bin], args.runs)
            bh = stats(samples["left"])
            c = stats(samples["right"])
            ratio = stats(ratios)
            say(f"{name:14} {ms(bh['median']):12.1f} {ms(c['median']):8.1f} "
                f"{ratio['median']:6.3f} {ratio['spread']:6.1f}%")
            if ratio["spread"] > 10.0:
                noise.append(name)
        say("ratio is boofhead ms / c ms, lower is better; spread is the "
            "ratio's (max - min) / median across runs")
        use_affinity(None)

    if tool_names:
        say()
        header = (f"{'tool':14} {'tool ms':>8} {'boofhead ms':>12} "
                  f"{'speedup':>8} {'spread':>7}")
        say(header)
        use_affinity(None)
        for tool in tool_names:
            tool_argv, bh_argv = tool_commands[tool]
            samples, ratios = time_pair(tool_argv, bh_argv, args.runs)
            original = stats(samples["left"])
            bh = stats(samples["right"])
            ratio = stats(ratios)
            say(f"{tool:14} {ms(original['median']):8.1f} "
                f"{ms(bh['median']):12.1f} {ratio['median']:7.2f}x "
                f"{ratio['spread']:6.1f}%")
            if ratio["spread"] > 10.0:
                noise.append(tool)
        say("speedup is tool ms / boofhead ms, higher is better")

    if want_check:
        say()
        use_affinity(pinned)
        runs = []
        for _ in range(args.runs):
            seconds, _rss = one([compiler, "check", SELFHOST])
            runs.append(seconds)
        check = stats(runs)
        say(f"check: boofhead check selfhost/main.bh median "
            f"{ms(check['median']):.1f} ms, spread {check['spread']:.1f}% "
            f"({args.runs} runs; recorded front-end budget 220 ms)")
        if check["spread"] > 10.0:
            noise.append("check")

    if noise:
        say(f"noise: {', '.join(noise)} spread above 10%; raise --runs before "
            f"trusting a small change")
    say(f"load at end: {load_avg()}")
    say(f"wall: {time.perf_counter() - started:.2f} s")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Failure as exc:
        print(f"quickbench: {exc}", file=sys.stderr)
        sys.exit(1)
