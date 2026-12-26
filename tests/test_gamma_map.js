const assert = require("assert");
const fs = require("fs");
const path = require("path");

const indexHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "index.html"), "utf8");
const css = fs.readFileSync(path.join(__dirname, "..", "docs", "style.css"), "utf8");
const sw = fs.readFileSync(path.join(__dirname, "..", "docs", "sw.js"), "utf8");
const levels = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "docs", "data", "levels.json"), "utf8"));

assert.ok(indexHtml.includes("Gamma map <small>MNQ · QQQ by expiry</small>"), "heatmap card is titled Gamma map");
assert.ok(!indexHtml.includes("Strike by expiry"), "old QQQ-only heatmap title is gone");
assert.ok(indexHtml.includes('class="h px"') && indexHtml.includes("<span>MNQ</span><span>QQQ</span>"), "price column headers");
assert.ok(indexHtml.includes('<div class="h tg">Level</div>'), "level column header");
assert.ok(indexHtml.includes('class="mnq"') && indexHtml.includes('class="qqq"'), "each row shows MNQ and QQQ");
assert.ok(indexHtml.includes("nowtag") && indexHtml.includes("NOW"), "current-price NOW marker");
assert.ok(css.includes("--heat-cols"), "heatmap column count is data-driven");
assert.ok(css.includes(".heat .y .mnq"), "MNQ labels are styled for glance reading");
assert.ok(/mnq-v\d+/.test(sw) && !sw.includes("mnq-v7"), "service worker cache version bumped");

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
