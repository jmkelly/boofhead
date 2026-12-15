// Build the brand sheet and the social card. Both read the tokens and the
// generated SVGs, so they never drift from the assets.
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { BRAND, BUILD, tokens } from "./lib.mjs";

const t = tokens();
const { light: L, dark: D } = t.roles;
const ramps = t.ramps;
const tokenCss = readFileSync(resolve(BRAND, "tokens.css"), "utf8");

const inline = (path, { attr = "" } = {}) => readFileSync(resolve(BRAND, path), "utf8")
  .replace(/<\?xml[^>]*>/, "")
  .replace(/width="[\d.]+" height="[\d.]+"/, "")
  .replace("<svg ", `<svg ${attr} `);

const markSource = readFileSync(resolve(BRAND, "mark.svg"), "utf8");
const variant = (kind) => {
  const fill = 'fill="#236041"';
  const map = {
    rotate: fill,
    bubble: fill,
    offramp: `fill="${L.trap}"`,
    outline: `fill="none" stroke="${L.brand}" stroke-width="26" stroke-linejoin="miter"`,
  };
  return markSource
    .replace(/<svg [^>]*>/, '<svg x="0" y="0" style="width:56px;height:56px;display:block">')
    .replace(fill, map[kind]);
};

const swatches = (name) => Object.entries(ramps[name]).map(([step, hex]) =>
  `<div class="sw">
     <div class="chip" style="background:${hex}"></div>
     <div class="swi"><span>${step}</span><code>${hex}</code></div>
   </div>`).join("");

const roleRows = Object.keys(L).map((role) =>
  `<tr><th>${role.replace(/-/g, " ")}</th>
     <td><span class="dot" style="background:${L[role]}"></span><code>${L[role]}</code></td>
     <td><span class="dot" style="background:${D[role]}"></span><code>${D[role]}</code></td>
   </tr>`).join("");

const page = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Boofhead brand system</title>
<style>
@font-face { font-family: Archivo; src: url("fonts/archivo.woff2") format("woff2");
  font-weight: 100 900; font-display: swap; }
@font-face { font-family: Plex Mono; src: url("fonts/plex-mono-400.woff2") format("woff2");
  font-weight: 400; font-display: swap; }
@font-face { font-family: Plex Mono; src: url("fonts/plex-mono-500.woff2") format("woff2");
  font-weight: 500; font-display: swap; }
${tokenCss}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0; background: var(--surface); color: var(--ink);
  font: 400 16.5px/1.56 Archivo, system-ui, sans-serif;
  font-optical-sizing: auto; text-rendering: optimizeLegibility;
  background-image: radial-gradient(circle at 30% 10%, rgba(35,96,65,.045), transparent 60%);
}
.wrap { max-width: 1180px; margin: 0 auto; padding: 0 32px 120px; }
a { color: var(--link); text-decoration-thickness: 1px; text-underline-offset: 3px; }
code, .mono { font-family: "Plex Mono", ui-monospace, monospace; font-size: .92em; }
h1, h2, h3 { margin: 0; font-weight: 800; letter-spacing: -.022em; line-height: 1.02; }
h1 { font-size: clamp(44px, 7vw, 76px); max-width: 15ch; }
h2 { font-size: clamp(26px, 3.4vw, 38px); }
h3 { font-size: 20px; letter-spacing: -.012em; line-height: 1.2; }
p { margin: 0 0 16px; max-width: 64ch; }
.lead { font-size: 20px; line-height: 1.5; max-width: 58ch; color: var(--ink); }
.muted { color: var(--ink-muted); }
.label { font-family: "Plex Mono", monospace; font-size: 11.5px; letter-spacing: .18em;
  text-transform: uppercase; color: var(--ink-muted); }
.rule { height: 1px; background: var(--border-hairline); border: 0; margin: 0; }
section { padding: 72px 0 0; }
.sec-head { display: grid; grid-template-columns: 96px 1fr; gap: 24px;
  border-top: 1px solid var(--border-hairline); padding-top: 18px; margin-bottom: 36px; }
.sec-head .label { padding-top: 8px; }
.grid { display: grid; gap: 32px; }
.g2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.g3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.stack > * + * { margin-top: 18px; }
.mark-lock { max-width: 780px; }
.mark-lock svg { width: 100%; height: auto; display: block; }

