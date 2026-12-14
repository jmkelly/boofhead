// Write the mark, lockups, and favicon. Review them in sheet.html.
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { BRAND, tokens } from "./lib.mjs";
import { markSvg, lockupSvg, stackedSvg } from "./mark.mjs";

const t = tokens();
const { ink, brand: green, surface: paper } = t.roles.light;

writeFileSync(resolve(BRAND, "mark.svg"), markSvg({ ink: green }));
writeFileSync(resolve(BRAND, "mark-ink.svg"), markSvg({ ink }));
writeFileSync(resolve(BRAND, "mark-reverse.svg"), markSvg({ ink: paper }));
writeFileSync(resolve(BRAND, "favicon.svg"), markSvg({ ink: green, box: 0.9, stroke: 190 }));
writeFileSync(resolve(BRAND, "logo.svg"), lockupSvg({ size: 160, markInk: green, textInk: ink }));
writeFileSync(resolve(BRAND, "logo-reverse.svg"),
  lockupSvg({ size: 160, markInk: paper, textInk: paper }));
writeFileSync(resolve(BRAND, "logo-stacked.svg"),
  stackedSvg({ size: 120, markInk: green, textInk: ink }));
