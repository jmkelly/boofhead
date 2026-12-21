#!/usr/bin/env python3
"""Verify the committed website-docs comparison manifest and its port files.

Usage:
  python3 tools/comparison_docs.py --check
  python3 tools/comparison_docs.py --list
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "examples" / "comparison" / "manifests" / "docs.json"
DEFAULT_PORTS = ROOT / "examples" / "comparison" / "docs"


def load_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read manifest: {exc}")
    if not isinstance(manifest, dict):
        raise ValueError("manifest top level must be an object")
    return manifest


def check_manifest(manifest_path: Path) -> int:
    """Check the committed manifest's internal consistency and port files."""
    try:
        manifest = load_manifest(manifest_path)
    except ValueError as exc:
        print(f"comparison-docs: {exc}", file=sys.stderr)
        return 1
    blocks = manifest.get("blocks", [])
    if not isinstance(blocks, list):
        print("comparison-docs: blocks must be a list", file=sys.stderr)
        return 1
    ids = [b.get("id") for b in blocks]
    failures: list[str] = []
    if any(not isinstance(ident, str) or not ident for ident in ids):
        failures.append("every block needs a non-empty id")
    if len(set(ids)) != len(ids):
        failures.append("duplicate manifest ids")
    languages: dict[str, int] = {}
    for entry in blocks:
        if not isinstance(entry, dict):
            failures.append("block entry is not an object")
            continue
        language = entry.get("language")
        if isinstance(language, str):
            languages[language] = languages.get(language, 0) + 1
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
    if not isinstance(ports, list):
        failures.append("ports must be a list")
        ports = []
    for name in ports:
        if not isinstance(name, str) or not (DEFAULT_PORTS / name).exists():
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
    if summary.get("by_language") != dict(sorted(languages.items())):
        failures.append("summary by_language does not match blocks")
    if failures:
        for failure in failures:
            print(f"comparison-docs: {failure}", file=sys.stderr)
        return 1
    print(
        f"comparison-docs: {len(blocks)} manifest blocks, "
        f"{len(ports)} ports, check covers all"
    )
    return 0


def print_list(manifest_path: Path) -> int:
    try:
        manifest = load_manifest(manifest_path)
    except ValueError as exc:
        print(f"comparison-docs: {exc}", file=sys.stderr)
        return 1
    for entry in manifest.get("blocks", []):
        print(
            f"{entry.get('id', ''):<52} {entry.get('language', ''):<10} "
            f"{entry.get('classification', '?'):<14} "
            f"{str(entry.get('excerpt', ''))[:60]}"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="verify manifest and ports (default)")
    group.add_argument("--list", action="store_true", help="print manifest blocks")
    args = parser.parse_args()
    if args.list:
        return print_list(args.manifest)
    return check_manifest(args.manifest)


if __name__ == "__main__":
    raise SystemExit(main())
