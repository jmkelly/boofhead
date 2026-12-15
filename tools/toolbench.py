#!/usr/bin/env python3
"""Original command-line tools against Boofhead equivalents, same work on both sides.

Each row builds a Boofhead tool, checks its output against the original tool, then
times both in alternating rounds through bench/measure.c so peak RSS is the workload's.

For grep, find and disk usage the Boofhead tool walks the real tree with
`os.listdir` and `os.lstat`; no file list or metadata manifest is fed to it. The grep
and find matches are fixed strings because the language has no regex engine. Match
lines are compared as sorted line sets where the tools do not contract an output order.

    python3 tools/toolbench.py
    python3 tools/toolbench.py --runs 7 --record
    python3 tools/toolbench.py --compiler build/dev

`--record` writes gates/toolbench.txt.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "toolbench"
BOOFHEAD = ROOT / "boofhead"
LAUNCHER = BUILD / "measure"
TREE = Path("/usr/include")
GREP_PATTERN = "sockaddr_storage"
FD_PATTERN = "struct"
MIN_RUNS = 5


class Failure(Exception):
    """A build, check, or measurement that could not produce a usable number."""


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


def tool_version(name, flag="--version"):
    path = shutil.which(name)
    if not path:
        return None, "missing"
    done = run([path, flag])
    text = (done.stdout or done.stderr).decode(errors="replace").splitlines()
    return Path(path), text[0].strip() if text else "unknown"


def build_launcher(cc):
    BUILD.mkdir(parents=True, exist_ok=True)
    done = run([cc, "-std=gnu11", "-O2", "-o", LAUNCHER, ROOT / "bench" / "measure.c"])
    if done.returncode != 0:
        fail(f"cannot build {LAUNCHER}:\n{done.stderr.decode()}")


def build_tool(name, compiler, cc):
    out = BUILD / f"bh-{name}"
    argv = [compiler, "build", ROOT / "bench" / name / f"{name}.bh",
            "-o", out, "--cc", cc]
    start = time.perf_counter()
    done = run(argv)
    if done.returncode != 0:
        fail(f"boofhead build bench/{name}/{name}.bh:\n{done.stderr.decode()[:2000]}")
    return out, time.perf_counter() - start


# ------------------------------------------------------------------ corpora


CORPUS_TAG = "toolbench-v1"
JSON_RECORDS = 120000
AWK_LINES = 600000


def make_corpora(directory=None, records=JSON_RECORDS, lines=AWK_LINES,
                 tag=CORPUS_TAG):
    """Deterministic JSON array, NDJSON, and log inputs, cached under build/."""
    directory = Path(directory) if directory is not None else BUILD
    array = directory / "corpus_array.json"
    ndjson = directory / "corpus_ndjson.jsonl"
    log = directory / "corpus_awk.log"
    marker = directory / "corpus.tag"
    expected = f"{tag} {records} {lines}\n"
    if marker.exists() and marker.read_text() == expected and array.exists() \
            and ndjson.exists() and log.exists():
        return array, ndjson, log
    directory.mkdir(parents=True, exist_ok=True)
    rng = random.Random(12345)
    out_records = []
    for i in range(records):
        name = f"user_{i:06d}"
        if i % 997 == 0:
            name += '_"q\\'
        fields = [
            ("id", i),
            ("name", name),
            ("score", rng.randrange(100)),
            ("active", rng.random() < 0.5),
            ("tags", ["alpha" if i % 3 else "beta", "t%d" % (i % 7)]),
            ("meta", {"x": i % 17, "ok": i % 2 == 0, "note": "n"}),
        ]
        rng.shuffle(fields)
        out_records.append("{" + ",".join(
            json.dumps(k) + ":" + json.dumps(v, separators=(",", ":"))
            for k, v in fields) + "}")
    array.write_text("[\n" + ",\n".join(out_records) + "\n]\n")
    ndjson.write_text("".join(record + "\n" for record in out_records))

    rng = random.Random(777)
    with log.open("w") as out:
        for i in range(lines):
            ts = (f"2026-01-{(i // 86400) % 28 + 1:02d}T{(i // 3600) % 24:02d}:"
                  f"{(i // 60) % 60:02d}:{i % 60:02d}")
            host = f"host_{rng.randrange(24):02d}"
            method = ["GET", "POST", "PUT", "DELETE"][i % 4]
            user = f"user_{rng.randrange(400):03d}"
            status = [200, 200, 200, 201, 301, 404, 500, 503][rng.randrange(8)]
            size = rng.randrange(100, 20000)
            out.write(f"{ts},{host},{method},{user},{status},{size}\n")
    marker.write_text(expected)
    return array, ndjson, log


# --------------------------------------------------------------- comparison


def sorted_lines(data):
    return b"".join(sorted(data.splitlines(keepends=True)))


class Pair:
    def __init__(self, key, label, tool_argv, bh_argv, ordered=True, note=""):
        self.key = key
        self.label = label
        self.tool_argv = tool_argv
        self.bh_argv = bh_argv
        self.ordered = ordered
        self.note = note
        self.verified = False
        self.tool_bytes = 0
        self.bh_bytes = 0

    def verify(self):
        tool = run(self.tool_argv)
        bh = run(self.bh_argv)
        if tool.returncode != 0:
            fail(f"{self.label}: {self.tool_argv[0]} exited {tool.returncode}: "
                 f"{tool.stderr.decode(errors='replace')[:400]}")
        if bh.returncode != 0:
            fail(f"{self.label}: boofhead exited {bh.returncode}: "
                 f"{bh.stderr.decode(errors='replace')[:400]}")
        left = tool.stdout if self.ordered else sorted_lines(tool.stdout)
        right = bh.stdout if self.ordered else sorted_lines(bh.stdout)
        if left != right:
            at = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b),
                      min(len(left), len(right)))
            fail(f"{self.label}: output differs at byte {at}\n"
                 f"  tool:     {left[at:at + 120]!r}\n"
                 f"  boofhead: {right[at:at + 120]!r}")
        self.verified = True
        self.tool_bytes = len(tool.stdout)
        self.bh_bytes = len(bh.stdout)
        return tool.stdout, bh.stdout


def measure(argv):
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


def time_pair(pair, runs):
    measure(pair.tool_argv)
    measure(pair.bh_argv)
    t_times, t_rss, b_times, b_rss = [], [], [], []
    for _ in range(runs):
        elapsed, rss = measure(pair.tool_argv)
        t_times.append(elapsed)
        t_rss.append(rss)
        elapsed, rss = measure(pair.bh_argv)
        b_times.append(elapsed)
        b_rss.append(rss)
    return t_times, t_rss, b_times, b_rss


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


class Report:
    def __init__(self, record):
        self.lines = []
        self.record = record

    def say(self, line=""):
        print(line)
        self.lines.append(line)

    def write(self):
        if self.record:
            path = ROOT / "gates" / "toolbench.txt"
            path.write_text("\n".join(self.lines) + "\n")
            print(f"\nrecorded {path.relative_to(ROOT)}")


# ------------------------------------------------------------------- driver


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=MIN_RUNS)
    parser.add_argument("--compiler", default=str(BOOFHEAD))
    parser.add_argument("--cc", default="")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--skip-build", action="store_true")
    args = parser.parse_args()
    if args.runs < MIN_RUNS:
        parser.error(f"--runs must be at least {MIN_RUNS}")

    compiler = Path(args.compiler).resolve()
    if not compiler.exists():
        fail(f"{compiler} is missing")
    cc = args.cc or shutil.which("cc") or "cc"
    cc = shutil.which(cc) or cc
    BUILD.mkdir(parents=True, exist_ok=True)
    build_launcher(cc)

    tools = {}
    versions = {}
    for name, flag in (("rg", "--version"), ("fd", "--version"), ("du", "--version"),
                       ("jq", "--version"), ("gawk", "--version")):
        path, version = tool_version(name, flag)
        tools[name] = path
        versions[name] = version
        if path is None:
            fail(f"{name} is not installed")
    missing = [name for name in ("jaq", "mawk", "dua", "dust")
               if shutil.which(name) is None]
    array, ndjson, log = make_corpora()
    files = sum(1 for _ in TREE.rglob("*"))
    tree_bytes = sum(p.stat().st_size for p in TREE.rglob("*") if p.is_file())
    json_bytes = array.stat().st_size
    log_bytes = log.stat().st_size

    report = Report(args.record)
    report.say(f"command: python3 tools/toolbench.py "
               f"{' '.join(sys.argv[1:])}".rstrip())
    report.say(f"host: {cpu_model()}, {os.cpu_count()} cores, kernel {os.uname().release}, "
               f"load {os.getloadavg()[0]:.2f}")
    report.say(f"cc: {cc} ({run([cc, '--version']).stdout.decode().splitlines()[0]})")
    report.say("versions: " + ", ".join(f"{k} {v}" for k, v in versions.items()))
    if missing:
        report.say("not installed: " + ", ".join(missing))
    report.say(f"tree: {TREE}, {files} entries, {tree_bytes / (1 << 20):.1f} MiB; "
               f"grep pattern {GREP_PATTERN!r}, find pattern {FD_PATTERN!r}")
    report.say(f"json: {JSON_RECORDS} records, {json_bytes / (1 << 20):.1f} MiB array "
               f"and NDJSON; awk: {AWK_LINES} lines, {log_bytes / (1 << 20):.1f} MiB")

    builds = {}
    if args.skip_build:
        for name in ("rg", "fd", "du", "jq", "awk"):
            path = BUILD / f"bh-{name}"
            if not path.exists():
                fail(f"--skip-build has no {path}")
            builds[name] = path
    else:
        total = 0.0
        for name in ("rg", "fd", "du", "jq", "awk"):
            path, seconds = build_tool(name, compiler, cc)
            builds[name] = path
            total += seconds
            report.say(f"build boofhead {name}: {seconds * 1000:.0f} ms")
        report.say(f"build total: {total * 1000:.0f} ms (default C emitter, {cc})")

    rg = str(tools["rg"])
    fd = str(tools["fd"])
    du = str(tools["du"])
    jq = str(tools["jq"])
    gawk = str(tools["gawk"])
    rg_common = ["-F", "-n", "--no-heading", "--with-filename", "--text",
                 "--hidden", "--no-ignore"]
    fd_common = ["-t", "f", "-H", "-I", "-F", "-s", "--color=never"]
    pairs = [
        Pair("grep-j1", "grep tree: rg -j1 --no-mmap",
             [rg, *rg_common, "-j1", "--no-mmap", GREP_PATTERN, str(TREE)],
             [str(builds["rg"]), "tree", GREP_PATTERN, str(TREE)], ordered=False,
             note="both walk /usr/include; fixed string; sorted match lines compared"),
        Pair("grep-par", "grep tree: rg (all cores)",
             [rg, *rg_common, GREP_PATTERN, str(TREE)],
             [str(builds["rg"]), "tree", GREP_PATTERN, str(TREE)], ordered=False,
             note="rg default threads; Boofhead scan uses 24 worker tasks"),
        Pair("find-j1", "find tree: fd -j1",
             [fd, *fd_common, "-j1", FD_PATTERN, str(TREE)],
             [str(builds["fd"]), FD_PATTERN, str(TREE)], ordered=False,
             note="both walk /usr/include; Boofhead uses dirent kinds with an lstat fallback"),
        Pair("find-par", "find tree: fd (default threads)",
             [fd, *fd_common, FD_PATTERN, str(TREE)],
             [str(builds["fd"]), FD_PATTERN, str(TREE)], ordered=False,
             note="fd default threads; Boofhead tool is single-threaded"),
        Pair("du", "disk usage: du -a -B512",
             [du, "-a", "-B512", str(TREE)],
             [str(builds["du"]), str(TREE)], ordered=False,
             note="both walk /usr/include, lstat, and count hardlinked inodes once"),
        Pair("jq-array", "json array: jq -r filter",
             [jq, "-r", '.[] | select(.active and .score >= 50) | "\\(.name) \\(.score)"',
              str(array)],
             [str(builds["jq"]), "array", str(array)], ordered=True),
        Pair("jq-ndjson", "json NDJSON: jq -r filter",
             [jq, "-r", 'select(.active and .score >= 50) | "\\(.name) \\(.score)"',
              str(ndjson)],
             [str(builds["jq"]), "ndjson", str(ndjson)], ordered=True),
        Pair("awk", "log fields: gawk -F, aggregate",
             [gawk, "-F,", '{ n[$2] += 1; total[$2] += $6; if ($5 >= 500) errors++ } '
              'END { PROCINFO["sorted_in"] = "@ind_str_asc"; '
              'for (h in n) printf "%s %d %d\\n", h, n[h], total[h]; '
              'printf "errors %d\\n", errors }', str(log)],
             [str(builds["awk"]), str(log)], ordered=True),
    ]

    for pair in pairs:
        pair.verify()
    report.say(f"outputs: {len(pairs)} of {len(pairs)} pairs matched")

    results = {}
    for pair in pairs:
        results[pair.key] = time_pair(pair, args.runs)

    report.say(f"runs: {args.runs}, median, 1 warm-up, tool then boofhead each round; "
               "RSS from wait4 ru_maxrss through bench/measure.c")
    report.say()
    header = (f"{'workload':34} {'tool ms':>9} {'boofhead ms':>11} {'speedup':>8} "
              f"{'tool MiB':>9} {'bh MiB':>8} {'RAM x':>6}")
    report.say(header)
    for pair in pairs:
        t_times, t_rss, b_times, b_rss = results[pair.key]
        ts, bs = stats(t_times), stats(b_times)
        tr, br = stats(t_rss), stats(b_rss)
        speedup = ts["median"] / bs["median"] if bs["median"] else 0.0
        ramx = tr["median"] / br["median"] if br["median"] else 0.0
        report.say(f"{pair.label:34} {ms(ts['median']):8.1f} "
                   f"{ms(bs['median']):10.1f} {speedup:7.2f}x "
                   f"{mib(tr['median']):8.1f} {mib(br['median']):7.1f} {ramx:5.2f}x")
        report.say(f"    {pair.note}" if pair.note else
                   f"    output bytes: tool {pair.tool_bytes}, boofhead {pair.bh_bytes}")
        report.say(f"    tool min/med/max {ms(ts['min']):.1f}/{ms(ts['median']):.1f}/"
                   f"{ms(ts['max']):.1f} ms (spread {ts['spread']:.1f}%), "
                   f"RSS {mib(tr['min']):.1f}/{mib(tr['median']):.1f}/{mib(tr['max']):.1f} MiB")
        report.say(f"    bh   min/med/max {ms(bs['min']):.1f}/{ms(bs['median']):.1f}/"
                   f"{ms(bs['max']):.1f} ms (spread {bs['spread']:.1f}%), "
                   f"RSS {mib(br['min']):.1f}/{mib(br['median']):.1f}/{mib(br['max']):.1f} MiB")
        results[pair.key] = (ts, bs, tr, br, speedup, ramx)

    report.say()
    report.say("speedup is tool median / boofhead median (>1 means Boofhead is faster); "
               "RAM x is tool RSS / boofhead RSS (>1 means Boofhead uses less).")
    report.say("Raw grep/find/du output order is not compared because the originals do "
               "not fix a path order; sorted line sets are compared.")
    for key, label in (("grep-j1", "grep-j1"), ("find-j1", "find-j1"),
                       ("du", "du"), ("jq-array", "jq-array"),
                       ("jq-ndjson", "jq-ndjson"), ("awk", "awk")):
        ts, bs, tr, br, speedup, ramx = results[key]
        report.say(f"summary {label:10} speedup {speedup:.2f}x tool/bh "
                   f"({ms(ts['median']):.0f} ms vs {ms(bs['median']):.0f} ms), "
                   f"RAM {ramx:.2f}x tool/bh ({mib(tr['median']):.1f} vs "
                   f"{mib(br['median']):.1f} MiB; below 1 means Boofhead uses more)")
    report.say("Boofhead jq/awk stream bounded chunks into reused Bufs with per-record or "
               "per-line regions; Boofhead grep streams per file with a reused line Buf; "
               "Boofhead du reuses key Bufs and retains its seen map and path strings.")
    report.write()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as exc:
        print(f"toolbench: {exc}", file=sys.stderr)
        sys.exit(1)
