// Shared type and SVG helpers for the Boofhead brand build.
// Every path in brand/ is generated, so a wordmark never depends on a font
// being installed on the viewer's machine.
import opentype from "opentype.js";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

export const BUILD = dirname(fileURLToPath(import.meta.url));
export const BRAND = resolve(BUILD, "..");

export const FACES = {
  display: "Archivo-Display.ttf",
  bold: "Archivo-Bold.ttf",
  medium: "Archivo-Medium.ttf",
  regular: "Archivo-Regular.ttf",
  mono: "IBMPlexMono-Regular.ttf",
  monoMedium: "IBMPlexMono-Medium.ttf",
};

const loaded = new Map();
export function font(name) {
  if (!loaded.has(name)) {
    loaded.set(name, opentype.parse(readFileSync(resolve(BUILD, "fonts", name)).buffer));
  }
  return loaded.get(name);
}

export function tokens() {
  return JSON.parse(readFileSync(resolve(BRAND, "tokens.json"), "utf8"));
}

/** A text run as one path, baseline at 0 with y running up (negate on use). */
export function run(face, text, size, { tracking = 0 } = {}) {
  const f = font(FACES[face]);
  const s = size / f.unitsPerEm;
  const glyphs = f.stringToGlyphs(text);
  let pen = 0;
  const parts = [];
  glyphs.forEach((g, i) => {
    parts.push(g.getPath(pen, 0, size).toPathData(0));
    pen += g.advanceWidth * s;
    if (glyphs[i + 1]) pen += f.getKerningValue(g, glyphs[i + 1]) * s + tracking;
  });
  return { d: parts.join(""), width: pen, yUp: -1 };
}

/** The advance of a run without building its path. */
export function measure(face, text, size, { tracking = 0 } = {}) {
  const f = font(FACES[face]);
  const s = size / f.unitsPerEm;
  const glyphs = f.stringToGlyphs(text);
  let pen = 0;
  glyphs.forEach((g, i) => {
    pen += g.advanceWidth * s;
    if (glyphs[i + 1]) pen += f.getKerningValue(g, glyphs[i + 1]) * s + tracking;
  });
  return pen;
}

export const round = (n, places = 2) => {
  const k = 10 ** places;
  return Math.round(n * k) / k;
};

export function svg(width, height, body, { bg, title } = {}) {
  const w = round(width), h = round(height);
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" ` +
    `width="${w}" height="${h}" role="img"${title ? ` aria-label="${title}"` : ""}>` +
    (bg ? `<rect width="${w}" height="${h}" fill="${bg}"/>` : "") +
    `${body}</svg>\n`;
}
