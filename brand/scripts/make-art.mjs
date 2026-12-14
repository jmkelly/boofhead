// Build the plates and the hero banner. Each file is standalone: no fonts and
// no external references, so it renders the same in a browser, in a README, or
// in a print proof.
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { BRAND, tokens, svg, round } from "./lib.mjs";
import { label, kicker, line, box, hatch, dimension, width } from "./draw.mjs";
import { lockup, B, squaredB } from "./mark.mjs";

const t = tokens();
const c = t.roles.light;
const mono = "mono";
const monoBold = "monoMedium";
const cell = (size) => width(mono, "M", size);

/** Plate frame: header strip, title block, footer line, hairline border. */
function plate({ title, subtitle, fig, body, footerLeft, footerRight, height = 800 }) {
  const W = 1200;
  const parts = [
    box(32, 32, W - 64, height - 64, { stroke: c["border-hairline"], width: 1.5 }),
    kicker("Boofhead specimen", 76, 62, t),
    kicker(fig, 1124, 62, t, { anchor: "end" }),
    line(76, 84, 1124, 84, c["border-hairline"], 1.5),
    label("display", title, 42, 76, 138, { fill: c.ink, tracking: -1 }),
    label("regular", subtitle, 17, 76, 172, { fill: c["ink-muted"] }),
    line(76, height - 88, 1124, height - 88, c["border-hairline"], 1.5),
    label(mono, footerLeft, 12.5, 76, height - 60, { fill: c["ink-muted"] }),
    label(mono, footerRight, 12.5, 1124, height - 60,
      { fill: c["ink-muted"], anchor: "end" }),
  ];
  return svg(W, height, parts.join("") + body, { bg: c.surface, title });
}

// --- FIG. 1: region depth -------------------------------------------------
{
  const inner = c["border-hairline"];
  const green = c.brand;
  const body = [];
  body.push(`<defs>${hatch("section", c["border-subtle"], 9)}${hatch("section-fine", c["border-subtle"], 6)}</defs>`);

  const frames = [[110, 232, 424], [152, 274, 340], [194, 316, 256]];
  frames.forEach(([x, y, s], i) => {
    body.push(box(x, y, s, s, { stroke: inner, width: 1.5 }));
    body.push(box(x, y, 16, 16, { fill: green, opacity: [0.32, 0.6, 1][i] }));
  });

  const [gx, gy, gs] = frames[2];
  body.push(box(gx + 1, gy + 1, gs - 2, gs - 2, { fill: "url(#section)" }));
  body.push(box(312, 452, 56, 56, { fill: green }));

  body.push(kicker("depth", 84, 214, t));
  body.push(line(84, 232, 84, 324, inner, 1.2));
  frames.forEach(([, y], i) => {
    body.push(line(78, y, 90, y, inner, 1.2));
    body.push(label(mono, String(i), 12, 68, y + 4, { fill: c["ink-muted"], anchor: "end" }));
  });

  body.push(line(368, 486, 588, 602, c["ink-muted"], 1.2));
  body.push(label(monoBold, "v : Vec[u8]", 13, 596, 606, { fill: c.ink }));
  body.push(label(mono, "binding at depth 2", 12.5, 596, 624, { fill: c["ink-muted"] }));

  body.push(label(mono, "k <= j", 13.5, 84, 690, { fill: green }));
  body.push(label("regular", "a store needs the value no deeper than the place", 15,
    148, 691, { fill: c["ink-muted"] }));

  const legendX = 700;
  body.push(box(legendX, 219, 22, 22, { stroke: inner, width: 1.2 }));
  body.push(box(legendX + 1, 220, 20, 20, { fill: "url(#section-fine)" }));
  body.push(label("medium", "hatched", 15, legendX + 34, 235, { fill: c.ink }));
  body.push(label(mono, "freed when the region exits", 12.5, legendX + 34, 253,
    { fill: c["ink-muted"] }));
  [
    ["0", "program scope", "lives for the process"],
    ["1", "region block", "frees its own allocations"],
    ["2", "region block", "nests one deeper"],
    ["v", "binding", "written at depth 2"],
  ].forEach(([tag, name, note], i) => {
    const y = 292 + i * 44;
    body.push(box(legendX, y - 15, 22, 22, { stroke: inner, width: 1.2 }));
    body.push(label(mono, tag, 12, legendX + 11, y, { fill: green, anchor: "middle" }));
    body.push(label("medium", name, 15, legendX + 34, y, { fill: c.ink }));
    body.push(label(mono, note, 12.5, legendX + 34, y + 19, { fill: c["ink-muted"] }));
  });

  const code = [
    "while running {",
    "  region {",
    "    let req: Vec[u8] = read_request();",
    "    call handle(req);",
    "  }",
    "}",
  ];
  body.push(line(legendX, 470, 1124, 470, inner, 1.5));
  code.forEach((text, i) => {
    body.push(label(mono, text, 13, legendX, 502 + i * 22, { fill: i === 1 ? green : c.ink }));
  });
  body.push(label(mono, "the region adds one to every depth inside it", 12.5,
    legendX, 662, { fill: c["ink-muted"] }));

  writeFileSync(resolve(BRAND, "art/fig-1-region-depth.svg"), plate({
    title: "Region depth",
    subtitle: "One integer per binding decides whether a store is legal.",
    fig: "Fig. 1",
    body: body.join(""),
    footerLeft: "SPEC 5.3  escape checking",
    footerRight: "boofhead · region memory",
  }));
}

