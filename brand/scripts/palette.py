#!/usr/bin/env python3
"""Derive the Boofhead palette from one seed and write the token files.

The seed is bottle green, taken from the ink of an Australian school exercise
book: cream paper, a green rule, a red margin. Every colour in brand/ resolves
to a ramp step below. Run this, do not hand-pick a hex.

  python3 brand/scripts/palette.py          report and write tokens
  python3 brand/scripts/palette.py --check  fail when a text pair misses contrast
"""

import json
import sys
from pathlib import Path

BRAND = Path(__file__).resolve().parent.parent

STEPS = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950, 1000]

LIGHTNESS = {50: 0.976, 100: 0.942, 200: 0.876, 300: 0.796, 400: 0.706,
             500: 0.613, 600: 0.521, 700: 0.441, 800: 0.353, 900: 0.263,
             950: 0.205, 1000: 0.155}

CHROMA_SHARE = {50: 0.20, 100: 0.35, 200: 0.55, 300: 0.75, 400: 0.90,
                500: 1.00, 600: 1.00, 700: 1.00, 800: 0.90, 900: 0.75,
                950: 0.62, 1000: 0.50}

# Paper carries a felt, not read, warm tint. A pure gray beside green reads as
# a default, so the spine keeps 0.010 to 0.020 chroma at the paper's hue and
# drops to 0.006 only where a large fill would otherwise look dirty.
NEUTRAL_CHROMA = {50: 0.009, 100: 0.012, 200: 0.014, 300: 0.015, 400: 0.016,
                  500: 0.017, 600: 0.018, 700: 0.019, 800: 0.018, 900: 0.017,
                  950: 0.015, 1000: 0.012}

SEED = {"name": "bottle green", "l": 0.44, "c": 0.082, "h": 158}
PAPER = {"name": "paper", "h": 86}
OXIDE = {"name": "oxide red", "l": 0.475, "c": 0.132, "h": 32}


def oklch_to_linear(l, c, h):
    import math
    hr = math.radians(h)
    a, b = c * math.cos(hr), c * math.sin(hr)
    l_ = l + 0.3963377774 * a + 0.2158037573 * b
    m_ = l - 0.1055613458 * a - 0.0638541728 * b
    s_ = l - 0.0894841775 * a - 1.2914855480 * b
    l3, m3, s3 = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3,
            -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3,
            -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3)


def in_gamut(rgb):
    return all(-1e-4 <= v <= 1 + 1e-4 for v in rgb)


def hex_of(l, c, h):
    """Clamp by lowering chroma, never by clipping a channel."""
    lo, hi = 0.0, c
    if not in_gamut(oklch_to_linear(l, c, h)):
        for _ in range(24):
            mid = (lo + hi) / 2
            if in_gamut(oklch_to_linear(l, mid, h)):
                lo = mid
            else:
                hi = mid
        c = lo
    rgb = [max(0.0, min(1.0, v)) for v in oklch_to_linear(l, c, h)]

    def encode(v):
        return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055

    return "#" + "".join(f"{round(encode(v) * 255):02X}" for v in rgb)


def brand_ramp():
    return {step: hex_of(LIGHTNESS[step], SEED["c"] * CHROMA_SHARE[step], SEED["h"])
            for step in STEPS}


def paper_ramp():
    return {step: hex_of(LIGHTNESS[step], NEUTRAL_CHROMA[step], PAPER["h"])
            for step in STEPS}


def oxide_ramp():
    out = {}
    return {step: hex_of(LIGHTNESS[step], OXIDE["c"] * CHROMA_SHARE[step], OXIDE["h"])
            for step in STEPS}


