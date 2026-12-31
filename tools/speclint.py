#!/usr/bin/env python3
"""Consistency check for the Boofhead documents. Not a compiler.

This is gate G1 from ROADMAP.md. It proves the spec, the grammar, the example
programs, and the code tables do not contradict each other. It does not prove the
language is good, and it does not parse Boofhead.

Limits, stated so the gate is not overread:
  - block braces and match arm lists are not checked for canonical commas
  - the example checks are structural, not a parse
  - the former name scan covers tracked markdown only, and skips gates/
  - a passing run means the documents agree, nothing more
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [
    "SPEC.md", "DESIGN.md", "ROADMAP.md", "README.md", "docs/GUIDE.md", "AGENTS.md",
    "HANDOFF.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "compiler/CONTRACT.md",
    "compiler/DECISIONS.md", "docs/DI-SPIKE.md", "docs/DI-DATA-MIGRATION.md",
]
STATEMENT_KEYWORDS = {
    "let", "set", "if", "while", "for", "match", "ret",
    "break", "cont", "call", "region",
}
ITEM_KEYWORDS = {"use", "const", "struct", "enum", "fn"}
REJECTED_WORDS = {
    "async", "await", "unsafe", "impl", "trait", "dyn", "pub", "mod", "type",
    "loop", "do", "goto", "yield", "defer", "try", "catch", "throw", "new",
    "self", "Self", "static", "extern", "macro", "gen", "var",
}
CLOSERS = {")": "(", "]": "[", "}": "{"}
STALE_NAME = re.compile(r"cairn|\.crn\b", re.IGNORECASE)

failures = []
checks = [0]


def check(ok, label, detail=""):
    checks[0] += 1
    if not ok:
        failures.append(f"{label}: {detail}" if detail else label)


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def tokenize(src):
    out = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c in " \t\n\r":
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if c in "\"'":
            j = i + 1
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == c:
                    j += 1
                    break
                j += 1
            out.append(("LIT", src[i:j]))
            i = j
            continue
        m = re.match(r"->|\.\.|==|!=|<=|>=|<<|>>|\+%|-%|\*%", src[i:])
        if m:
            out.append((m.group(0), m.group(0)))
            i += len(m.group(0))
            continue
        m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", src[i:])
        if m:
            out.append(("ID", m.group(0)))
            i += len(m.group(0))
            continue
        m = re.match(r"[0-9][0-9A-Za-z_.]*", src[i:])
        if m:
            out.append(("NUM", m.group(0)))
            i += len(m.group(0))
            continue
        out.append((c, c))
        i += 1
    return out


def keyword_table(spec):
    m = re.search(
        r"All keywords are reserved and cannot be identifiers\.\n\n```\n(.*?)```",
        spec,
        re.S,
    )
    if not m:
        return set()
    return set(re.findall(r"[a-z]+", m.group(1)))


def grammar_keywords(ebnf):
    body = re.sub(r"\(\*.*?\*\)", "", ebnf, flags=re.S)
    return set(re.findall(r'"([a-z]+)"', body))


def module_table(spec):
    m = re.search(r"### 10\.2 Modules.*?```\n(.*?)```", spec, re.S)
    if not m:
        return set()
    out = set()
    for line in m.group(1).splitlines():
        mm = re.match(r"([a-z]+)\s+\w", line)
        if mm:
            out.add(mm.group(1))
    return out


def spec_functions(spec):
    m = re.search(r"### 10\.2 Modules.*?```\n(.*?)```", spec, re.S)
    if not m:
        return {}
    out = {}
    current = None
    for line in m.group(1).splitlines():
        mm = re.match(r"^([a-z]+)\s+(.*)$", line)
        if mm:
            current = mm.group(1)
            out[current] = []
            rest = mm.group(2)
        elif current is not None and line.strip():
            rest = line.strip()
        else:
            continue
        out[current] += [name.strip() for name in rest.split(",") if name.strip()]
    return out


def guide_functions(guide):
    out = {}
    for line in guide.splitlines():
        mm = re.match(r"\|\s*`([a-z]+)`\s*\|\s*(.*?)\s*\|", line)
        if mm and "`" in mm.group(2):
            out[mm.group(1)] = re.findall(r"`([a-z0-9_]+)`", mm.group(2))
    return out


def check_guide_table(spec, guide):
    want = spec_functions(spec)
    got = guide_functions(guide)
    check(set(got) == set(want), "guide library table modules match SPEC 10.2",
          f"guide only {sorted(set(got) - set(want))}, spec only {sorted(set(want) - set(got))}")
    for module in sorted(want):
        if module in got:
            check(set(got[module]) == set(want[module]),
                  f"guide {module} functions match SPEC 10.2",
                  f"guide only {sorted(set(got[module]) - set(want[module]))}, "
                  f"spec only {sorted(set(want[module]) - set(got[module]))}")


def check_version(spec):
    header = re.search(r"^Version (\S+)\s*$", spec, re.M)
    source = read("selfhost/main.bh")
    built = re.search(r'const version: str = "([^"]+)"', source)
    check(header is not None and built is not None
          and header.group(1) == built.group(1),
          "spec version matches the compiler version",
          f"spec {header.group(1) if header else None}, "
          f"compiler {built.group(1) if built else None}")


def code_tables(spec):
    rows = re.findall(r"\|\s*([EWT]\d{4})\s*\|", spec)
    return rows


def check_keywords(spec, ebnf):
    spec_kw = keyword_table(spec)
    gram_kw = grammar_keywords(ebnf)
    check(len(spec_kw) == 28, "keyword count", f"expected 28, table has {len(spec_kw)}")
    check(
        spec_kw == gram_kw,
        "keyword table matches grammar",
        f"spec only {sorted(spec_kw - gram_kw)}, grammar only {sorted(gram_kw - spec_kw)}",
    )


def check_codes(spec, texts):
    rows = code_tables(spec)
    defined = set(rows)
    check(
        len(rows) == len(defined),
        "no duplicate diagnostic codes",
        str(sorted(c for c in defined if rows.count(c) > 1)),
    )
    cited = set()
    for name, text in texts.items():
        cited |= set(re.findall(r"\b([EWT]\d{4})\b", text))
    missing = sorted(cited - defined)
    check(not missing, "every cited code is defined", str(missing))
    for family in "EWT":
        check(
            any(c.startswith(family) for c in defined),
            f"{family} codes exist in the table",
            "",
        )


def check_subset():
    road = read("ROADMAP.md")
    defined = set(re.findall(r"\|\s*(B0\d{3})\s*\|", road))
    cited = set(re.findall(r"\bB0\d{3}\b", road))
    check(bool(defined), "roadmap defines its subset codes", "")
    check(cited <= defined, "every subset code is defined", str(sorted(cited - defined)))
    check("M0" in road and "M4" in road, "milestone plan present", "")
    m = re.search(r"Included in the library for Boofhead-0: (.*?)\.", road, re.S)
    check(m is not None, "subset library list present", "")
    if m:
        modules = module_table(read("SPEC.md"))
        for name in re.findall(r"`([a-z]+)`", m.group(1)):
            check(name in modules, "subset module is declared", name)


def tracked_markdown():
    """Tracked markdown outside gates/, which holds recorded output, not documents."""
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "*.md"],
        capture_output=True, text=True, check=True,
    ).stdout
    return [p for p in listed.split("\0")
            if p and not p.startswith("gates/") and (ROOT / p).exists()]


def check_stale_names():
    hits = []
    for rel in tracked_markdown():
        for lineno, line in enumerate(read(rel).splitlines(), 1):
            for match in STALE_NAME.finditer(line):
                hits.append(f"{rel}:{lineno}: {match.group(0)}")
    check(not hits, "no stale former name", "; ".join(hits))


def check_examples(modules):
    files = sorted((ROOT / "examples").glob("*.bh"))
    check(bool(files), "examples exist", "")
    for path in files:
        name = path.name
        src = path.read_text(encoding="utf-8")
        toks = tokenize(src)

        check("\t" not in src, f"{name} has no tabs")
        check(src.endswith("\n"), f"{name} ends with a newline")

        words = {v for _, v in toks if _ == "ID"}
        for bad in REJECTED_WORDS & words:
            check(False, f"{name} uses rejected word", bad)

        imported = set(re.findall(r"^use ([a-z.]+);$", src, re.M))
        for qual in re.findall(r"\b([a-z][a-z0-9_]*)\.([a-z][A-Za-z0-9_]*)", src):
            if qual[0] in modules:
                check(qual[0] in imported, f"{name} imports a module it names", qual[0])
        for used in re.findall(r"^use ([a-z.]+);$", src, re.M):
            check(used in modules, f"{name} imports a declared module", used)

        bindings = set(re.findall(
            r"\b([a-z_][a-z0-9_]*)\s*:\s*(?:view\s+|mut\s+)?(?:[A-Za-z_]|\[)", src
        ))
        for lineno, line in enumerate(src.splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            first = re.match(r"[A-Za-z_][A-Za-z0-9_]*|[^A-Za-z0-9_\s]", s).group(0)
            if s.endswith(";"):
                allowed = STATEMENT_KEYWORDS | ITEM_KEYWORDS
                check(
                    first in allowed,
                    f"{name}:{lineno} statement starts with a keyword",
                    first,
                )
            if first == "fn":
                check("->" in s, f"{name}:{lineno} function has a return type")
            if first == "let":
                check(": " in s and " = " in s, f"{name}:{lineno} binding is annotated")
                check(not s.startswith("let mut "), f"{name}:{lineno} binding has no mut")
            if first == "ret":
                check(s != "ret;", f"{name}:{lineno} ret carries a value")
            for op in ("&&", "||", "++", "++", "->>", "::"):
                check(op not in line, f"{name}:{lineno} uses forbidden operator", op)
            for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\.([a-z][A-Za-z0-9_]*)\s*\(", s):
                recv = m.group(1)
                check(
                    recv in modules or recv in bindings,
                    f"{name}:{lineno} method style call on unknown receiver",
                    f"{recv}.{m.group(2)}()",
                )

        stack = []
        for idx, (kind, val) in enumerate(toks):
            if kind in "([":
                stack.append((kind, idx))
            elif kind == "{":
                prev = toks[idx - 1][1] if idx else ""
                before = toks[idx - 2][1] if idx > 1 else ""
                is_literal = bool(re.match(r"^[A-Z]", prev)) and before != "->"
                stack.append(("list" if is_literal else "block", idx))
            elif kind in ")]}":
                check(bool(stack), f"{name} has balanced delimiters", val)
                if not stack:
                    break
                opener, open_idx = stack.pop()
                if opener in "([":
                    check(opener == CLOSERS[kind], f"{name} delimiter kind", val)
                elif opener == "block":
                    check(kind == "}", f"{name} block closes with a brace", val)
                body = toks[open_idx + 1 : idx]
                if body and body[-1][0] == ",":
                    check(False, f"{name} list at token {open_idx} is canonical", "trailing comma")
        check(not stack, f"{name} closes every delimiter")



def run():
    global failures, checks
    failures = []
    checks = [0]

    spec = read("SPEC.md")
    ebnf = read("grammar/boofhead.ebnf")
    texts = {name: read(name) for name in DOCS}
    texts["grammar"] = ebnf
    for path in sorted((ROOT / "examples").glob("*.bh")):
        texts[path.name] = path.read_text(encoding="utf-8")

    check_keywords(spec, ebnf)
    check_codes(spec, texts)
    check_subset()
    modules = module_table(spec)
    check(len(modules) >= 10, "module table parsed", str(sorted(modules)))
    check_guide_table(spec, texts["docs/GUIDE.md"])
    check_version(spec)
    check_examples(modules)
    check_stale_names()

    for name, text in texts.items():
        check("\u2014" not in text, f"{name} has no em dash")

    check(re.search(r"### 10\.7 Recursive", spec) is not None, "section 10.7 exists")
    return checks[0], list(failures)


def selftest():
    cases = [
        ("examples/hello.bh", 'call io.print("hello, boofhead\\n");',
         'call io.print("hello, boofhead\\n",);', "canonical"),
        ("SPEC.md", "An unused `use` is an error", "An unused `use` is an error (E9999)",
         "cited code"),
        ("grammar/boofhead.ebnf", '"while" expr block', '"whilst" expr block', "keyword table"),
        ("examples/hello.bh", "use io;", "use stdio;", "declared module"),
        ("examples/shapes.bh", "fn area(s: Shape) -> i64 {", "fn area(s: Shape) {",
         "return type"),
        ("examples/sum.bh", "let i: u64 = 0;", "let i = 0;", "annotated"),
        ("examples/sum.bh", "  ret total;", "  total;", "statement starts"),
        ("README.md", "# Boofhead", "# Boofhead \u2014 a language", "em dash"),
        ("ROADMAP.md", "Included. Everything in Sections 4 through 11",
         "See B0999. Included. Everything in Sections 4 through 11", "subset code"),
        ("STDLIB.md", "# Boofhead library study", "# Cairn library study", "Cairn"),
        ("STDLIB.md", "the lexer's `is_digit`", "the lexer's `is_digit.crn`", ".crn"),
        ("docs/GUIDE.md", "`read_deadline`, ", "", "guide io functions"),
        ("SPEC.md", "Version 0.2.0\n", "Version 0.2.0-draft\n", "spec version"),
    ]
    missed = 0
    for path, old, new, needle in cases:
        p = ROOT / path
        orig = p.read_text(encoding="utf-8")
        if old not in orig:
            print(f"  MISS setup {path}: {old!r} not found")
            missed += 1
            continue
        p.write_text(orig.replace(old, new, 1), encoding="utf-8")
        try:
            _, fails = run()
        finally:
            p.write_text(orig, encoding="utf-8")
        hit = any(needle in f for f in fails)
        print(f"  {'CAUGHT' if hit else 'MISSED'} {path}: {needle}")
        if not hit:
            missed += 1
    return 1 if missed else 0


def main():
    if "--help" in sys.argv[1:] or "-h" in sys.argv[1:]:
        print("usage: python3 tools/speclint.py [--selftest]")
        print("Consistency check for the Boofhead documents (gate G1).")
        return 0
    if "--selftest" in sys.argv[1:]:
        print("speclint selftest: each mutation must be caught")
        code = selftest()
        total, fails = run()
        print(f"  restored: {total} checks, {len(fails)} failures")
        return code or (1 if fails else 0)

    total, fails = run()
    spec = read("SPEC.md")
    out = []
    out.append(f"speclint: {total} checks, {len(fails)} failures")
    if fails:
        out.append("")
        for f in fails:
            out.append(f"  FAIL {f}")
        print("\n".join(out))
        return 1
    out.append(f"  keywords: {len(keyword_table(spec))}")
    out.append(f"  diagnostic and trap codes: {len(set(code_tables(spec)))}")
    out.append(f"  builtin modules: {len(module_table(spec))}")
    out.append(f"  examples: {len(list((ROOT / 'examples').glob('*.bh')))}")
    out.append(f"  Boofhead-0 subset codes: {len(set(re.findall(r'B0[0-9]{3}', read('ROADMAP.md'))))}")
    out.append("  verdict: documents agree")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
