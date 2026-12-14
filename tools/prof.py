#!/usr/bin/env python3
"""Symbolise a BOOFHEAD_PROF_OUT sample file against a -no-pie binary.

    cc -O2 -g -no-pie -fno-omit-frame-pointer -fno-strict-aliasing -lm \
       -o /tmp/prof-bin emitted.c tools/prof.c
    BOOFHEAD_PROF_OUT=/tmp/prof.txt /tmp/prof-bin check selfhost/main.bh
    python3 tools/prof.py /tmp/prof-bin /tmp/prof.txt

`tools/prof.c` is the sample producer: it installs SIGPROF on a 0.5 ms timer and
records the interrupted RIP plus the frame chain. There is no perf and no ptrace
attach permission on this host, so this is the sampler.

Reads `nm -n` once, maps each RIP to the enclosing symbol, and prints the top
symbols by self samples with cumulative percentage. Offsets within a symbol are
listed too, so a single hot loop is visible. A sample line holds the interrupted
RIP first and then any captured return addresses, and only the first is used here.
"""
import collections
import subprocess
import sys


def symbols(binary):
    out = subprocess.run(["nm", "-n", "-S", "--defined-only", binary],
                         capture_output=True, text=True, check=True).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        if len(parts) >= 4:
            addr_s, size_s, kind, name = parts[0], parts[1], parts[2], " ".join(parts[3:])
        else:
            # A symbol with no .size prints three fields, not four.
            addr_s, size_s, kind, name = parts[0], "0", parts[1], " ".join(parts[2:])
        if kind.lower() not in ("t", "w"):
            continue
        try:
            addr = int(addr_s, 16)
            size = int(size_s, 16)
        except ValueError:
            continue
        rows.append((addr, addr + size, name))
    rows.sort()
    # Assembly functions carry no .size, so nm reports zero. Give each one the
    # room up to the next symbol: that is exactly the code the sampler sees.
    fixed = []
    for i, (start, end, name) in enumerate(rows):
        if end <= start and i + 1 < len(rows):
            end = rows[i + 1][0]
        if end > start:
            fixed.append((start, end, name))
    return fixed


def lookup(rows, rip):
    lo, hi = 0, len(rows) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        start, end, name = rows[mid]
        if rip < start:
            hi = mid - 1
        elif rip >= end:
            lo = mid + 1
        else:
            return name, rip - start
    return None, 0


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    binary, samples_path = argv[0], argv[1]
    top = 25
    if "--top" in argv:
        top = int(argv[argv.index("--top") + 1])
    rows = symbols(binary)
    total = 0
    per_symbol = collections.Counter()
    per_offset = collections.Counter()
    for line in open(samples_path):
        fields = line.split()
        if not fields:
            continue
        rip = int(fields[0], 16)
        total += 1
        name, off = lookup(rows, rip)
        per_symbol[name or "?"] += 1
        per_offset[(name or "?", off)] += 1
    print(f"samples {total}")
    print(f"{'self%':>6} {'samples':>8}  symbol")
    running = 0
    for name, n in per_symbol.most_common(top):
        running += n
        print(f"{100*n/total:6.2f} {n:8d}  {name}")
    print(f"top {top} cumulative {100*running/total:.1f}%")
    print()
    print(f"{'self%':>6} {'samples':>8}  symbol+offset")
    for (name, off), n in per_offset.most_common(12):
        print(f"{100*n/total:6.2f} {n:8d}  {name}+0x{off:x}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
