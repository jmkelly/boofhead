#!/usr/bin/env python3
"""ripgrep against the Boofhead search tool, on the same bytes twice.

Builds bench/rg/rg.bh with both backends and runs it against `rg -F -n` on one
corpus in two shapes: as the files themselves, and as one concatenated file of
the same size with the same matches. The first shape measures the walk, the
second measures the scan, and the difference between them is per-file overhead.

Output is compared byte for byte before anything is timed.

    python3 tools/rgbench.py
    python3 tools/rgbench.py --pattern uint32_t --runs 7
    python3 tools/rgbench.py --record
    python3 tools/rgbench.py --compiler build/dev   # time a compiler that is not ./boofhead

`--record` writes the report to gates/rg.txt.
"""

import argparse
import os
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "rgbench"
DEVNULL = subprocess.DEVNULL

# 38k paths is about 1.8 MB, over the default 2 MB argument limit once the
# command and environment are counted. A larger stack raises ARG_MAX to 6 MB so
# ripgrep sees the whole list in one process and pays one startup, not two.
STACK = 64 << 20


def big_stack():
    try:
        resource.setrlimit(resource.RLIMIT_STACK, (STACK, STACK))
    except (ValueError, OSError):
        pass


def run(cmd, **kw):
    return subprocess.run(cmd, stdout=kw.pop("stdout", DEVNULL),
                          stderr=kw.pop("stderr", subprocess.PIPE), **kw)


def fail(msg):
    print(f"rgbench: {msg}", file=sys.stderr)
    sys.exit(1)


def build(compiler, name, extra):
    out = BUILD / name
    argv = [str(compiler), "build", str(ROOT / "bench/rg/rg.bh"), *extra,
            "-o", str(out)]
    start = time.perf_counter()
    done = run(argv)
    if done.returncode != 0:
        fail(f"build {name} failed: {done.stderr.decode()[:2000]}")
    return out, time.perf_counter() - start


def file_list(corpus):
    found = run(["find", str(corpus), "-type", "f"], stdout=subprocess.PIPE)
    if found.returncode != 0:
        fail(f"cannot list {corpus}")
    paths = sorted(found.stdout.decode().splitlines())
    if not paths:
        fail(f"no files under {corpus}")
    return paths


def one_file(paths, path):
    """The same bytes and the same matches, in one file instead of many."""
    with path.open("wb") as out:
        for piece in paths:
            with open(piece, "rb") as src:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
    return str(path)


def verify(label, left, right):
    if left != right:
        at = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b),
                  min(len(left), len(right)))
        print(f"  FAIL {label}: output differs at byte {at}", file=sys.stderr)
        print(f"  ours: {left[at:at + 120]!r}", file=sys.stderr)
        print(f"  rg:   {right[at:at + 120]!r}", file=sys.stderr)
        sys.exit(1)


def timed(plan, runs):
    for _, _, argv in plan:
        done = run(argv)
        if done.returncode not in (0, 1):
            fail(f"{argv[0]}: exit {done.returncode}: {done.stderr.decode()[:500]}")
    samples = {key: [] for key, _, _ in plan}
    for _ in range(runs):
        for key, _, argv in plan:
            start = time.perf_counter()
            done = run(argv)
            samples[key].append(time.perf_counter() - start)
    return samples


def mib(n):
    return n / (1 << 20)


class Report:
    def __init__(self, record):
        self.lines = []
        self.record = record

    def say(self, line=""):
        print(line)
        self.lines.append(line)

    def write(self):
        if self.record:
            path = ROOT / "gates" / "rg.txt"
            path.write_text("\n".join(self.lines) + "\n")
            print(f"\nrecorded {path.relative_to(ROOT)}")


