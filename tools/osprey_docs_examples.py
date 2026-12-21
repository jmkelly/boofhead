#!/usr/bin/env python3
"""Extract Osprey website documentation examples and verify manifest coverage.

The primary scope is every flavour-tagged fenced code block in
`src/toolchain/website/src/docs/**/*.md` and `src/toolchain/website/src/status.md`.
Supplementary entries cover the homepage/site data examples, the README example,
and template includes that render as Osprey code blocks.

Usage:
  python3 tools/osprey_docs_examples.py --check
  python3 tools/osprey_docs_examples.py --list
  python3 tools/osprey_docs_examples.py --json

The Osprey checkout defaults to /tmp/opencode/osprey and can be replaced with
--osprey-root. --offline validates the committed manifest and its port files
without requiring the Osprey checkout.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OSP = Path("/tmp/opencode/osprey")
DEFAULT_WEBSITE = Path("src/toolchain/website/src")
DEFAULT_MANIFEST = ROOT / "examples/osprey/manifests/docs.json"

FLAVOUR_TAGS = {"osprey", "osprey-ml", "ospml", "python", "typescript", "ts", "dart"}
FENCE_RE = re.compile(r"^(?P<indent>\s*)(?P<marker>`{3,}|~{3,})\s*(?P<info>[^\s`~]*)(?P<rest>.*)$")
HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.+?)\s*#*\s*$")


def front_matter(text: str) -> tuple[dict[str, str], int]:
    """Return simple front matter key/value pairs and the first body line index."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, 0
    meta: dict[str, str] = {}
    end = 1
    while end < len(lines) and lines[end].strip() != "---":
        key, sep, value = lines[end].partition(":")
        if sep and not lines[end].startswith((" ", "\t")):
            meta[key.strip()] = value.strip().strip('"').strip("'")
        end += 1
    return meta, min(end + 1, len(lines))


def parse_fences(path: Path, text: str) -> list[dict]:
    """Parse markdown fences, respecting four-tilde blocks that contain backticks."""
    meta, body_start = front_matter(text)
    lines = text.splitlines()
    heading = meta.get("title", "")
    blocks: list[dict] = []
    index = 0
    i = body_start
    while i < len(lines):
        line = lines[i]
        hm = HEADING_RE.match(line)
        if hm and i > 0 and not (i > 0 and lines[i - 1].startswith("```")):
            # YouTube headings inside fenced blocks are never reached because of the loop below.
            heading = hm.group("text").strip()
            i += 1
            continue
        fm = FENCE_RE.match(line)
        if not fm:
            i += 1
            continue
        marker = fm.group("marker")
        char = marker[0]
        info = fm.group("info").strip().lower()
        open_line = i + 1
        i += 1
        content: list[str] = []
        while i < len(lines):
            close = re.match(r"^\s*(" + re.escape(char) + r"{" + str(len(marker)) + r",})\s*$", lines[i])
            if close:
                break
            content.append(lines[i])
            i += 1
        if i < len(lines):
            i += 1
        index += 1
        blocks.append(
            {
                "source": path,
                "line": open_line,
                "block_index": index,
                "language": info,
                "heading": heading,
                "content": "\n".join(content),
            }
        )
    return blocks


def excerpt(text: str, limit: int = 140) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped if len(stripped) <= limit else stripped[: limit - 3] + "..."
    return ""


