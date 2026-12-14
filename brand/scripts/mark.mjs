// The mark and its lockups.
//
// The mark is the letter b squared: the bowl is a square region, the counter a
// square hole, the stem the statement that produced it. It is drawn on the
// same em grid as Archivo Display (1000 units, x-height 526, ascender 724), so
// it stands in for the type's own b inside the wordmark.
import { run, svg, round } from "./lib.mjs";

export const EM = 1000;
export const B = { x: 64, stroke: 173, xh: 526, asc: 724 };
const RIGHT_SIDEBEARING = 40;
const TRACKING = -12;

/** Squared b as one path, em units, y down like opentype's own paths. */
export function squaredB({ x = B.x, stroke = B.stroke, xh = B.xh, asc = B.asc } = {}) {
  const up = (py) => -py;
  const hole = xh - 2 * stroke;
  const outline = [[x, 0], [x + xh, 0], [x + xh, xh], [x + stroke, xh],
                   [x + stroke, asc], [x, asc]];
  const d = `M${outline.map(([px, py]) => `${px} ${up(py)}`).join("L")}Z` +
    `M${x + stroke} ${up(stroke)}H${x + stroke + hole}V${up(xh - stroke)}H${x + stroke}Z`;
  return { d, x, width: xh, height: asc, advance: x + xh + RIGHT_SIDEBEARING };
}

const place = (x, baseline, k, inner) =>
  `<g transform="translate(${round(x)} ${round(baseline)}) scale(${round(k, 5)})">${inner}</g>`;

const markPath = (fill) => `<path fill="${fill}" fill-rule="evenodd" d="${squaredB().d}"/>`;

/** Standalone mark, optically centred in a square. `box` is ink height / size. */
export function markSvg({ size = 100, ink = "#236041", box = 0.84, stroke } = {}) {
  const b = squaredB(stroke ? { stroke } : {});
  const k = (size * box) / b.height;
  const x = (size - b.width * k) / 2 - b.x * k;
  const baseline = (size + b.height * k) / 2;
  return svg(size, size, place(x, baseline, k,
    `<path fill="${ink}" fill-rule="evenodd" d="${b.d}"/>`), { title: "Boofhead" });
}

/** The wordmark: Archivo Display, tight. `size` is the cap of an em. */
export function wordmark({ size = EM, tracking = TRACKING } = {}) {
  const rest = run("display", "boofhead", size, { tracking });
  return { width: rest.width, height: B.asc * (size / EM), body: `<path d="${rest.d}"/>` };
}

/** Horizontal lockup body, origin at its top left. */
export function lockup({ size = 160, markInk = "#236041", textInk = "#28241B",
                         showMark = true, pad = 0.14 } = {}) {
  const wm = wordmark({ size });
  const k = size / EM;
  const markW = showMark ? B.xh * k : 0;
  const gap = showMark ? size * 0.5 : 0;
  const left = size * pad;
  const baseline = left + size * 0.74;
  const body = (showMark
    ? place(left, baseline, markW / B.xh,
        `<g transform="translate(${-B.x} 0)"><path fill="${markInk}" fill-rule="evenodd" d="${squaredB().d}"/></g>`)
    : "") +
    place(left + markW + gap, baseline, 1, `<g fill="${textInk}">${wm.body}</g>`);
  return { body, width: left * 2 + markW + gap + wm.width, height: size * pad * 2 + size * 0.86 };
}

/** Horizontal lockup as a standalone file. */
export function lockupSvg(options = {}) {
  const { body, width, height } = lockup(options);
  return svg(width, height, body, { title: "Boofhead" });
}

/** Stacked lockup for a square thumbnail or a poster. */
export function stackedSvg({ size = 120, markInk = "#236041", textInk = "#28241B" } = {}) {
  const wm = wordmark({ size });
  const markH = size * 1.05;
  const pad = size * 0.34;
  const width = Math.max(wm.width, B.xh * (markH / B.asc)) + pad * 2;
  const baseline = pad + markH + size * 0.36 + size * 0.72;
  const body = place(pad, pad + markH, markH / B.asc,
    `<g transform="translate(${-B.x} 0)"><path fill="${markInk}" fill-rule="evenodd" d="${squaredB().d}"/></g>`) +
    place(pad, baseline, 1, `<g fill="${textInk}">${wm.body}</g>`);
  return svg(width, baseline + size * 0.16, body, { title: "Boofhead" });
}