// --- FIG. 2: views last one statement ------------------------------------
{
  const inner = c["border-hairline"];
  const size = 17;
  const adv = cell(size);
  const x0 = 76;
  const textX = x0 + 44;
  const x1 = 700;
  const body = [];

  const cases = [
    { code: "call vec.push(mut v, 10);", mentions: [16], verdict: "accepted",
      note: "The view is alive for this statement only." },
    { code: "let w: []i64 = v;", mentions: [17], verdict: "E0312", bad: true, overrun: true,
      note: "Binding it would require the view to outlive the statement." },
    { code: "call f(mut v, v);", mentions: [11, 14], verdict: "E0402", bad: true,
      note: "Two mentions of one root in the same call." },
  ];

  body.push(kicker("statement", textX, 232, t));
  body.push(kicker("verdict", 1124, 232, t, { anchor: "end" }));

  cases.forEach((k, i) => {
    const y = 286 + i * 120;
    const barY = y + 16;
    const stroke = k.bad ? c.trap : c.brand;
    body.push(label(mono, String(i + 1).padStart(2, "0"), 12.5, x0, y, { fill: c["ink-muted"] }));
    body.push(label(monoBold, k.code, size, textX, y, { fill: k.bad ? c.trap : c.ink }));
    body.push(line(textX, barY, x1, barY, inner, 1.2));

    // One tick per mention of the root, dropping to the statement's bar.
    k.mentions.forEach((at) => {
      const mx = textX + at * adv + adv / 2;
      body.push(line(mx, y + 6, mx, barY, stroke, 1.2));
    });
    body.push(box(textX, barY - 3, x1 - textX, 6, { fill: stroke }));
    if (k.overrun) {
      body.push(box(x1, barY - 3, 84, 6, { fill: stroke, opacity: 0.45 }));
      body.push(line(x1 + 92, barY - 9, x1 + 92, barY + 9, stroke, 1.5));
      body.push(label(mono, "two statements", 12, x1 + 104, barY + 4,
        { fill: c.trap }));
    }
    body.push(label("regular", k.note, 15, textX, y + 46, { fill: c["ink-muted"] }));
    body.push(label(mono, k.verdict, 13, 1124, y, { fill: stroke, anchor: "end" }));
  });

  body.push(dimension(textX, 656, x1, 656, c["ink-muted"]));
  body.push(label(mono, "one statement", 12.5, (textX + x1) / 2, 648,
    { fill: c["ink-muted"], anchor: "middle" }));
  body.push(label("medium", "The view is dead before the next statement begins.",
    16, textX, 696, { fill: c.ink }));

  writeFileSync(resolve(BRAND, "art/fig-2-one-statement.svg"), plate({
    title: "Views last one statement",
    subtitle: "A view cannot be stored, returned, or held across another call.",
    fig: "Fig. 2",
    body: body.join(""),
    footerLeft: "SPEC 5.4  views and aliasing",
    footerRight: "boofhead · one statement",
  }));
}

