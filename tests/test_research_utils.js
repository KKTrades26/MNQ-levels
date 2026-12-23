const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "research-utils.js"), "utf8");
const ctx = { console };
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const R = ctx.MNQResearch;

// 1y chartPreviousClose must not be treated as today's previous close.
const yearMeta = { regularMarketPrice: 210.5, chartPreviousClose: 249.1, previousClose: 249.1 };
const dayMeta = { regularMarketPrice: 210.5, chartPreviousClose: 212.0, previousClose: 212.0 };
const quote = { price: 210.5, prev: 212.0, change: -1.5, changePct: -0.7075 };

const fromQuote = R.todayChange(quote, yearMeta, 210.5);
assert.ok(Math.abs(fromQuote.pc - -0.7075) < 0.01);
assert.ok(Math.abs(fromQuote.pc - ((210.5 / 249.1 - 1) * 100)) > 5);

const fromDay = R.todayChange(null, dayMeta, 210.5);
assert.ok(Math.abs(fromDay.prev - 212.0) < 1e-9);
assert.ok(Math.abs(fromDay.pc - ((210.5 / 212.0 - 1) * 100)) < 0.01);

// TTWO-style: 1y change is about -15.51%, today is about -0.7%.
const ttwoYear = (210.5 / 249.14 - 1) * 100;
assert.ok(ttwoYear < -15);
assert.ok(Math.abs(fromQuote.pc) < 1);

assert.strictEqual(R.dividendYieldPct({ yield: { raw: 0.0123 } }, {}), 1.23);
assert.strictEqual(R.dividendYieldPct({ trailingAnnualDividendYield: { raw: 0.011 } }, {}), 1.1);
assert.strictEqual(R.dividendYieldPct({ dividendYield: { raw: 0.005 } }, {}), 0.5);
assert.strictEqual(R.dividendYieldPct({}, { yield: { raw: 0.012 } }), 1.2);
assert.strictEqual(R.dividendYieldPct({}, {}), null);

assert.strictEqual(R.summaryUnavailable({}), true);
assert.strictEqual(R.summaryUnavailable({ error: "Invalid Crumb", retry: true }), true);
assert.strictEqual(R.summaryUnavailable({ finance: { error: { code: "Unauthorized", description: "Invalid Crumb" } } }), true);
assert.strictEqual(R.summaryUnavailable({ quoteSummary: { result: [{ price: {} }] } }), false);
assert.ok(/Retry/.test(R.summaryErrorText({ error: "Invalid Crumb" })) || /Invalid Crumb/.test(R.summaryErrorText({ error: "Invalid Crumb" })));

const worker = fs.readFileSync(path.join(__dirname, "..", "worker", "worker.js"), "utf8");
assert.ok(worker.includes("Invalid Crumb") || worker.includes("invalid crumb"));
assert.ok(worker.includes("regularMarketChange"));
assert.ok(worker.includes("regularMarketPreviousClose"));
assert.ok(/retried/.test(worker));

const livebar = fs.readFileSync(path.join(__dirname, "..", "docs", "livebar.js"), "utf8");
assert.ok(livebar.includes("America/New_York"));
assert.ok(livebar.includes("~10m delayed"));
assert.ok(livebar.includes(" ET"));

["index.html", "bias.html", "surfaces.html", "calendar.html", "companies.html", "research.html"].forEach((f) => {
  const html = fs.readFileSync(path.join(__dirname, "..", "docs", f), "utf8");
  assert.ok(html.includes("livebar.js"), f + " must load livebar.js");
});

const biasHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "bias.html"), "utf8");
assert.ok(biasHtml.includes("every 5 min"));
assert.ok(!biasHtml.includes("every 30 min"));
assert.ok(biasHtml.includes("below"));
assert.ok(biasHtml.includes("1-year high"));

const surfaces = fs.readFileSync(path.join(__dirname, "..", "docs", "surfaces.html"), "utf8");
assert.ok(surfaces.includes("TALLEST HEATMAP CELL"));
assert.ok(surfaces.includes("IMPLIED VOLATILITY"));
assert.ok(surfaces.includes("Call Wall"));

console.log("research/chart/livebar tests passed");
