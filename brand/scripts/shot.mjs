// Screenshot a local page or SVG: node shot.mjs <in> <out.png> [width] [height|auto] [scale]
// Width and height are CSS pixels; scale 2 gives a retina capture.
import { chromium } from "playwright";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const [, , input, output, width = "1440", height = "auto", scale = "2"] = process.argv;
if (!input || !output) {
  console.error("usage: node shot.mjs <in.html|in.svg> <out.png> [w] [h|auto] [scale]");
  process.exit(2);
}

const executablePath = process.env.CHROME ?? "/usr/bin/chromium";
const browser = await chromium.launch({ executablePath });
const page = await browser.newPage({
  viewport: { width: Number(width), height: height === "auto" ? 900 : Number(height) },
  deviceScaleFactor: Number(scale),
});

const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));

await page.goto(pathToFileURL(resolve(input)).href, { waitUntil: "networkidle" });
await page.evaluate(() => document.fonts.ready);
await page.screenshot({
  path: resolve(output),
  fullPage: height === "auto",
  ...(height === "auto" ? {} : { clip: undefined }),
});

const box = await page.evaluate(() => ({
  scrollW: document.documentElement.scrollWidth,
  clientW: document.documentElement.clientWidth,
  scrollH: document.documentElement.scrollHeight,
}));
await browser.close();

console.log(JSON.stringify({ out: output, box, errors }, null, 2));
if (errors.length) process.exit(1);