// --- FIG. 3: every fault is a fixed trap ---------------------------------
{
  const inner = c["border-hairline"];
  const body = [];
  const size = 19;
  const adv = cell(size);
  const text = "trap: T0001 bounds at src/main.bh:42:9 (index 9, len 8)";
  const x0 = 76;
  const baseline = 296;
  const codeAt = text.indexOf("T0001");

  body.push(label(mono, text.slice(0, codeAt), size, x0, baseline, { fill: c.ink }));
  body.push(label(mono, "T0001", size, x0 + codeAt * adv, baseline, { fill: c.trap }));
  body.push(label(mono, text.slice(codeAt + 5), size, x0 + (codeAt + 5) * adv, baseline,
    { fill: c.ink }));
  body.push(line(x0 + codeAt * adv, 305, x0 + (codeAt + 5) * adv, 305, c.trap, 2));

  body.push(label("regular", "One line on stderr, then flush, then exit 101.", 16, x0, 344,
    { fill: c.ink }));
  body.push(label("regular", "A harness reads the code and the exit status, never the prose.",
    15, x0, 374, { fill: c["ink-muted"] }));

  const parts = [
    ["code", "T0001"],
    ["kind", "bounds"],
    ["site", "src/main.bh:42:9"],
    ["detail", "(index 9, len 8)"],
  ];
  body.push(line(x0, 448, 690, 448, inner, 1.5));
  parts.forEach(([name, value], i) => {
    const y = 484 + i * 34;
    body.push(label(mono, name, 12.5, x0, y, { fill: c["ink-muted"] }));
    body.push(label(mono, value, 13.5, x0 + 92, y, { fill: c.ink }));
  });

  body.push(kicker("seven runtime traps", 780, 250, t));
  [
    ["T0001", "index out of range"],
    ["T0002", "integer overflow"],
    ["T0003", "division by zero"],
    ["T0004", "explicit trap"],
    ["T0005", "stack exhausted"],
    ["T0006", "shift amount too large"],
    ["T0007", "float to integer out of range"],
  ].forEach(([code, cause], i) => {
    const y = 300 + i * 42;
    body.push(line(780, y + 12, 1124, y + 12, inner, 1));
    body.push(label(mono, code, 13.5, 780, y, { fill: c.trap }));
    body.push(label("regular", cause, 14.5, 856, y, { fill: c.ink }));
  });

  body.push(line(76, 604, 1124, 604, inner, 1.5));
  [["117", "corpus cases, each pinning a trap line"],
   ["7", "runtime traps, all specified"],
   ["0", "undefined behaviours"]].forEach(([n, note], i) => {
    const x = 76 + i * 350;
    body.push(label("display", n, 40, x, 668, { fill: c.ink, tracking: -0.6 }));
    body.push(label(mono, note, 12, x, 690, { fill: c["ink-muted"] }));
  });

  writeFileSync(resolve(BRAND, "art/fig-3-fixed-trap.svg"), plate({
    title: "Every fault is a fixed trap",
    subtitle: "Not an exception, not a signal, and never undefined behaviour.",
    fig: "Fig. 3",
    body: body.join(""),
    footerLeft: "SPEC 11  traps",
    footerRight: "boofhead · no undefined behaviour",
  }));
}