def luminance(hex_string):
    channel = [int(hex_string[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
              for v in channel]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def build():
    green, paper, oxide = brand_ramp(), paper_ramp(), oxide_ramp()

    light = {
        "surface": paper[50],
        "surface-raised": paper[100],
        "surface-sunken": paper[200],
        "border-subtle": paper[200],
        "border-hairline": paper[300],
        "border-control": paper[500],
        "ink": paper[900],
        "ink-strong": green[900],
        "ink-muted": paper[600],
        "brand": green[700],
        "brand-strong": green[800],
        "action": green[700],
        "action-hover": green[800],
        "action-pressed": green[900],
        "on-action": paper[50],
        "focus": green[500],
        "link": green[800],
        "trap": oxide[600],
        "trap-surface": oxide[100],
    }

    dark = {
        "surface": paper[950],
        "surface-raised": paper[900],
        "surface-sunken": paper[1000],
        "border-subtle": paper[800],
        "border-hairline": paper[700],
        "border-control": paper[500],
        "ink": paper[100],
        "ink-strong": paper[50],
        "ink-muted": paper[300],
        "brand": green[300],
        "brand-strong": green[200],
        "action": green[400],
        "action-hover": green[300],
        "action-pressed": green[200],
        "on-action": paper[950],
        "focus": green[400],
        "link": green[200],
        "trap": oxide[400],
        "trap-surface": oxide[900],
    }

    ramps = {"green": green, "paper": paper, "oxide": oxide}
    return ramps, light, dark


def pairs(light, dark):
    checks = [
        ("light ink on surface", light["ink"], light["surface"], 4.5),
        ("light ink on raised", light["ink"], light["surface-raised"], 4.5),
        ("light muted on surface", light["ink-muted"], light["surface"], 4.5),
        ("light on-action on action", light["on-action"], light["action"], 4.5),
        ("light action on surface", light["action"], light["surface"], 4.5),
        ("light trap on surface", light["trap"], light["surface"], 4.5),
        ("light link on surface", light["link"], light["surface"], 4.5),
        ("light focus on surface", light["focus"], light["surface"], 3.0),
        ("light control border on surface",
         light["border-control"], light["surface"], 3.0),
        ("dark ink on surface", dark["ink"], dark["surface"], 4.5),
        ("dark ink on raised", dark["ink"], dark["surface-raised"], 4.5),
        ("dark muted on surface", dark["ink-muted"], dark["surface"], 4.5),
        ("dark on-action on action", dark["on-action"], dark["action"], 4.5),
        ("dark action on surface", dark["action"], dark["surface"], 4.5),
        ("dark trap on surface", dark["trap"], dark["surface"], 4.5),
        ("dark focus on surface", dark["focus"], dark["surface"], 3.0),
        ("dark control border on surface",
         dark["border-control"], dark["surface"], 3.0),
    ]
    return [(name, a, b, need, contrast(a, b)) for name, a, b, need in checks]


CSS_HEADER = """/* Generated by brand/scripts/palette.py. Seed: bottle green OKLCH(0.44 0.082 158).
   Do not add a colour here that is not a ramp step with a role. */

"""


def write_tokens(ramps, light, dark):
    lines = [CSS_HEADER + ":root {"]
    for name, ramp in ramps.items():
        for step, value in ramp.items():
            lines.append(f"  --{name}-{step}: {value};")
    lines.append("}")
    for selector, roles in ((":root", light), (':root[data-theme="dark"]', dark)):
        lines.append("")
        lines.append(f"{selector} {{")
        for role, value in roles.items():
            lines.append(f"  --{role}: {value};")
        lines.append("}")
    (BRAND / "tokens.css").write_text("\n".join(lines) + "\n", encoding="utf-8")

    data = {
        "seed": SEED,
        "paper": PAPER,
        "oxide": OXIDE,
        "ramps": ramps,
        "roles": {"light": light, "dark": dark},
    }
    (BRAND / "tokens.json").write_text(json.dumps(data, indent=2) + "\n",
                                       encoding="utf-8")


def main():
    ramps, light, dark = build()
    results = pairs(light, dark)
    write_tokens(ramps, light, dark)

    print("ramps")
    header = "  step " + " ".join(f"{name:>9}" for name in ramps)
    print(header)
    for step in STEPS:
        print(f"  {step:4} " + " ".join(f"{ramps[n][step]:>9}" for n in ramps))
    print("\nroles")
    for role in light:
        print(f"  {role:20} {light[role]}   dark {dark[role]}")
    print("\ncontrast")
    misses = 0
    for name, a, b, need, got in results:
        mark = "ok " if got >= need else "LOW"
        if got < need:
            misses += 1
        print(f"  {mark} {name:34} {a} on {b}  {got:5.2f}:1  need {need}")
    print(f"\nwritten: brand/tokens.css, brand/tokens.json ({len(results)} pairs, "
          f"{misses} below target)")

    if "--check" in sys.argv[1:] and misses:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