.swatches { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 6px; }
.sw { display: flex; flex-direction: column; gap: 8px; }
.chip { height: 66px; border: 1px solid rgba(40,36,27,.14); }
.swi { display: flex; flex-direction: column; gap: 2px; }
.swi span { font-family: "Plex Mono", monospace; font-size: 11px; color: var(--ink-muted); }
.swi code { font-size: 10.5px; letter-spacing: -.01em; color: var(--ink); }

table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 9px 12px 9px 0; vertical-align: baseline;
  border-bottom: 1px solid var(--border-subtle); font-weight: 400; }
thead th { font-family: "Plex Mono", monospace; font-size: 11px; letter-spacing: .16em;
  text-transform: uppercase; color: var(--ink-muted); border-bottom-color: var(--border-hairline); }
tbody th { font-weight: 600; }
td code { font-size: 12px; }
.dot { display: inline-block; width: 12px; height: 12px; margin-right: 8px;
  border: 1px solid rgba(40,36,27,.18); vertical-align: -1px; }

.spec { border: 1px solid var(--border-hairline); padding: 28px 30px; }
.spec .big { font-weight: 800; letter-spacing: -.03em; line-height: .9;
  font-size: clamp(40px, 7vw, 68px); }
.panel { padding: 34px 32px 24px; display: grid; gap: 26px; }
.lockbox svg { width: 100%; height: auto; display: block; }
.pl { font-size: 11.5px; color: var(--ink-muted); letter-spacing: .02em; }
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px; }
.tile { border: 1px solid var(--border-subtle); padding: 20px; display: grid; gap: 12px;
  justify-items: start; background: var(--surface-raised); }
.tile svg { width: 56px; height: 56px; }
.tile span { font-family: "Plex Mono", monospace; font-size: 11px; letter-spacing: .12em;
  text-transform: uppercase; color: var(--trap); }
.tile .ok { color: var(--brand); }
.plates img, .plates svg { width: 100%; height: auto; display: block; }
.plate { background: var(--surface); }
.plate + .plate { margin-top: 28px; }
figcaption { display: flex; gap: 16px; padding: 12px 2px; font-size: 13.5px; color: var(--ink-muted); }
figcaption b { color: var(--ink); font-weight: 600; }
.voice td:nth-child(2) { color: var(--brand-strong); }
.voice td:nth-child(3) { color: var(--trap); }
footer { margin-top: 96px; padding-top: 20px; border-top: 1px solid var(--border-hairline); }
.kv { display: grid; grid-template-columns: 180px 1fr; gap: 8px 24px; font-size: 14px; }
.kv dt { color: var(--ink-muted); font-family: "Plex Mono", monospace; font-size: 12px; }
@media (max-width: 860px) {
  .swatches { grid-template-columns: repeat(6, minmax(0, 1fr)); }
  .g2, .g3, .tiles { grid-template-columns: 1fr; }
  .sec-head { grid-template-columns: 1fr; gap: 8px; }
  .kv { grid-template-columns: 1fr; }
}
</style>
</head>
<body>
<div class="wrap">

<header style="padding-top:56px">
  <div class="label">Boofhead · brand system · BH-01</div>
  <div style="margin-top:26px" class="mark-lock">${inline("logo.svg")}</div>
  <p class="lead" style="margin-top:34px">A systems language for language models. Static safety,
  no garbage collector, and the same answer every time.</p>
  <div class="rule" style="margin-top:44px"></div>
</header>

<section>
  <div class="sec-head"><div class="label">01</div><div>
    <h2>Point of view</h2></div></div>
  <p class="lead">For a model that has to write a correct systems program in one pass, Boofhead is
  the systems language that checks every binding inside one statement and turns every fault into a
  fixed trap, because a shallow checker can be reasoned about and a shallow language can be held in
  one context window.</p>
  <div class="grid g3" style="margin-top:34px">
    <div class="stack"><div class="label">Pillar 1</div><h3>One statement of scope</h3>
      <p class="muted">A view cannot be stored or returned, so the checker never asks how long a
      borrow lives. The whole surface of the rule is <code>E0312</code> and <code>E0313</code>.</p></div>
    <div class="stack"><div class="label">Pillar 2</div><h3>One integer of depth</h3>
      <p class="muted">Escape checking is <code>k &lt;= j</code>, joined with max, in one pass.
      There is no region inference and no constraint solve.</p></div>
    <div class="stack"><div class="label">Pillar 3</div><h3>One fixed address per fault</h3>
      <p class="muted">Seven runtime traps, one line on stderr, exit 101. A harness classifies a
      failure without reading prose.</p></div>
  </div>
  <div class="grid g2" style="margin-top:44px">
    <div class="stack"><div class="label">Design read</div>
      <p>A printed standard for a language that admits it is simple. Cream stock, bottle-green
      ink, one oxide note where a fault lives, hairline rules, and monospace only for machine
      facts. Passages are numbered; nothing is decorated that is not measured.</p></div>
    <div class="stack"><div class="label">Seed source</div>
      <p>The palette is the Australian school exercise book: cream paper, a bottle-green rule, a
      red margin rule. The name is Australian slang for a fool, and the language's own thesis is
      that plain and shallow beats clever.</p></div>
  </div>