// --- Hero banner ----------------------------------------------------------
{
  const W = 1600;
  const H = 520;
  const inner = c["border-hairline"];
  const body = [];
  body.push(box(32, 32, W - 64, H - 64, { stroke: inner, width: 1.5 }));
  body.push(kicker("Boofhead · bh-01", 76, 92, t));
  body.push(kicker("brand plate", W - 76, 92, t, { anchor: "end" }));
  body.push(line(76, 116, W - 76, 116, inner, 1.5));
  body.push(line(1104, 116, 1104, H - 32, inner, 1.5));

  const lock = lockup({ size: 132, markInk: c.brand, textInk: c.ink });
  body.push(`<g transform="translate(96 190)">${lock.body}</g>`);
  body.push(label("regular", "A systems language for language models.", 23, 96, 392,
    { fill: c["ink-muted"] }));
  body.push(line(96, 424, 1040, 424, inner, 1.5));
  const facts = ["26 keywords", "no gc", "no unsafe", "0.98s self-compile"];
  let fx = 96;
  facts.forEach((fact, i) => {
    body.push(label(mono, fact, 13.5, fx, 456, { fill: c.ink }));
    fx += width(mono, fact, 13.5);
    if (i < facts.length - 1) {
      body.push(line(fx + 12, 446, fx + 12, 458, inner, 1.2));
      fx += 24;
    }
  });

  // The depth figure, at banner size.
  body.push(`<defs>${hatch("hero-hatch", c["border-subtle"], 9)}</defs>`);
  body.push(label(mono, "k <= j  ·  depth", 12, 1188, 140, { fill: c.brand }));
  const frames = [[1188, 156, 300], [1224, 192, 228], [1260, 228, 156]];
  frames.forEach(([x, y, s], i) => {
    body.push(box(x, y, s, s, { stroke: inner, width: 1.5 }));
    body.push(box(x, y, 15, 15, { fill: c.brand, opacity: [0.32, 0.6, 1][i] }));
  });
  body.push(box(1261, 229, 154, 154, { fill: "url(#hero-hatch)" }));
  body.push(box(1304, 272, 44, 44, { fill: c.brand }));

  writeFileSync(resolve(BRAND, "art/hero.svg"), svg(W, H, body.join(""),
    { bg: c.surface, title: "Boofhead" }));
}

console.log("wrote art/fig-1-region-depth.svg, art/fig-2-one-statement.svg, art/fig-3-fixed-trap.svg, art/hero.svg");

// --- Poster: the trap line, set as a specimen ----------------------------
{
  const W = 1200;
  const H = 1400;
  const inner = c["border-hairline"];
  const body = [];
  body.push(box(40, 40, W - 80, H - 80, { stroke: inner, width: 1.5 }));
  body.push(kicker("Boofhead · bh-01", 120, 150, t));
  body.push(kicker("trap specimen", W - 120, 150, t, { anchor: "end" }));
  body.push(line(120, 184, W - 120, 184, inner, 1.5));

  const size = 62;
  const adv = cell(size);
  const text = "trap: T0001 bounds at";
  const codeAt = text.indexOf("T0001");
  const lines = [
    [text.slice(0, codeAt), c.ink],
    ["T0001", c.trap],
    [text.slice(codeAt + 5), c.ink],
  ];
  let pen = 120;
  lines.forEach(([part, fill]) => {
    body.push(label(mono, part, size, pen, 430, { fill }));
    pen += part.length * adv;
  });
  body.push(label(mono, "src/main.bh:42:9", size, 120, 512, { fill: c.ink }));
  body.push(label(mono, "(index 9, len 8)", size, 120, 594, { fill: c.ink }));

  body.push(label("regular", "One line on stderr, then flush, then exit 101.",
    26, 120, 692, { fill: c["ink-muted"] }));

  body.push(line(120, 768, W - 120, 768, inner, 1.5));
  body.push(label(mono, "seven runtime traps, all specified", 12.5, 120, 820,
    { fill: c["ink-muted"] }));
  [
    ["T0001", "index out of range"], ["T0002", "integer overflow"],
    ["T0003", "division by zero"], ["T0004", "explicit trap"],
    ["T0005", "stack exhausted"], ["T0006", "shift amount too large"],
    ["T0007", "float to integer out of range"],
  ].forEach(([code, cause], i) => {
    const col = i < 4 ? 0 : 1;
    const row = i < 4 ? i : i - 4;
    const x = 120 + col * 460;
    const y = 864 + row * 38;
    body.push(label(mono, code, 13.5, x, y, { fill: c.trap }));
    body.push(label("regular", cause, 15, x + 76, y, { fill: c.ink }));
  });

  const lock = lockup({ size: 132, markInk: c.brand, textInk: c.ink });
  body.push(`<g transform="translate(${round(120 - 132 * 0.14, 2)} 1036)">${lock.body}</g>`);
  body.push(label(mono, "no undefined behaviour", 13, 120, 1300, { fill: c.ink }));
  body.push(label(mono, "SPEC 11 · exit code 101", 13, W - 120, 1300,
    { fill: c["ink-muted"], anchor: "end" }));

  writeFileSync(resolve(BRAND, "art/poster.svg"), svg(W, H, body.join(""),
    { bg: c.surface, title: "Boofhead poster" }));
}