def phase(report, title, pattern, listing, paths, nbytes, tools, args):
    boofhead_c, boofhead_native = tools
    common = ["-F", "-n", "--no-heading", "--with-filename", "--text"]
    rg_argv = ["rg", *common, "-j1", "--no-mmap", pattern, *paths]
    rg_mmap = ["rg", *common, "-j1", pattern, *paths]
    rg_par = ["rg", *common, "--no-mmap", pattern, *paths]
    runs = 1 if args.quick else args.runs

    scans = {}
    for mode in ("scan", "fast"):
        for name, tool in (("boofhead-c", boofhead_c), ("boofhead-native", boofhead_native)):
            done = run([str(tool), mode, pattern, listing],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if done.returncode != 0:
                fail(f"{name} {mode} exit {done.returncode}: {done.stderr.decode()[:500]}")
            scans[(mode, name)] = done.stdout
    their = run(rg_argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if their.returncode not in (0, 1):
        fail(f"rg exit {their.returncode}: {their.stderr.decode()[:500]}")
    for (mode, name), out in scans.items():
        verify(f"{name} {mode} against ripgrep", out, their.stdout)
    matches = their.stdout.count(b"\n")

    report.say()
    report.say(f"{title}: {len(paths)} files, {mib(nbytes):.1f} MiB, {matches} matching lines")
    report.say("identical output from rg, boofhead-c and boofhead-native in both strategies")
    opened = run([str(boofhead_c), "io", pattern, listing], stderr=subprocess.PIPE)
    report.say(f"read pass: {opened.stderr.decode().strip()}")

    rows = []
    plan = [
        ("rg", "rg -j1 --no-mmap", rg_argv),
        ("rg-mmap", "rg -j1", rg_mmap),
        ("rg-par", "rg (all cores)", rg_par),
        ("scan", "boofhead scan", [str(boofhead_c), "scan", pattern, listing]),
        ("fast", "boofhead fast", [str(boofhead_c), "fast", pattern, listing]),
    ]
    if not args.quick:
        plan += [
            ("scan-asm", "boofhead scan (asm)",
             [str(boofhead_native), "scan", pattern, listing]),
            ("count", "boofhead count", [str(boofhead_c), "count", pattern, listing]),
            ("fastcount", "boofhead fastcount",
             [str(boofhead_c), "fastcount", pattern, listing]),
            ("copy", "boofhead copy", [str(boofhead_c), "copy", pattern, listing]),
            ("io", "boofhead io", [str(boofhead_c), "io", pattern, listing]),
        ]
    # Alternating every round, so warmup and drift land on every side alike.
    samples = timed(plan, runs)
    for key, label, _ in plan:
        median = statistics.median(samples[key])
        best = min(samples[key])
        spread = (max(samples[key]) - best) / median * 100 if median else 0
        rows.append((key, label, median, best, spread, matches))

    base = {key: median for key, _, median, _, _, _ in rows}["rg"]
    report.say()
    report.say(f"{'tool':20} {'median':>9} {'best':>8} {'spread':>7} {'MiB/s':>8} {'vs rg-j1':>9}")
    for key, label, median, best, spread, count in rows:
        report.say(f"{label:20} {median * 1000:8.1f}ms {best * 1000:7.1f}ms "
                   f"{spread:6.0f}% {mib(nbytes) / median:8.1f} {base / median:8.2f}x")

    t = {key: median for key, _, median, _, _, _ in rows}
    report.say()
    report.say(f"boofhead scan {t['scan'] / base:.2f}x single core rg, boofhead fast "
               f"{t['fast'] / base:.2f}x, rg on all cores {t['rg-par'] / base:.2f}x")
    if not args.quick:
        for key, label in (("scan", "str.find"), ("fast", "first byte")):
            quiet = {"scan": "count", "fast": "fastcount"}[key]
            search = t[quiet] - t["copy"]
            printing = max(0.0, t[key] - t[quiet])
            report.say(f"{label:11} read {t['io'] * 1000:5.0f} ms, "
                       f"copy {(t['copy'] - t['io']) * 1000:4.0f} ms, "
                       f"search {search * 1000:6.0f} ms, print {printing * 1000:4.0f} ms, "
                       f"search alone {mib(nbytes) / search:5.0f} MiB/s")
        report.say(f"rg moves {mib(nbytes) / base:5.0f} MiB/s of read and scan together, "
                   f"{mib(nbytes) / t['io']:5.0f} MiB/s is this tool's read alone")
    return t, base, matches


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/usr/include")
    parser.add_argument("--pattern", default="sockaddr_storage")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--quick", action="store_true", help="one run, no attribution")
    parser.add_argument("--compiler", default=str(ROOT / "boofhead"),
                        help="the compiler to build rg.bh with, default ./boofhead")
    args = parser.parse_args()
    compiler = Path(args.compiler).resolve()

    big_stack()
    BUILD.mkdir(parents=True, exist_ok=True)
    paths = file_list(args.corpus)
    listing = BUILD / "list.txt"
    listing.write_text("\n".join(paths) + "\n")
    nbytes = sum(os.path.getsize(p) for p in paths)

    report = Report(args.record)
    report.say(f"corpus   {args.corpus}, pattern {args.pattern!r}, "
               f"{'1 run' if args.quick else str(args.runs) + ' runs'}, median reported")
    report.say(f"host     {os.uname().machine}, {os.cpu_count()} cores, "
               f"{run(['rg', '--version'], stdout=subprocess.PIPE).stdout.decode().splitlines()[0]}")

    tools = []
    for name in ("rg-c", "rg-native"):
        extra = [] if name == "rg-c" else ["--emit=asm"]
        if args.skip_build and (BUILD / name).exists():
            tools.append((BUILD / name, 0.0))
        else:
            tools.append(build(compiler, name, extra))
    report.say(f"builds   boofhead build {tools[0][1] * 1000:.0f} ms, "
               f"--emit=asm {tools[1][1] * 1000:.0f} ms")
    tools = [t[0] for t in tools]

    tree, _, _ = phase(report, "tree", args.pattern, str(listing), paths,
                       nbytes, tools, args)

    joined = one_file(paths, BUILD / "big.txt")
    big_listing = BUILD / "big.list"
    big_listing.write_text(joined + "\n")
    flat, _, _ = phase(report, "one file", args.pattern, str(big_listing),
                       [joined], nbytes, tools, args)

    report.say()
    if not args.quick:
        report.say(f"tree minus one file: rg {tree['rg'] - flat['rg']:+.3f} s "
                   f"({(tree['rg'] - flat['rg']) / len(paths) * 1e6:+.1f} us per file), boofhead "
                   f"{(tree['scan'] - flat['scan']):+.3f} s, the read path paying for one "
                   f"large buffer instead of many small ones")
        for label, t in (("tree", tree), ("one file", flat)):
            report.say(f"{label:8} search {mib(nbytes) / (t['fastcount'] - t['copy']):5.0f} MiB/s "
                       f"first byte, {mib(nbytes) / (t['count'] - t['copy']):5.0f} MiB/s str.find, "
                       f"rg {mib(nbytes) / t['rg']:5.0f} MiB/s read and scan together")
    report.write()


if __name__ == "__main__":
    main()