</section>

<section>
  <div class="sec-head"><div class="label">02</div><div><h2>Colour</h2></div></div>
  <p>One seed, derived in OKLCH, with a warm neutral spine carrying the paper's hue. Every value
  below is generated by <code>brand/scripts/palette.py</code>; no colour is picked by hand.</p>

  <div class="stack" style="margin-top:32px">
    <div class="label">Bottle green · seed OKLCH(0.44 0.082 158) · quiet chroma, soft contrast</div>
    <div class="swatches">${swatches("green")}</div>
  </div>
  <div class="stack" style="margin-top:26px">
    <div class="label">Paper · neutral spine, hue 86, chroma 0.009 to 0.019</div>
    <div class="swatches">${swatches("paper")}</div>
  </div>
  <div class="stack" style="margin-top:26px">
    <div class="label">Oxide red · one job: the trap, and nothing else</div>
    <div class="swatches">${swatches("oxide")}</div>
  </div>

  <div style="margin-top:52px">
    <div class="label" style="margin-bottom:12px">Roles, light and dark</div>
    <table><thead><tr><th>Role</th><th>Light</th><th>Dark</th></tr></thead>
    <tbody>${roleRows}</tbody></table>
  </div>
  <p class="muted" style="margin-top:18px;font-size:14px">17 text and control pairs checked at
  4.5:1 and 3:1 by <code>palette.py --check</code>. Dark mode is computed from the same ramps,
  extended to step 1000; it is not an inversion.</p>
  <div class="grid g2" style="margin-top:40px">
    <div class="panel" style="background:${L.surface};border:1px solid var(--border-hairline)">
      <div class="lockbox">${inline("logo.svg")}</div>
      <div class="pl mono">surface ${L.surface} · ink ${L.ink} · action ${L.action}</div>
    </div>
    <div class="panel" style="background:${D.surface};border:1px solid ${D["border-subtle"]}">
      <div class="lockbox">${inline("logo-reverse.svg")}</div>
      <div class="pl mono" style="color:${D["ink-muted"]}">surface ${D.surface} · ink ${D.ink} · action ${D.action}</div>
    </div>
  </div>
</section>

<section>
  <div class="sec-head"><div class="label">03</div><div><h2>Type</h2></div></div>
  <div class="grid g3">
    <div class="stack"><div class="label">Display</div>
      <div style="font-weight:800;font-size:44px;letter-spacing:-.025em;line-height:1">Archivo</div>
      <p class="muted">Archivo Display, 800 weight at 112 width. A nineteenth-century grotesque
      cut for signage: blunt terminals, tight apertures, no flourish. Headlines and the wordmark.</p></div>
    <div class="stack"><div class="label">Text</div>
      <div style="font-weight:500;font-size:29px;letter-spacing:-.01em">Archivo 400 / 500</div>
      <p class="muted">The same family at text weight. <code>+0.18em</code> tracked uppercase for
      labels, <code>-0.02em</code> for headings, 62 characters to the line.</p></div>
    <div class="stack"><div class="label">Data</div>
      <div class="mono" style="font-size:26px;letter-spacing:-.01em">Plex Mono 400</div>
      <p class="muted">IBM Plex Mono, and only for machine facts: code, trap codes, exit codes,
      measurements, clause numbers. Never for prose, never for decoration.</p></div>
  </div>
</section>

