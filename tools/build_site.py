#!/usr/bin/env python3
"""Stage the Boofhead GitHub Pages site into _site/.

The handwritten pages live in site/. Fonts, palette, marks, and specimen
plates are copied from brand/ so the published site cannot drift from the
brand build. Run tools/build_site.py, then serve _site/ locally with
`python3 -m http.server -d _site`.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
BRAND = ROOT / "brand"

PAGES = ("index.html", "styles.css", "site.js")
BRAND_FILES = (
    "tokens.css",
    "logo.svg",
    "logo-reverse.svg",
    "logo-stacked.svg",
    "mark.svg",
    "mark-ink.svg",
    "mark-reverse.svg",
    "favicon.svg",
    "favicon-32.png",
    "favicon-180.png",
)
ART_FILES = ("*.svg", "*.png")


class Refs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag, attrs) -> None:
        for name, value in attrs:
            if name in ("href", "src") and value:
                self.refs.append(value)


def check_local_refs(page: Path, out: Path) -> None:
    parser = Refs()
    parser.feed(page.read_text(encoding="utf-8"))
    for ref in parser.refs:
        if ref.startswith(("#", "http://", "https://", "mailto:")):
            continue
        clean = ref.split("#", 1)[0].split("?", 1)[0]
        if not (out / clean).exists():
            raise SystemExit(f"build_site: {page.name} references missing {ref!r}")


def check_css_refs(css: Path, out: Path) -> None:
    text = css.read_text(encoding="utf-8")
    for match in re.finditer(r'url\("?([^")]+)"?\)', text):
        ref = match.group(1)
        if ref.startswith(("data:", "http://", "https://")):
            continue
        if not (out / ref).exists():
            raise SystemExit(f"build_site: {css.name} references missing {ref!r}")


def safe_out(raw: str) -> Path:
    out = Path(raw)
    if not out.is_absolute():
        out = ROOT / out
    resolved = out.resolve()
    protected = {ROOT.resolve(), SITE.resolve(), BRAND.resolve()}
    if resolved in protected or resolved in ROOT.resolve().parents:
        raise SystemExit(f"build_site: refusing to clean {out}")
    return resolved


def build(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    for name in PAGES:
        shutil.copy2(SITE / name, out / name)

    # The generated brand sheet uses fonts/ and art/ relative to its own root.
    shutil.copy2(BRAND / "sheet.html", out / "brand.html")

    for name in BRAND_FILES:
        shutil.copy2(BRAND / name, out / name)

    fonts = out / "fonts"
    fonts.mkdir()
    for source in sorted((BRAND / "fonts").iterdir()):
        if source.is_file():
            shutil.copy2(source, fonts / source.name)

    art = out / "art"
    art.mkdir()
    for pattern in ART_FILES:
        for source in sorted((BRAND / "art").glob(pattern)):
            shutil.copy2(source, art / source.name)

    check_local_refs(out / "index.html", out)
    check_css_refs(out / "styles.css", out)
    check_css_refs(out / "tokens.css", out)

    files = sorted(path for path in out.rglob("*") if path.is_file())
    total = sum(path.stat().st_size for path in files)
    print(f"build_site: staged {len(files)} files, {total / 1024:.0f} KiB in {out}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="_site", help="output directory (default: _site)")
    args = parser.parse_args()

    missing = [name for name in PAGES if not (SITE / name).exists()]
    missing += [name for name in BRAND_FILES if not (BRAND / name).exists()]
    if missing:
        raise SystemExit(f"build_site: missing source files: {', '.join(missing)}")

    build(safe_out(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
