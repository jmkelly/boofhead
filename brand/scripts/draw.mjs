// Drawing helpers for the plates: type set as paths, hairlines, hatching,
// dimension lines. Everything lands on a 4 unit grid.
import { run, measure, round } from "./lib.mjs";

export function label(face, str, size, x, y, { tracking = 0, fill = "#28241B", anchor = "start", opacity } = {}) {
  const t = run(face, str, size, { tracking });
  const dx = anchor === "end" ? -t.width : anchor === "middle" ? -t.width / 2 : 0;
  return `<g transform="translate(${round(x + dx)} ${round(y)})" fill="${fill}"` +
    `${opacity ? ` opacity="${opacity}"` : ""}><path d="${t.d}"/></g>`;
}

export const width = (face, str, size, tracking = 0) => measure(face, str, size, { tracking });

export function kicker(str, x, y, t, { anchor = "start", fill } = {}) {
  return label("medium", str.toUpperCase(), 12.5, x, y,
    { tracking: 2.4, anchor, fill: fill ?? t.roles.light["ink-muted"] });
}

export const line = (x1, y1, x2, y2, stroke, w = 1.5, extra = "") =>
  `<line x1="${round(x1)}" y1="${round(y1)}" x2="${round(x2)}" y2="${round(y2)}" ` +
  `stroke="${stroke}" stroke-width="${w}"${extra ? ` ${extra}` : ""}/>`;

export const box = (x, y, w, h, { fill = "none", stroke, width: sw = 1.5 } = {}) =>
  `<rect x="${round(x)}" y="${round(y)}" width="${round(w)}" height="${round(h)}" ` +
  `fill="${fill}"${stroke ? ` stroke="${stroke}" stroke-width="${sw}"` : ""}/>`;

export const hatch = (id, stroke, gap = 7) =>
  `<pattern id="${id}" width="${gap}" height="${gap}" patternUnits="userSpaceOnUse" ` +
  `patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="${gap}" ` +
  `stroke="${stroke}" stroke-width="1.1"/></pattern>`;

/** A measure line with ticks at both ends and a label beside it. */
export function dimension(x1, y1, x2, y2, stroke) {
  const vertical = Math.abs(x2 - x1) < 0.5;
  const tick = 7;
  const parts = [line(x1, y1, x2, y2, stroke, 1.2)];
  if (vertical) {
    parts.push(line(x1 - tick, y1, x1 + tick, y1, stroke, 1.2));
    parts.push(line(x2 - tick, y2, x2 + tick, y2, stroke, 1.2));
  } else {
    parts.push(line(x1, y1 - tick, x1, y1 + tick, stroke, 1.2));
    parts.push(line(x2, y2 - tick, x2, y2 + tick, stroke, 1.2));
  }
  return parts.join("");
}

/** Leader line from a point to a short landing shelf, for a callout. */
export function leader(x1, y1, x2, y2, stroke, { shelf = 26, dir = 1 } = {}) {
  return line(x1, y1, x2, y2, stroke, 1.2) + line(x2, y2, x2 + shelf * dir, y2, stroke, 1.2);
}
