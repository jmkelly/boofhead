#!/usr/bin/env python3
"""Which process in a build holds the memory.

`getrusage(RUSAGE_CHILDREN)` reports one number for a whole tree, so it cannot say
whether the compiler or the `cc` it spawns carried the peak: `boofhead build
--emit=c` reports 369 MiB, and every byte of it is cc1, not the compiler. This
samples VmHWM, which is a per-process high-water mark, and prints the top four.

    tools/rss.py -- ./boofhead build selfhost/main.bh --emit=asm -o /tmp/out
    tools/rss.py -- cc -O2 -o /tmp/x /tmp/x.c

VmHWM only rises, so a sample every 2 ms over a sub-second phase is enough, and
the last sample is taken after the wait. Nothing is installed and nothing needs a
privilege beyond reading /proc.
"""
import os
import subprocess
import sys
import time


def hwm(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def descendants(root):
    children = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            children.setdefault(int(fields[1]), []).append(int(entry))
        except (OSError, IndexError):
            continue
    seen, stack = [], [root]
    while stack:
        pid = stack.pop()
        seen.append(pid)
        stack.extend(children.get(pid, []))
    return seen


def comm(pid):
    try:
        with open(f"/proc/{pid}/comm") as f:
            return f.read().strip()
    except OSError:
        return "gone"


def main(argv):
    if argv[:1] == ["--"]:
        argv = argv[1:]
    if not argv:
        sys.stderr.write("usage: tools/rss.py -- <command> [args]\n")
        return 2
    proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    peaks, names = {}, {}
    while proc.poll() is None:
        for pid in descendants(proc.pid):
            peak = hwm(pid)
            if peak > peaks.get(pid, 0):
                peaks[pid] = peak
            if pid not in names:
                names[pid] = comm(pid)
        time.sleep(0.002)
    for pid in descendants(proc.pid):
        peaks[pid] = max(peaks.get(pid, 0), hwm(pid))
    ranked = sorted(((mib, names.get(pid, "gone")) for pid, mib in peaks.items()), reverse=True)
    print(f"exit {proc.returncode}, top processes by peak resident set")
    for mib, name in ranked[:4]:
        print(f"  {mib // 1024:5d} MiB  {name}")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