<section>
  <div class="sec-head"><div class="label">04</div><div><h2>The mark</h2></div></div>
  <div class="grid g2">
    <div class="stack">
      <p>The mark is the letter b squared: a square bowl, a square counter, one stem. It is drawn
      on Archivo's own em grid, so it sits on the same baseline and carries the same weight.</p>
      <dl class="kv">
        <dt>bowl</dt><dd>526 units square, the x-height</dd>
        <dt>stroke</dt><dd>173 units, Archivo Display's stem</dd>
        <dt>counter</dt><dd>180 units square, optically centred</dd>
        <dt>stem</dt><dd>rises to 724, the ascender</dd>
        <dt>clear space</dt><dd>one stroke width on every side</dd>
        <dt>minimum</dt><dd>16px; below 24px use <code>favicon.svg</code></dd>
      </dl>
    </div>
    <div class="spec" style="display:grid;place-items:center;gap:26px">
      <div style="width:190px">${inline("mark.svg")}</div>
      <div style="display:flex;gap:26px;align-items:flex-end">
        <div style="width:48px">${inline("mark.svg")}</div>
        <div style="width:24px">${inline("mark.svg")}</div>
        <div style="width:16px">${inline("mark.svg")}</div>
      </div>
      <div class="label">96 / 48 / 24 / 16 px</div>
    </div>
  </div>

  <div style="margin-top:44px">
    <div class="label" style="margin-bottom:14px">Four ways to break it</div>
    <div class="tiles">
      <div class="tile"><div style="transform:rotate(-14deg)">${variant("rotate")}</div><span>Rotated</span></div>
      <div class="tile">${variant("outline")}<span>Outlined</span></div>
      <div class="tile"><div style="border-radius:50%;background:var(--surface-sunken);padding:14px">${variant("bubble")}</div><span>In a bubble</span></div>
      <div class="tile">${variant("offramp")}<span>Off ramp</span></div>
    </div>
    <p class="muted" style="margin-top:14px;font-size:13.5px">The mark is a solid silhouette on
    paper or ink. It is never rotated, outlined, sitting in a shape of its own, or filled with a
    colour from outside the ramps.</p>
  </div>
</section>

<section>
  <div class="sec-head"><div class="label">05</div><div><h2>Specimen plates</h2></div></div>
  <p>The three ideas everything else follows from, drawn as specimen plates. Hatching is freed
  memory, hairline frames are scopes, and oxide appears only where a fault lives.</p>
  <div class="plates" style="margin-top:26px">
    <figure class="plate"><img src="art/fig-1-region-depth.svg" alt="Region depth plate">
      <figcaption><b>Fig. 1</b><span>Region depth: one integer per binding.</span></figcaption></figure>
    <figure class="plate"><img src="art/fig-2-one-statement.svg" alt="One statement plate">
      <figcaption><b>Fig. 2</b><span>Views: the borrows that live and the two that are refused.</span></figcaption></figure>
    <figure class="plate"><img src="art/fig-3-fixed-trap.svg" alt="Fixed trap plate">
      <figcaption><b>Fig. 3</b><span>The trap line, dimensioned, with the seven codes.</span></figcaption></figure>
  </div>
  <figure class="plate" style="margin-top:28px">
    <img src="art/hero.svg" alt="Boofhead hero banner" style="width:100%;display:block">
    <figcaption><b>BH-01</b><span>The hero banner, 1600 by 520, for a README or a slide.</span></figcaption>
  </figure>
</section>

<section>
  <div class="sec-head"><div class="label">06</div><div><h2>Voice</h2></div></div>
  <p>Plain, exact, dry, blunt. The name is the only joke; everything else is a measurement with a
  source. Errors keep the same voice with the warmth turned down and the address turned up.</p>
  <table class="voice" style="margin-top:26px">
    <thead><tr><th>Trait</th><th>Write this</th><th>Not this</th></tr></thead>
    <tbody>
      <tr><td><b>Plain, not simplistic</b></td><td>Trap T0001 at src/main.bh:42:9.</td>
          <td>An unexpected runtime condition was encountered.</td></tr>
      <tr><td><b>Exact, not pedantic</b></td><td>The compiler builds itself in 1.23s.</td>
          <td>Blazing fast compiles.</td></tr>
      <tr><td><b>Dry, not jokey</b></td><td>There is no package manager. The source is the program.</td>
          <td>Dependencies? Never heard of her.</td></tr>
      <tr><td><b>Blunt, not rude</b></td><td>This regressed the loop budget by 0.3s. It is ours.</td>
          <td>Works on my machine.</td></tr>
    </tbody>
  </table>

  <div style="margin-top:44px">
    <div class="label" style="margin-bottom:12px">Lexicon</div>
    <table><thead><tr><th>Instead of</th><th>Use</th><th>Why</th></tr></thead><tbody>
      <tr><td>seamless, powerful, modern</td><td>the measured fact: 1.23s, 164 cases, 7 traps</td><td>a number survives a review</td></tr>
      <tr><td>AI-native, AI-powered</td><td>a language models write</td><td>says what it is</td></tr>
      <tr><td>users</td><td>the author, the model, the harness</td><td>the audience's own nouns</td></tr>
      <tr><td>errors</td><td>traps at run time, checks at compile time</td><td>the product's own nouns</td></tr>
      <tr><td>memory-safe</td><td>no collector, no unsafe, no undefined behaviour</td><td>names the mechanism, not the badge</td></tr>
      <tr><td>lightning fast</td><td>1.37x to 3.89x clang -O2</td><td>a claim needs a source</td></tr>
    </tbody></table>
  </div>
