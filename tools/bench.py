#!/usr/bin/env python3
"""Boofhead against C, the same algorithm and the same output in both.

Each benchmark is a pair: `bench/<name>/main.bh` and `bench/<name>/main.c`
build the same way Boofhead and C build anything here. The harness builds both,
compares their stdout byte for byte, then times them in alternating rounds.

Fairness contract:

- Both sides use the same flag set and the same C compiler. Boofhead goes through
  `./boofhead build` (the C emitter) and C through that compiler with
  `-std=gnu11 -O2 -fno-strict-aliasing -lm`. `--cc` names the compiler for both
  sides, so the twin can be `clang` without tilting one side.
- The C twin runs the same algorithm, not an easier one: the region twins use
  `bench/arena.h`, a bump arena with the runtime's 64 KiB chunk policy, and the
  map twin uses the same 32-byte sorted-array node as the Boofhead map runtime.
  The one deliberate difference is checked integer arithmetic: the C twin does
  not check, because that check is the thing the `arith` row measures.
- A run is one process. The number is the median of at least five runs after
  one warm-up, and the sides alternate inside each round so drift lands on both.
- Peak RSS comes from wait4 rusage in `bench/measure.c`. That launcher exists
  because a child forked from a resident parent starts with the parent's pages,
  which would put Python's own footprint under every row. The launcher is
  exec'd small and forks the workload, so the reading is the workload's.
- Nothing is timed until the two outputs are equal.

    python3 tools/bench.py
    python3 tools/bench.py --filter map --runs 7
    python3 tools/bench.py --emit=asm --opt=2 --cc clang --runs 7
    python3 tools/bench.py --record

`--record` writes gates/bench.txt with the machine details, the table, and the
per-side minimum, median, and maximum behind every row.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"
BUILD = ROOT / "build" / "bench"
BOOFHEAD = ROOT / "boofhead"  # replaced by --compiler at startup
LAUNCHER = BUILD / "measure"
SELFHOST = ROOT / "selfhost"
CC_FLAGS = ["-std=gnu11", "-O2", "-fno-strict-aliasing"]
MIN_RUNS = 5


class Failure(Exception):
    """A build or run that did not produce a usable number."""


def run(argv, **kw):
    return subprocess.run([str(a) for a in argv], capture_output=True, **kw)


def fail(msg):
    raise Failure(msg)


# ------------------------------------------------------------------- host


def cpu_model():
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown"


def cc_version(cc):
    done = run([cc, "--version"])
    if done.returncode != 0:
        return "unknown"
    return done.stdout.decode().splitlines()[0]


def host_lines(cc):
    load = " ".join(f"{v:.2f}" for v in os.getloadavg())
    return [
        f"cpu: {cpu_model()}",
        f"nproc: {len(os.sched_getaffinity(0))}",
        f"kernel: {os.uname().release}",
        f"cc: {cc} ({cc_version(cc)})",
        f"load at start: {load}",
    ]


# ---------------------------------------------------------------- building


def build_launcher(cc):
    done = run([cc, "-std=gnu11", "-O2", "-o", LAUNCHER, BENCH / "measure.c"])
    if done.returncode != 0:
        fail(f"cannot build {LAUNCHER.relative_to(ROOT)}:\n"
             f"{done.stderr.decode()}")


def build_pair(name, cc, emit="c", compiler=BOOFHEAD, opt=""):
    crn = BENCH / name / "main.bh"
    c = BENCH / name / "main.c"
    if not c.exists():
        fail(f"{c.relative_to(ROOT)} is missing")
    boofhead_bin = BUILD / f"{name}-boofhead"
    c_bin = BUILD / f"{name}-c"
    boofhead_argv = [compiler, "build", crn, "-o", boofhead_bin, f"--emit={emit}",
                  "--cc", cc]
    if opt:
        boofhead_argv.append(f"--opt={opt}")
    done = run(boofhead_argv)
    if done.returncode != 0:
        fail(f"boofhead build {crn.relative_to(ROOT)}:\n{done.stderr.decode()}")
    done = run([cc, *CC_FLAGS, "-o", c_bin, c, "-lm"])
    if done.returncode != 0:
        fail(f"cc {c.relative_to(ROOT)}:\n{done.stderr.decode()}")
    return boofhead_bin, c_bin


def pair_names():
    names = sorted(p.parent.name for p in BENCH.glob("*/main.bh"))
    if not names:
        fail("no bench/*/main.bh pairs found")
    return names


def verify(name, boofhead_bin, c_bin):
    sides = {}
    for key, argv in (("boofhead", boofhead_bin), ("c", c_bin)):
        done = run([argv])
        if done.returncode != 0:
            fail(f"{name} {key} exited {done.returncode}:\n"
                 f"{done.stderr.decode(errors='replace')}")
        sides[key] = done.stdout
    if sides["boofhead"] != sides["c"]:
        left, right = sides["boofhead"], sides["c"]
        at = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b),
                  min(len(left), len(right)))
        fail(f"{name}: output differs at byte {at}\n"
             f"  boofhead: {left[at:at + 120]!r}\n"
             f"  c:     {right[at:at + 120]!r}")
    return sides["boofhead"].decode(errors="replace").strip()


# --------------------------------------------------------------- measuring


def one(argv):
    """One run through the launcher: seconds of wall time and peak RSS in KiB."""
    start = time.perf_counter()
    done = run([LAUNCHER, *argv])
    elapsed = time.perf_counter() - start
    fields = done.stdout.split()
    if done.returncode == 2 or len(fields) != 2:
        fail(f"measure {argv[0]}: {done.stderr.decode(errors='replace').strip()}")
    rss = int(fields[0])
    code = int(fields[1])
    if code != 0:
        fail(f"{argv[0]} exited {code}")
    return elapsed, rss


def timed_pair(boofhead_bin, c_bin, runs):
    sides = (("boofhead", boofhead_bin), ("c", c_bin))
    for _, argv in sides:
        one([argv])
    seconds = {key: [] for key, _ in sides}
    rss = {key: [] for key, _ in sides}
    for _ in range(runs):
        for key, argv in sides:
            took, kib = one([argv])
            seconds[key].append(took)
            rss[key].append(kib)
    return seconds, rss


def stats(values):
    return {
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
        "spread": (max(values) - min(values)) / statistics.median(values) * 100,
    }


def ms(seconds):
    return seconds * 1000


def mib(kib):
    return kib / 1024


# --------------------------------------------------------------- compiler


def boofhead_input_stats():
    """Lines and bytes of the Boofhead sources `boofhead check selfhost/main.bh` reads."""
    seen = set()
    todo = ["main"]
    lines = 0
    nbytes = 0
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        path = SELFHOST / f"{name}.bh"
        if not path.exists():
            continue
        seen.add(name)
        text = path.read_bytes()
        lines += text.count(b"\n")
        nbytes += len(text)
        todo += re.findall(r"^use ([a-z0-9_]+);", text.decode(), re.M)
    return len(seen), lines, nbytes


def emit_selfhost_c():
    """The C this compiler emits for its own source, without running cc."""
    target = BUILD / "selfhost.c"
    done = subprocess.run(
        [str(BOOFHEAD), "build", "selfhost/main.bh", "-o", str(BUILD / "unused")],
        cwd=str(ROOT),
        env={**os.environ, "BOOFHEAD_KEEP_C": "1", "CC": "true"},
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        fail(f"cannot emit the compiler's C:\n{done.stderr}")
    printed = done.stdout.split()
    if len(printed) != 1:
        fail(f"boofhead build printed {len(printed)} paths, expected one")
    path = Path(printed[0])
    try:
        target.write_bytes((path if path.is_absolute() else ROOT / path).read_bytes())
    except OSError as exc:
        fail(f"cannot read emitted C at {printed[0]}: {exc}")
    text = target.read_bytes()
    return target, text.count(b"\n"), len(text)


def check_control():
    """Prove the check path runs: a broken source must be rejected."""
    broken = BUILD / "broken.bh"
    broken.write_text("fn main() -> i32 {\n  let x: i64 = ;\n  ret 0;\n}\n")
    done = run([BOOFHEAD, "check", broken.relative_to(ROOT)])
    text = done.stderr.decode(errors="replace")
    if done.returncode == 0 or "error[" not in text:
        fail("boofhead check accepted a broken source; the control failed")
    return text.splitlines()[0]


def compiler_rows(args, runs, cc):
    boofhead_files, boofhead_lines, boofhead_bytes = boofhead_input_stats()
    c_path, c_lines, c_bytes = emit_selfhost_c()
    rows = [
        ("compiler: boofhead check selfhost/main.bh",
         [str(BOOFHEAD), "check", str(SELFHOST / "main.bh")],
         boofhead_lines, boofhead_bytes, f"{boofhead_files} files"),
        ("compiler: cc -fsyntax-only generated C",
         [cc, *CC_FLAGS, "-fsyntax-only", str(c_path)],
         c_lines, c_bytes, "1 file"),
    ]
    if args.filter:
        pattern = args.filter.lower()
        rows = [r for r in rows if pattern in r[0].lower()]
    if not rows:
        return None
    sides = {}
    for key, row in enumerate(rows):
        argv = row[1]
        one(argv)
        seconds = []
        rss = []
        for _ in range(runs):
            took, kib = one(argv)
            seconds.append(took)
            rss.append(kib)
        sides[key] = (stats(seconds), stats(rss))
    return rows, sides, check_control()


# ----------------------------------------------------------------- report


class Report:
    def __init__(self, record, record_file="bench.txt"):
        self.console = []
        self.extra = []
        self.record = record
        self.record_file = record_file

    def say(self, line=""):
        print(line)
        self.console.append(line)

    def keep(self, line):
        self.extra.append(line)

    def write(self):
        if not self.record:
            return
        path = ROOT / "gates" / self.record_file
        body = ["bench record", *self.console, "", *self.extra]
        path.write_text("\n".join(body) + "\n")
        print(f"\nrecorded {path.relative_to(ROOT)}")


def table(report, rows, runs):
    width = max(len(name) for name in rows) + 2
    header = (f"{'name':{width}}{'boofhead ms':>10} {'c ms':>9} {'ratio':>8} "
              f"{'boofhead RSS MiB':>15} {'c RSS MiB':>11} {'RSS ratio':>11}")
    report.say(header)
    for name, row in rows.items():
        ctime, cside = row["boofhead"][0], row["c"][0]
        crss, crss_c = row["boofhead"][1], row["c"][1]
        report.say(
            f"{name:{width}}{ms(ctime['median']):9.1f} "
            f"{ms(cside['median']):8.1f} {ctime['median'] / cside['median']:7.2f} "
            f"{mib(crss['median']):14.1f} {mib(crss_c['median']):10.1f} "
            f"{crss['median'] / crss_c['median']:10.2f}")
        report.keep(
            f"{name}: {runs} runs, boofhead {ms(ctime['min']):.1f} / "
            f"{ms(ctime['median']):.1f} / {ms(ctime['max']):.1f} ms "
            f"(spread {ctime['spread']:.1f}%), c {ms(cside['min']):.1f} / "
            f"{ms(cside['median']):.1f} / {ms(cside['max']):.1f} ms "
            f"(spread {cside['spread']:.1f}%), RSS boofhead "
            f"{mib(crss['min']):.1f} / {mib(crss['median']):.1f} / "
            f"{mib(crss['max']):.1f} MiB, c {mib(crss_c['min']):.1f} / "
            f"{mib(crss_c['median']):.1f} / {mib(crss_c['max']):.1f} MiB")
    report.say("ratio is boofhead ms / c ms; RSS ratio is boofhead / c. Above 1 means "
               "Boofhead costs more.")


def compiler_table(report, result, runs):
    rows, sides, control = result
    report.say()
    report.say("compiler workload")
    width = max(len(label) for label, _, _, _, _ in rows) + 2
    report.say(f"{'workload':{width}}{'median ms':>10}{'RSS MiB':>10}"
               f"{'input lines':>13}{'input KiB':>11}")
    for key, (label, _, lines, nbytes, files) in enumerate(rows):
        t, r = sides[key]
        report.say(f"{label:{width}}{ms(t['median']):9.1f} "
                   f"{mib(r['median']):9.1f} {lines:12d} {nbytes // 1024:10d}")
        report.keep(f"{label}: {runs} runs, {ms(t['min']):.1f} / "
                    f"{ms(t['median']):.1f} / {ms(t['max']):.1f} ms "
                    f"(spread {t['spread']:.1f}%), RSS {mib(r['min']):.1f} / "
                    f"{mib(r['median']):.1f} / {mib(r['max']):.1f} MiB, "
                    f"{lines} lines and {nbytes} bytes in {files}")
    report.say("boofhead reads Boofhead sources and stops before code generation; cc "
               "parses the C boofhead-c emits for the same program.")
    report.say(f"check control: broken source rejected, {control}")


def main(argv):
    global BOOFHEAD
    parser = argparse.ArgumentParser(
        description="Time each bench pair and check its output first.")
    parser.add_argument("--filter", default="", metavar="TEXT",
                        help="only names containing TEXT")
    parser.add_argument("--runs", type=int, default=MIN_RUNS, metavar="N",
                        help=f"runs per side (default {MIN_RUNS}, minimum "
                             f"{MIN_RUNS})")
    parser.add_argument("--emit", choices=("c", "asm", "native"), default="c",
                        help="backend for the Boofhead side, default c")
    parser.add_argument("--compiler", default=str(BOOFHEAD), metavar="PATH",
                        help="Boofhead compiler, default ./boofhead")
    parser.add_argument("--cc", default="", metavar="PATH",
                        help="C compiler for both the C twin and Boofhead's own "
                             "build, default cc on PATH")
    parser.add_argument("--opt", default="", metavar="LEVEL",
                        help="pass --opt=LEVEL to the Boofhead side")
    parser.add_argument("--record", action="store_true",
                        help="write gates/bench.txt")
    parser.add_argument("--record-file", default="bench.txt", metavar="NAME",
                        help="file to write under gates/ with --record")
    args = parser.parse_args(argv)
    BOOFHEAD = Path(args.compiler).resolve()
    if args.runs < MIN_RUNS:
        parser.error(f"--runs must be at least {MIN_RUNS}")
    if args.record and args.filter:
        parser.error("--record writes the full suite; leave --filter off")
    if not BOOFHEAD.exists():
        fail(f"{BOOFHEAD} is missing")

    BUILD.mkdir(parents=True, exist_ok=True)
    cc = args.cc or shutil.which("cc") or "cc"
    if not Path(cc).exists() and shutil.which(cc) is None:
        fail(f"no compiler at {cc}")
    cc = shutil.which(cc) or cc
    host = host_lines(cc)
    build_launcher(cc)

    names = pair_names()
    if args.filter:
        names = [n for n in names if args.filter.lower() in n.lower()]
    if not names:
        fail(f"no bench pair matches {args.filter!r}")

    report = Report(args.record, args.record_file)
    report.say(f"command: python3 tools/bench.py {' '.join(argv)}".rstrip())
    report.say(f"bench: {len(names)} pairs, {args.runs} runs each, median, "
               f"1 warm-up, sides alternating")
    opt = f" --opt={args.opt}" if args.opt else ""
    report.say(f"flags: boofhead ./boofhead build --emit={args.emit}{opt}; cc "
               f"{' '.join(CC_FLAGS)} -lm")
    for line in host:
        report.say(line)
    report.say("rss: peak ru_maxrss via bench/measure.c, one process per run")

    rows = {}
    for name in names:
        boofhead_bin, c_bin = build_pair(name, cc, args.emit, BOOFHEAD, args.opt)
        line = verify(name, boofhead_bin, c_bin)
        seconds, rss = timed_pair(boofhead_bin, c_bin, args.runs)
        rows[name] = {
            "boofhead": (stats(seconds["boofhead"]), stats(rss["boofhead"])),
            "c": (stats(seconds["c"]), stats(rss["c"])),
        }
        report.keep(f"{name}: output {line}")
    report.say(f"outputs: {len(names)} of {len(names)} pairs matched byte for "
               f"byte")
    _, floor_rss = one(["/bin/true"])
    report.say(f"rss floor: {mib(floor_rss):.1f} MiB, /bin/true through the same "
               f"launcher")
    report.say()
    table(report, rows, args.runs)

    result = compiler_rows(args, args.runs, cc)
    if result is not None:
        compiler_table(report, result, args.runs)
    report.write()


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Failure as exc:
        print(f"bench: {exc}", file=sys.stderr)
        sys.exit(1)
