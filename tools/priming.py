#!/usr/bin/env python3
"""Context priming check for the Boofhead documents.

The priming load is what an agent reads before it can work. This tool keeps the
start path small, gives every document a line budget, and fails on duplicated
prose or a pointer that does not resolve. Run with --selftest to prove each
check can fail.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# path, line budget, role
DOCS = [
    ("AGENTS.md", 60, "agent rules and the document map"),
    ("CHANGELOG.md", 220, "version history and release record"),
    ("HANDOFF.md", 112, "current state, commands, loop traps"),
    ("README.md", 172, "overview for a newcomer"),
    ("docs/GUIDE.md", 300, "teaching guide for a first writer"),
    ("DESIGN.md", 130, "why the language is shaped this way"),
    ("ROADMAP.md", 192, "milestones, gates, Boofhead-0 subset"),
    ("SPEC.md", 1450, "normative language specification"),
    ("CONCURRENCY.md", 440, "concurrency and async study, gates G10 to G20"),
    ("SIMD.md", 200, "vector study, baseline ISA rule, gates S1 to S4"),
    ("TARGETS.md", 170, "target axis, checked artifact, gates X1 to X4"),
    ("PLATFORMS.md", 135, "host setup for Linux, macOS, Windows, and cross builds"),
    ("STDLIB.md", 262, "library scope, measured demand, gates A1 to A4"),
    ("CONTRIBUTING.md", 44, "contributor prerequisites, checks, pull requests"),
    ("SECURITY.md", 15, "vulnerability reporting path"),
    ("docs/OPTIMIZATION-RULES.md", 50, "shared toolbench optimization contract"),
    ("BENCHMARKING.md", 153, "benchmark methods, fast suite, gate cadence"),
    ("docs/COMPARISON.md", 130, "comparison suite, Lean gate, coverage, limits"),
    ("docs/DI-SPIKE.md", 470, "capability-injection spike report: syntax, checks, limits"),
    ("docs/DI-DATA-MIGRATION.md", 190, "data-fixture migration report for default capabilities"),
    ("lean/README.md", 335, "Lean proof gate: models, semantics, runtime, limits"),
    ("compiler/CONTRACT.md", 558, "compiler interfaces, library, C ABI"),
    ("compiler/DECISIONS.md", 172, "live implementation choices"),
    ("selfhost/PORT.md", 235, "boofhead-c interfaces and data model"),
]

START = ["AGENTS.md", "HANDOFF.md", "compiler/DECISIONS.md"]
START_BUDGET = 330
# 5236 was the old ceiling; SPEC.md, the two DI reports, and the v0.2.0 release
# notes add the notes below.
TOTAL_BUDGET = 6100
SHINGLE = 10

failures = []
checks = [0]


def check(ok, label, detail=""):
    checks[0] += 1
    if not ok:
        failures.append(f"{label}: {detail}" if detail else label)


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def line_count(text):
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def prose_blocks(text):
    """Yield prose blocks, one per paragraph or list item, without tables or code."""
    in_fence = False
    block = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            in_fence = not in_fence
            if block:
                yield " ".join(block)
                block = []
            continue
        if in_fence:
            continue
        item = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.*)", line)
        if not line.strip() or line.lstrip().startswith(("|", "#")) or item:
            if block:
                yield " ".join(block)
                block = []
            if item:
                block = [item.group(1)]
            continue
        block.append(line.strip())
    if block:
        yield " ".join(block)


def sentences(path, text):
    out = []
    for block in prose_blocks(text):
        block = re.sub(r"`([^`]*)`", r"\1", block)
        block = re.sub(r"[*_]{1,3}([^*_]+)[*_]{1,3}", r"\1", block)
        for sentence in re.split(r"(?<=[.!?])\s+", block):
            sentence = re.sub(r"\s+", " ", sentence).strip()
            if sentence:
                out.append((path, sentence))
    return out


def words(sentence):
    return re.findall(r"[a-z0-9]+", sentence.lower())


def shingles(word_list):
    return {tuple(word_list[i : i + SHINGLE]) for i in range(len(word_list) - SHINGLE + 1)}


def duplicate_prose(texts):
    seen = {}
    cross = {}
    within = {}
    for path, text in texts.items():
        local = {}
        for _, sentence in sentences(path, text):
            normalized = " ".join(words(sentence))
            if len(normalized.split()) >= SHINGLE:
                if normalized in local:
                    within.setdefault(normalized, []).append(path)
                local[normalized] = sentence
            for shingle in shingles(words(sentence)):
                if shingle in seen and seen[shingle][0] != path:
                    other, other_sentence = seen[shingle]
                    pair = tuple(sorted((other, path)))
                    key = (pair, normalized)
                    cross.setdefault(key, (other_sentence, sentence))
                else:
                    seen.setdefault(shingle, (path, sentence))
    return cross, within


def referenced_paths(text):
    text = re.sub(r"https?://\S+", " ", text)
    return set(re.findall(r"(?<![\w/])((?:[\w.-]+/)*[\w.-]+\.md)\b", text))


def resolves(doc, target):
    return (ROOT / doc).parent.joinpath(target).exists() or (ROOT / target).exists()


def repo_documents():
    """Tracked and untracked-but-not-ignored markdown, as git sees the tree."""
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others",
         "--exclude-standard", "*.md"],
        capture_output=True, text=True, check=True,
    )
    # eval/tasks/*/task.md, eval/par-tasks/*/task.md, and eval/manual.md are
    # solver input, not maintained documents: they have no budget here, are never
    # cited from the start set, and are copied into a workspace.
    # eval/check_manual.py holds the manual's budget. READMEs under examples/
    # are local notes beside runnable ports; docs/COMPARISON.md is the
    # maintained summary of the comparison suite.
    return {path for path in result.stdout.split("\0")
            if path and not path.startswith(("eval/tasks/", "eval/par-tasks/", "examples/"))
            and path != "eval/manual.md"}


def run():
    global failures, checks
    failures = []
    checks = [0]

    registered = {path for path, _, _ in DOCS}
    found = repo_documents()
    check(found == registered, "every document is registered", str(sorted(found ^ registered)))

    texts = {}
    for path, budget, _ in DOCS:
        file = ROOT / path
        check(file.exists(), "document exists", path)
        if not file.exists():
            continue
        text = read(path)
        texts[path] = text
        lines = line_count(text)
        check(lines <= budget, f"{path} within {budget} lines", str(lines))

    total = sum(line_count(text) for text in texts.values())
    check(total <= TOTAL_BUDGET, f"all documents within {TOTAL_BUDGET} lines", str(total))

    start_lines = sum(line_count(texts.get(path, "")) for path in START)
    check(start_lines <= START_BUDGET, f"start path within {START_BUDGET} lines", str(start_lines))

    agents = texts.get("AGENTS.md", "")
    for path, _, _ in DOCS:
        if path == "AGENTS.md":
            continue
        check(path in agents, "document is named in AGENTS.md", path)

    for path, text in texts.items():
        for target in referenced_paths(text):
            if "skills/" in target:
                continue
            check(resolves(path, target), f"{path} points at a missing document", target)
        stale = re.findall(r"[\w./-]+\.md:\d+", text)
        check(not stale, f"{path} cites a line number that will drift", str(stale))

    cross, within = duplicate_prose(texts)
    for (pair, _), (first, second) in list(cross.items())[:12]:
        check(False, "cross-document prose is not duplicated",
              f"{pair[0]} and {pair[1]}: {first[:70]!r} / {second[:70]!r}")
    if not cross:
        check(True, "cross-document prose is not duplicated")
    for sentence, paths in within.items():
        check(False, f"{paths[0]} repeats a sentence", sentence[:80])
    if not within:
        check(True, "no document repeats a sentence")

    return {
        "checks": checks[0],
        "failures": list(failures),
        "texts": texts,
        "start_lines": start_lines,
        "total_lines": total,
        "cross": len(cross),
        "within": len(within),
    }


def selftest():
    cases = [
        ("README.md", None, "filler\n" * 100, "within", "budget"),
        ("AGENTS.md", "DESIGN.md", None, "named in AGENTS", "document map"),
        ("README.md", None, "See MISSING.md for the rule.", "missing document", "pointer"),
        ("README.md", None, "See SPEC.md:12 for the rule.", "line number", "line citation"),
    ]
    missed = 0
    for path, drop, append, needle, label in cases:
        target = ROOT / path
        original = target.read_text(encoding="utf-8")
        try:
            if drop:
                mutated = original.replace(drop, "SOMEWHERE.md", 1)
            else:
                mutated = original + "\n\n" + append
            target.write_text(mutated, encoding="utf-8")
            result = run()
            hit = any(needle in failure for failure in result["failures"])
        finally:
            target.write_text(original, encoding="utf-8")
        print(f"  {'CAUGHT' if hit else 'MISSED'} {path}: {label}")
        if not hit:
            missed += 1

    # Duplicate a real sentence from another document so the case cannot rot.
    design = [sentence for _, sentence in sentences("DESIGN.md", read("DESIGN.md"))
              if len(words(sentence)) >= SHINGLE]
    if design:
        target = ROOT / "README.md"
        original = target.read_text(encoding="utf-8")
        try:
            target.write_text(original + "\n\n" + design[0] + "\n", encoding="utf-8")
            hit = any("duplicated" in failure for failure in run()["failures"])
        finally:
            target.write_text(original, encoding="utf-8")
        print(f"  {'CAUGHT' if hit else 'MISSED'} README.md: duplicate prose")
        if not hit:
            missed += 1

    extra = ROOT / "EXTRA.md"
    try:
        extra.write_text("# Extra\n", encoding="utf-8")
        hit = any("unregistered" in failure or "registered" in failure
                  for failure in run()["failures"])
    finally:
        extra.unlink(missing_ok=True)
    print(f"  {'CAUGHT' if hit else 'MISSED'} EXTRA.md: unregistered document")
    if not hit:
        missed += 1
    return 1 if missed else 0


def main():
    if "--help" in sys.argv[1:] or "-h" in sys.argv[1:]:
        print("usage: python3 tools/priming.py [--selftest]")
        print("Context priming check for the Boofhead documents.")
        return 0
    if "--selftest" in sys.argv[1:]:
        print("priming selftest: each mutation must be caught")
        code = selftest()
        result = run()
        print(f"  restored: {result['checks']} checks, {len(result['failures'])} failures")
        return code or (1 if result["failures"] else 0)

    result = run()
    tokens = sum(len(result["texts"].get(path, "")) for path in START) // 4
    out = ["context priming"]
    out.append(f"  {'document':24} {'lines':>5} {'budget':>6}")
    for path, budget, role in DOCS:
        lines = line_count(result["texts"].get(path, ""))
        out.append(f"  {path:24} {lines:5} {budget:6}  {role}")
    out.append(f"  start path: {result['start_lines']} lines, "
               f"about {tokens} tokens, budget {START_BUDGET}")
    out.append(f"  all documents: {result['total_lines']} lines, budget {TOTAL_BUDGET}")
    out.append(f"  duplication: {result['cross']} cross-document, {result['within']} within a document")
    out.append(f"  checks: {result['checks']}, failures: {len(result['failures'])}")
    if result["failures"]:
        out.append("")
        for failure in result["failures"]:
            out.append(f"  FAIL {failure}")
        print("\n".join(out))
        return 1
    out.append("  verdict: start path within budget, one owner per fact")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