def rel(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


def extract_fenced(osprey_root: Path) -> list[dict]:
    website = osprey_root / DEFAULT_WEBSITE
    docs = website / "docs"
    files = sorted(docs.rglob("*.md")) + [website / "status.md"]
    blocks: list[dict] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for block in parse_fences(path, text):
            if block["language"] not in FLAVOUR_TAGS:
                continue
            source = rel(path, website)
            blocks.append(
                {
                    "id": f"{source}#b{block['block_index']}@L{block['line']}",
                    "kind": "fenced",
                    "scope": "docs",
                    "source": source,
                    "line": block["line"],
                    "block_index": block["block_index"],
                    "language": block["language"],
                    "heading": block["heading"],
                    "excerpt": excerpt(block["content"]),
                }
            )
    return blocks


def read_json_code(path: Path) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_js_const(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"const\s+" + re.escape(name) + r"\s*=\s*`(.*?)`;", text, re.S)
    if not match:
        raise ValueError(f"cannot find const {name} in {path}")
    return match.group(1)


def extract_supplementary(osprey_root: Path) -> list[dict]:
    website = osprey_root / DEFAULT_WEBSITE
    entries: list[dict] = []

    def add_data(source: str, ident: str, language: str, heading: str, text: str, resolved: str | None = None):
        entry = {
            "id": ident,
            "kind": "homepage_data",
            "scope": "supplementary",
            "source": source,
            "line": None,
            "block_index": None,
            "language": language,
            "heading": heading,
            "excerpt": excerpt(text),
        }
        if resolved:
            entry["resolved_source"] = resolved
        entries.append(entry)

    for name, source, heading in [
        ("_data/heroExample.json", "_data/heroExample.json", "Homepage hero example"),
    ]:
        data = read_json_code(website / name)
        for field, language in [("default", "osprey"), ("ml", "osprey-ml"), ("python", "python")]:
            add_data(source, f"{source}#{field}", language, heading, data[field])

    draft = read_json_code(website / "_data/draftExample.json")
    for field, language in [("default", "osprey"), ("ml", "osprey-ml"), ("python", "python")]:
        add_data("_data/draftExample.json", f"_data/draftExample.json#{field}", language, "Draft example", draft[field])

    gpu = website / "_data/gpuExample.js"
    for field in ["tensor", "gpuProduct"]:
        add_data(
            "_data/gpuExample.js",
            f"_data/gpuExample.js#{field}",
            "python",
            "GPT-2 Python-flavor excerpts",
            parse_js_const(gpu, field),
        )

    py_osprey = osprey_root / "src/osprey/examples/python/interop.osp"
    py_flavor = osprey_root / "src/osprey/examples/python/interop.py"
    add_data(
        "_data/pythonInterop.js",
        "_data/pythonInterop.js#osprey",
        "osprey",
        "Python interop source",
        py_osprey.read_text(encoding="utf-8"),
        rel(py_osprey, osprey_root),
    )
    add_data(
        "_data/pythonInterop.js",
        "_data/pythonInterop.js#flavor",
        "python",
        "Python interop Python-flavor module",
        py_flavor.read_text(encoding="utf-8"),
        rel(py_flavor, osprey_root),
    )

    testing_source = osprey_root / "src/osprey/examples/testing/src/checkout.osp"
    testing_tests = osprey_root / "src/osprey/examples/testing/tests/checkout.test.osp"
    add_data(
        "_data/testingExample.js",
        "_data/testingExample.js#source",
        "osprey",
        "Testing example code under test",
        testing_source.read_text(encoding="utf-8"),
        rel(testing_source, osprey_root),
    )
    add_data(
        "_data/testingExample.js",
        "_data/testingExample.js#tests",
        "osprey",
        "Testing example tests",
        testing_tests.read_text(encoding="utf-8"),
        rel(testing_tests, osprey_root),
    )

    include = website / "_includes/checkout-example.njk"
    include_text = include.read_text(encoding="utf-8")
    for block in parse_fences(include, include_text):
        if block["language"] in FLAVOUR_TAGS:
            entries.append(
                {
                    "id": f"_includes/checkout-example.njk#b{block['block_index']}@L{block['line']}",
                    "kind": "resolved_include",
                    "scope": "supplementary",
                    "source": rel(include, website),
                    "used_in": "docs/error-handling.md",
                    "line": block["line"],
                    "block_index": block["block_index"],
                    "language": block["language"],
                    "heading": "Flat pipelines with `use` and `?:`",
                    "excerpt": excerpt(block["content"]),
                }
            )

    readme = osprey_root / "README.md"
    if readme.exists():
        for block in parse_fences(readme, readme.read_text(encoding="utf-8")):
            if block["language"] in FLAVOUR_TAGS:
                entries.append(
                    {
                        "id": f"README.md#b{block['block_index']}@L{block['line']}",
                        "kind": "homepage_data",
                        "scope": "supplementary",
                        "source": "README.md",
                        "line": block["line"],
                        "block_index": block["block_index"],
                        "language": block["language"],
                        "heading": block["heading"],
                        "excerpt": excerpt(block["content"]),
                    }
                )
    return entries


def extract_all(osprey_root: Path) -> list[dict]:
    docs = extract_fenced(osprey_root)
    extra = extract_supplementary(osprey_root)
    ids = [b["id"] for b in docs + extra]
    dupes = sorted({x for x in ids if ids.count(x) > 1})
    if dupes:
        raise ValueError(f"duplicate extracted ids: {dupes}")
    return docs + extra


def check_manifest_offline(manifest_path: Path) -> int:
    """Check the committed manifest's internal consistency and port files."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"osprey-docs-examples: cannot read manifest: {exc}", file=sys.stderr)
        return 1
    blocks = manifest.get("blocks", [])
    ids = [b.get("id") for b in blocks]
    failures: list[str] = []
    if len(set(ids)) != len(ids):
        failures.append("duplicate manifest ids")
    for entry in blocks:
        for field in ("boofhead", "expected_output"):
            value = entry.get(field)
            if value is not None:
                path = Path(value)
                if not path.is_absolute():
                    path = ROOT / path
                if not path.exists():
                    failures.append(f"{entry.get('id')}: missing {field} {value}")
        if entry.get("boofhead") is None and entry.get("expected_output") is not None:
            failures.append(f"{entry.get('id')}: expected_output without boofhead")
    ports = manifest.get("ports", [])
    for name in ports:
        if not (ROOT / "examples/osprey/docs" / name).exists():
            failures.append(f"listed port missing: {name}")
    summary = manifest.get("summary", {})
    by_status: dict[str, int] = {}
    for entry in blocks:
        status = str(entry.get("classification", "unknown"))
        by_status[status] = by_status.get(status, 0) + 1
    if summary.get("total_blocks") != len(blocks):
        failures.append(
            f"summary total_blocks {summary.get('total_blocks')} != {len(blocks)}"
        )
    if summary.get("by_status") != by_status:
        failures.append("summary by_status does not match blocks")
    if summary.get("ports") != len(ports):
        failures.append(f"summary ports {summary.get('ports')} != {len(ports)}")
    if failures:
        for failure in failures:
            print(f"osprey-docs-examples: {failure}", file=sys.stderr)
        return 1
    print(
        f"osprey-docs-examples: {len(blocks)} manifest blocks, "
        f"{len(ports)} ports, offline check covers all"
    )
    return 0


def check_manifest(osprey_root: Path, manifest_path: Path) -> int:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    extracted = extract_all(osprey_root)
    extracted_ids = {b["id"] for b in extracted}
    manifest_ids = [b["id"] for b in manifest.get("blocks", [])]
    manifest_set = set(manifest_ids)
    missing = sorted(extracted_ids - manifest_set)
    extra = sorted(manifest_set - extracted_ids)
    duplicate = sorted({x for x in manifest_ids if manifest_ids.count(x) > 1})
    failures = []
    if missing:
        failures.append(f"missing from manifest ({len(missing)}): " + ", ".join(missing[:8]))
    if extra:
        failures.append(f"not extracted from source ({len(extra)}): " + ", ".join(extra[:8]))
    if duplicate:
        failures.append(f"duplicate manifest ids: {duplicate[:8]}")
    for entry in manifest.get("blocks", []):
        for field in ("boofhead", "expected_output"):
            value = entry.get(field)
            if value is not None:
                path = Path(value)
                if not path.is_absolute():
                    path = ROOT / path
                if not path.exists():
                    failures.append(f"{entry['id']}: missing {field} {value}")
    if failures:
        for failure in failures:
            print(f"osprey-docs-examples: {failure}", file=sys.stderr)
        return 1
    print(f"osprey-docs-examples: {len(extracted)} extracted blocks, manifest covers all")
    return 0


def print_list(osprey_root: Path, manifest_path: Path | None) -> int:
    extracted = extract_all(osprey_root)
    classes = {}
    if manifest_path and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        classes = {b["id"]: b for b in manifest.get("blocks", [])}
    for block in extracted:
        entry = classes.get(block["id"], {})
        status = entry.get("classification", "?")
        print(f"{block['id']:<52} {block['language']:<10} {status:<14} {block['excerpt'][:60]}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--osprey-root", type=Path, default=DEFAULT_OSP)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="verify manifest coverage (default)")
    group.add_argument("--offline", action="store_true", help="check committed manifest and ports without Osprey checkout")
    group.add_argument("--list", action="store_true", help="print extracted blocks and manifest status")
    group.add_argument("--json", action="store_true", help="print extracted blocks as JSON")
    args = parser.parse_args()
    if args.offline:
        return check_manifest_offline(args.manifest)
    if not (args.osprey_root / DEFAULT_WEBSITE).exists():
        print(f"osprey-docs-examples: missing {args.osprey_root / DEFAULT_WEBSITE}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(extract_all(args.osprey_root), indent=2, ensure_ascii=False))
        return 0
    if args.list:
        return print_list(args.osprey_root, args.manifest)
    return check_manifest(args.osprey_root, args.manifest)


if __name__ == "__main__":
    raise SystemExit(main())