</section>

<footer>
  <div class="grid g2">
    <div><div class="label">Assets</div>
      <dl class="kv" style="margin-top:12px">
        <dt>mark.svg</dt><dd>the seal, bottle green</dd>
        <dt>mark-ink · mark-reverse</dt><dd>one colour, either ground</dd>
        <dt>logo · logo-reverse</dt><dd>horizontal lockup</dd>
        <dt>logo-stacked</dt><dd>square thumbnail</dd>
        <dt>favicon.svg · -32 · -180</dt><dd>heavier stroke for small sizes</dd>
        <dt>art/hero.svg</dt><dd>README banner, 1600 by 520</dd>
        <dt>art/fig-1..3</dt><dd>specimen plates, 1200 by 800</dd>
        <dt>art/poster.svg</dt><dd>the trap line, 1200 by 1400</dd>
        <dt>art/social.png</dt><dd>link card, 1200 by 630</dd>
        <dt>tokens.css · tokens.json</dt><dd>the palette, generated</dd>
        <dt>sheet.html</dt><dd>this page</dd>
      </dl>
    </div>
    <div><div class="label">Rebuild</div>
      <p class="mono" style="font-size:13px;line-height:1.9;margin-top:12px">
        python3 brand/scripts/palette.py<br>
        node brand/scripts/make-marks.mjs<br>
        node brand/scripts/make-art.mjs<br>
        node brand/scripts/make-sheet.mjs<br>
        node brand/scripts/shot.mjs art/social.html art/social.png 1200 630 1
      </p>
      <p class="muted" style="font-size:13.5px">Every path is generated, so no asset depends on a
      font being installed. The palette is the only place a colour is chosen.</p>
    </div>
  </div>
</footer>
</div>
</body>
</html>
`;

writeFileSync(resolve(BRAND, "sheet.html"), page);
console.log("wrote sheet.html");

// --- Social card ---------------------------------------------------------
const social = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Boofhead</title>
<style>
@font-face { font-family: Archivo; src: url("../fonts/archivo.woff2") format("woff2");
  font-weight: 100 900; }
@font-face { font-family: "Plex Mono"; src: url("../fonts/plex-mono-400.woff2") format("woff2"); }
html, body { margin: 0; width: 1200px; height: 630px; overflow: hidden; }
body { background: ${L.surface}; color: ${L.ink}; font-family: Archivo, sans-serif;
  display: grid; place-content: center; justify-items: center;
  border: 1.5px solid ${L["border-hairline"]}; box-sizing: border-box; }
.lock { width: 800px; }
.lock svg { width: 100%; height: auto; display: block; }
.tag { margin-top: 40px; font-size: 30px; letter-spacing: -.01em; color: ${L["ink-muted"]}; }
.facts { margin-top: 44px; font-family: "Plex Mono", monospace; font-size: 15px;
  letter-spacing: .01em; color: ${L.ink}; }
.kick { font-family: "Plex Mono", monospace; font-size: 12px; letter-spacing: .2em;
  text-transform: uppercase; color: ${L["ink-muted"]}; margin-bottom: 44px; }
</style></head>
<body>
  <div class="kick">Boofhead · BH-01</div>
  <div class="lock">${inline("logo.svg")}</div>
  <div class="tag">A systems language for language models.</div>
  <div class="facts">27 keywords&nbsp;&nbsp;·&nbsp;&nbsp;no gc&nbsp;&nbsp;·&nbsp;&nbsp;no unsafe&nbsp;&nbsp;·&nbsp;&nbsp;1.23s self-compile</div>
</body></html>`;

writeFileSync(resolve(BRAND, "art/social.html"), social);
console.log("wrote art/social.html");
