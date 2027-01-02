const assert = require("assert");
const fs = require("fs");
const path = require("path");

const docs = path.join(__dirname, "..", "docs");
const indexHtml = fs.readFileSync(path.join(docs, "index.html"), "utf8");
const css = fs.readFileSync(path.join(docs, "style.css"), "utf8");
const sw = fs.readFileSync(path.join(docs, "sw.js"), "utf8");
const levels = JSON.parse(fs.readFileSync(path.join(docs, "data", "levels.json"), "utf8"));
const pages = ["index.html", "bias.html", "calendar.html", "companies.html", "research.html", "portfolio.html", "surfaces.html"];

assert.ok(indexHtml.includes("Gamma map <small>MNQ · QQQ by expiry</small>"), "heatmap card is titled Gamma map");
assert.ok(!indexHtml.includes("Strike by expiry"), "old QQQ-only heatmap title is gone");
assert.ok(indexHtml.includes('class="h px"') && indexHtml.includes("<span>MNQ</span><span>QQQ</span>"), "price column headers");
assert.ok(indexHtml.includes('<div class="h tg">Level</div>'), "level column header");
assert.ok(indexHtml.includes('class="mnq"') && indexHtml.includes('class="qqq"'), "each row shows MNQ and QQQ");
assert.ok(indexHtml.includes("nowtag") && indexHtml.includes("NOW"), "current-price NOW marker");
assert.ok(indexHtml.includes('class="lvl"'), "level labels are block elements so NOW cannot sit on the same line");
assert.ok(indexHtml.includes("grid-template-columns:"), "Gamma map sets its column template directly");
assert.ok(indexHtml.includes("repeat('+n+',minmax(0,1fr))") || indexHtml.includes("repeat('+n+',minmax(28px,1fr))") || /repeat\('\+n\+'/.test(indexHtml), "column count is an integer repeat, not a CSS variable");
assert.ok(!indexHtml.includes("--heat-cols"), "Gamma map layout does not depend on --heat-cols");
assert.ok(!css.includes("--heat-cols"), "stylesheet does not use --heat-cols in the grid template");
assert.ok(!css.includes("repeat(var("), "stylesheet does not put var() inside repeat()");
assert.ok(!css.includes("display:contents") && !css.includes("display: contents"), "Gamma map does not use display:contents");
assert.ok(css.includes(".heat.cols-4"), "stylesheet has explicit integer column classes");
assert.ok(css.includes(".heat .y .mnq"), "MNQ labels are styled for glance reading");
assert.ok(css.includes(".heat .t .lvl"), "level labels stay on their own line");
assert.ok(sw.includes("mnq-v17"), "service worker cache version bumped to mnq-v17");
assert.ok(sw.includes("style.css?v=12"), "service worker precaches the cache-busted stylesheet");
assert.ok(/cache:\s*'no-cache'/.test(sw), "service worker revalidates shell files instead of trusting the HTTP cache");

pages.forEach((page) => {
  const html = fs.readFileSync(path.join(docs, page), "utf8");
  assert.ok(html.includes('href="style.css?v=12"'), page + " cache-busts style.css");
  assert.ok(!html.includes('href="style.css"'), page + " does not load unversioned style.css");
});

assert.ok(Array.isArray(levels.heatmap.rows) && levels.heatmap.rows.length, "heatmap rows exist");
levels.heatmap.rows.forEach((row) => {
  assert.ok(row.strike != null, "heatmap row has QQQ strike");
  assert.ok(row.mnq != null, "heatmap row has MNQ price");
});

const price = levels.mnq_price;
let best = levels.heatmap.rows[0];
levels.heatmap.rows.forEach((row) => {
  if (Math.abs(row.mnq - price) < Math.abs(best.mnq - price)) best = row;
});
assert.ok(best.mnq != null, "closest heatmap row to current MNQ is defined");

console.log("gamma map tests passed");
