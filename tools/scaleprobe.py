#!/usr/bin/env python3
"""Scale probe: compile time and peak memory against module size.

The compiler's own source is 26k lines, so the interesting question is how the
front end behaves when a module is ten or a hundred times that. This tool
generates a valid Boofhead module of exactly N lines (N-1 small functions with
unique names plus a final `main`), runs the compiler on it, and reports the
median wall clock and peak resident set per size.

    python3 tools/scaleprobe.py
    python3 tools/scaleprobe.py --sizes 32000,64000 --runs 5
    python3 tools/scaleprobe.py --emit=asm
    python3 tools/scaleprobe.py --record gates/SCALE.txt

Peak RSS is sampled from `/proc/<pid>/status` VmHWM over the process tree, the
same high-water mark `tools/rss.py` reads, and cross-checked against the exact
`wait4` rusage. `/usr/bin/time` is not assumed to exist.

Safety, because a probe can eat a shared host: before each size the tool reads
MemAvailable from `/proc/meminfo` and skips the size when the estimated need
exceeds a third of what is available. The estimate is the worst measured KiB per
line times a 1.2 margin (4 KiB per line before anything is measured); peak RSS is
already an upper bound and the sizes have agreed within a percent, so the margin
only covers noise and mild superlinearity. Sizes are skipped, never silently
shrunk.

The generated functions are independent on purpose: the probe measures the
per-line cost of the front end, not one deep call graph.
"""

from __future__ import annotations

import argparse
import datetime
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SIZES = (32000, 64000, 128000, 256000)
DEFAULT_RUNS = 3
EXTRAPOLATE_TO = 4_000_000
DEFAULT_KIB_PER_LINE = 4.0
SAFETY_MARGIN = 1.2
SAMPLE_SECONDS = 0.001
MAIN = "fn main() -> i32 { ret 0; }"


# ------------------------------------------------------------------ module


def module_text(lines):
    """A valid module of exactly `lines` lines: small functions, then main."""
    if lines < 2:
        raise ValueError("a module needs at least one function and main")
    body = [f"fn f{i}(x: i64) -> i64 {{ ret x + {i % 10}; }}" for i in range(lines - 1)]
    body.append(MAIN)
    text = "\n".join(body) + "\n"
    if len(text.splitlines()) != lines:
        raise AssertionError(f"generated {len(text.splitlines())} lines, wanted {lines}")
    return text


# -------------------------------------------------------------------- host


def mem_available_kib():
    return meminfo_kib("MemAvailable:")


def mem_total_kib():
    return meminfo_kib("MemTotal:")


def meminfo_kib(field):
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith(field):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


def hwm_kib(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def child_pids(pid):
    try:
        with open(f"/proc/{pid}/task/{pid}/children") as f:
            return [int(p) for p in f.read().split()]
    except OSError:
        return []


def descendants(pid):
    seen, stack = [], [pid]
    while stack:
        current = stack.pop()
        seen.append(current)
        stack.extend(child_pids(current))
    return seen


def cpu_model():
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown"


def compiler_version(compiler):
    try:
        done = subprocess.run([str(compiler), "--version"], capture_output=True,
                              text=True, timeout=120)
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout.strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def host_lines():
    load = " ".join(f"{v:.2f}" for v in os.getloadavg()) if hasattr(os, "getloadavg") else "unknown"
    total = mem_total_kib()
    return [
        f"cpu: {cpu_model()}",
        f"nproc: {len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else os.cpu_count()}",
        f"kernel: {os.uname().sysname} {os.uname().release}" if hasattr(os, "uname") else "kernel: unknown",
        f"memory: {total / 1024 / 1024:.1f} GiB" if total else "memory: unknown",
        f"load: {load}",
    ]


# ----------------------------------------------------------------- measure


class Result:
    __slots__ = ("seconds", "peak_mib", "rusage_mib", "code")

    def __init__(self, seconds, peak_mib, rusage_mib, code):
        self.seconds = seconds
        self.peak_mib = peak_mib
        self.rusage_mib = rusage_mib
        self.code = code


def measured_run(argv, env, cwd):
    """Run argv once, sampling the tree's VmHWM and reading exact wait4 rusage."""
    sys.stdout.flush()
    sys.stderr.flush()
    start = time.monotonic()
    if not hasattr(os, "fork"):
        done = subprocess.run(argv, env=env, cwd=cwd, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        return Result(time.monotonic() - start, 0.0, 0.0, done.returncode)
    pid = os.fork()
    if pid == 0:  # child: exec the command, never return
        try:
            devnull = os.open(os.devnull, os.O_RDWR)
            os.dup2(devnull, 1)
            os.dup2(devnull, 2)
            os.chdir(cwd)
            os.execvpe(argv[0], argv, env)
        except BaseException:
            pass
        os._exit(127)
    peaks = {}
    while True:
        for current in descendants(pid):
            peak = hwm_kib(current)
            if peak > peaks.get(current, 0):
                peaks[current] = peak
        done, status, usage = os.wait4(pid, os.WNOHANG)
        if done == pid:
            break
        time.sleep(SAMPLE_SECONDS)
    seconds = time.monotonic() - start
    code = os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else status
    sampled_kib = max(peaks.values(), default=0)
    # VmHWM can miss the last instant before exit; wait4 rusage cannot, and it
    # covers waited-for descendants too. The larger of the two is the estimate.
    return Result(seconds, max(sampled_kib, usage.ru_maxrss) / 1024.0,
                  usage.ru_maxrss / 1024.0, code)


# -------------------------------------------------------------------- probe


class Row:
    __slots__ = ("lines", "source_bytes", "seconds", "peaks")

    def __init__(self, lines, source_bytes, seconds, peaks):
        self.lines = lines
        self.source_bytes = source_bytes
        self.seconds = seconds
        self.peaks = peaks

    def seconds_median(self):
        return statistics.median(self.seconds)

    def peaks_median(self):
        return statistics.median(self.peaks)


def estimate_kib_per_line(rows):
    if not rows:
        return DEFAULT_KIB_PER_LINE
    measured = max(row.peaks_median() * 1024.0 / row.lines for row in rows)
    return max(DEFAULT_KIB_PER_LINE, measured * SAFETY_MARGIN)


def spread(values):
    return min(values), statistics.median(values), max(values)


def probe(args):
    sizes = args.sizes
    parent = os.environ.get("BOOFHEAD_TMPDIR") or None
    if parent:
        os.makedirs(parent, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="boofhead-scale-", dir=parent))
    env = dict(os.environ)
    env["BOOFHEAD_TMPDIR"] = str(workdir / "tmp")
    os.makedirs(env["BOOFHEAD_TMPDIR"], exist_ok=True)
    if "BOOFHEAD_CACHE" not in env:
        env["BOOFHEAD_CACHE"] = str(workdir / "cache")
    rows, skipped = [], []
    try:
        for lines in sizes:
            available = mem_available_kib()
            need_kib = lines * estimate_kib_per_line(rows)
            if available is not None and need_kib > available / 3:
                skipped.append((lines, need_kib, available))
                print(f"skip {lines} lines: estimated {need_kib / 1024:.0f} MiB "
                      f"exceeds a third of MemAvailable ({available / 1024:.0f} MiB)",
                      file=sys.stderr)
                continue
            # Identifier-safe stem: the asm backend builds labels from it, and
            # a hyphen there is not a legal assembler symbol.
            path = workdir / f"scale_{lines}.bh"
            path.write_text(module_text(lines), encoding="utf-8")
            seconds, peaks = [], []
            for run in range(args.runs):
                run_env = env
                if args.emit == "asm":
                    out = workdir / f"out-{lines}-{run}"
                    # A fresh cache per run so every repeat is a cold build,
                    # not a cache hit that only re-runs the front end.
                    run_env = dict(env, BOOFHEAD_CACHE=str(workdir / f"cache-{lines}-{run}"))
                    argv = [str(args.compiler), "build", str(path), "--emit=asm", "-o", str(out)]
                else:
                    argv = [str(args.compiler), "check", str(path)]
                result = measured_run(argv, run_env, str(ROOT))
                if result.code != 0:
                    # The measured child ran with its streams closed; repeat it
                    # visibly so the compiler's diagnostic is not lost.
                    subprocess.run(argv, env=run_env, cwd=ROOT)
                    raise SystemExit(f"error: {' '.join(argv)} exited {result.code}")
                seconds.append(result.seconds)
                peaks.append(result.peak_mib)
                print(f"  {lines} lines run {run + 1}/{args.runs}: "
                      f"{result.seconds:.3f} s, {result.peak_mib:.1f} MiB", file=sys.stderr)
            rows.append(Row(lines, path.stat().st_size, seconds, peaks))
    finally:
        if args.keep:
            print(f"kept generated sources in {workdir}", file=sys.stderr)
        else:
            shutil.rmtree(workdir, ignore_errors=True)
    return rows, skipped, env, workdir


# ------------------------------------------------------------------- report


def table_lines(rows):
    out = [f"{'lines':>8} {'source bytes':>12} {'median s':>9} {'lines/s':>10} "
           f"{'peak MiB':>9} {'KiB/line':>8}"]
    for row in rows:
        seconds = row.seconds_median()
        peak = row.peaks_median()
        out.append(f"{row.lines:8d} {row.source_bytes:12d} {seconds:9.3f} "
                   f"{row.lines / seconds:10.0f} {peak:9.1f} {peak * 1024 / row.lines:8.2f}")
    return out


def spread_lines(rows):
    out = ["spread (min..max over runs):"]
    for row in rows:
        lo, mid, hi = spread(row.seconds)
        plo, pmid, phi = spread(row.peaks)
        out.append(f"  {row.lines:8d}: seconds {lo:.3f}..{hi:.3f} "
                   f"(median {mid:.3f}, spread {hi - lo:.3f}); "
                   f"peak MiB {plo:.1f}..{phi:.1f} (median {pmid:.1f}, spread {phi - plo:.1f})")
    return out


def extrapolation_lines(rows, target):
    if not rows:
        return ["extrapolation: no measured size, nothing to extrapolate"]
    last = rows[-1]
    seconds = last.seconds_median() / last.lines * target
    peak = last.peaks_median() / last.lines * target
    total = mem_total_kib()
    warning = ""
    if total and peak * 1024 > total:
        warning = (f"; {peak / 1024:.1f} GiB exceeds this host's "
                   f"{total / 1024 / 1024:.1f} GiB of RAM")
    return [
        f"extrapolated to {target:,} lines from {last.lines:,} "
        f"(linear in the largest measured point): {seconds:,.1f} s, {peak:,.0f} MiB "
        f"-- extrapolated, not measured{warning}"
    ]


def report(args, rows, skipped, env, started):
    command = "./boofhead check <module>" if args.emit == "check" else \
        "./boofhead build <module> --emit=asm -o <out>"
    lines = [
        "SCALE probe: compile time and peak memory against module size",
        *host_lines(),
        f"date: {datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"compiler: {args.compiler} ({compiler_version(args.compiler)})",
        f"command: {command}",
        "module: N lines, N-1 independent `fn f<i>(x: i64) -> i64` functions plus `fn main() -> i32`",
        f"runs per size: {args.runs}",
        f"environment: BOOFHEAD_CACHE={env.get('BOOFHEAD_CACHE', 'unset')}"
        f"{' (a fresh cache per run, so every build is cold)' if args.emit == 'asm' else ''} "
        f"BOOFHEAD_TMPDIR={env.get('BOOFHEAD_TMPDIR', 'unset')} "
        f"BOOFHEAD_WORKERS={env.get('BOOFHEAD_WORKERS', 'unset')} "
        f"(workers never change check output)",
        f"argv: {Path(sys.executable).name} {' '.join(sys.argv)}",
        "shared host: other agents were running on this machine while the probe ran; "
        "these numbers are indicative, not a gate record.",
        "",
        *table_lines(rows),
        "",
        *spread_lines(rows),
        "",
        *extrapolation_lines(rows, args.extrapolate_to),
    ]
    if skipped:
        lines.append("")
        lines.append("skipped for memory safety:")
        for lines_n, need_kib, available in skipped:
            lines.append(f"  {lines_n:8d}: estimated {need_kib / 1024:.0f} MiB "
                         f"against a third of MemAvailable ({available / 1024:.0f} MiB)")
    elapsed = time.monotonic() - started
    lines.append("")
    lines.append(f"probe wall clock: {elapsed:.1f} s")
    return lines


# --------------------------------------------------------------------- main


def parse_sizes(text):
    try:
        sizes = [int(part) for part in text.replace(",", " ").split()]
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a list of line counts: {text!r}")
    if not sizes or any(size < 2 for size in sizes):
        raise argparse.ArgumentTypeError("sizes must be at least 2 lines")
    return sizes


def main(argv):
    parser = argparse.ArgumentParser(
        description="Scale probe for compile time and peak memory.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--sizes", type=parse_sizes, default=list(DEFAULT_SIZES),
                        help="comma-separated module sizes in lines")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS,
                        help="repeats per size (the median is reported)")
    parser.add_argument("--emit", choices=("check", "asm"), default="check",
                        help="check, or build --emit=asm with a cold cache per run")
    parser.add_argument("--compiler", type=Path, default=ROOT / "boofhead",
                        help="the launcher to drive")
    parser.add_argument("--record", type=Path,
                        help="write the report to this file as well as stdout")
    parser.add_argument("--extrapolate-to", type=int, default=EXTRAPOLATE_TO,
                        help="line count for the labelled linear extrapolation")
    parser.add_argument("--keep", action="store_true",
                        help="keep the generated modules and build outputs")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    started = time.monotonic()
    rows, skipped, env, _ = probe(args)
    lines = report(args, rows, skipped, env, started)
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.record:
        args.record.parent.mkdir(parents=True, exist_ok=True)
        args.record.write_text(text, encoding="utf-8")
        print(f"recorded {args.record}", file=sys.stderr)
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
