const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "research-utils.js"), "utf8");
const ctx = { console, URL };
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
assert.ok(livebar.includes("quoted "));
assert.ok(livebar.includes("delayed"));
assert.ok(livebar.includes(" ET"));

["index.html", "bias.html", "surfaces.html", "calendar.html", "companies.html", "research.html", "portfolio.html"].forEach((f) => {
  const html = fs.readFileSync(path.join(__dirname, "..", "docs", f), "utf8");
  assert.ok(html.includes("livebar.js"), f + " must load livebar.js");
});

assert.strictEqual(R.reliableSource("Reuters", ""), true);
assert.strictEqual(R.reliableSource("AP", ""), true);
assert.strictEqual(R.reliableSource("Capital Wire", ""), false);
assert.strictEqual(R.reliableSource("Apple Insider", ""), false);
assert.strictEqual(R.reliableSource("The Paper", ""), false);
assert.strictEqual(R.reliableSource("Unknown", "https://apnews.com/article/nvidia"), true);
assert.strictEqual(R.reliableSource("Unknown", "https://news.google.com/rss/articles/CBMiapftxxxx"), false);
assert.strictEqual(R.keepReliableNews({ title: "Nvidia earnings beat estimates", publisher: "Reuters", link: "https://www.reuters.com/nvidia" }), true);
assert.strictEqual(R.keepReliableNews({ title: "Is Reddit Stock's Next Big Thing Already Here?", publisher: "Trefis", link: "https://www.trefis.com/meta" }), false);
assert.strictEqual(R.keepReliableNews({ title: "Nvidia Just Hit a Reality Check", publisher: "24/7 Wall St.", link: "https://247wallst.com/nvidia" }), false);
assert.strictEqual(R.keepReliableNews({ title: "A Reddit thread about Meta ads", publisher: "Reddit", link: "https://www.reddit.com/r/stocks/meta" }), false);
assert.strictEqual(R.keepReliableNews({ title: "Apple and Amazon Went From Worst to First", publisher: "Motley Fool", link: "https://www.fool.com/apple" }), false);
assert.strictEqual(R.mentionsCompany("Alexandr Wang apologizes for comments. For Meta investors, his AI results speak louder.", "META", "Meta Platforms Inc"), true);
assert.strictEqual(R.mentionsCompany("Snap to pay up to $500 million, overhaul platform to settle US teen addiction claims", "META", "Meta Platforms Inc"), false);
assert.strictEqual(R.mentionsCompany("AI threats send CrowdStrike, Okta, and other cybersecurity stocks higher", "MSFT", "Microsoft Corp"), false);
assert.strictEqual(R.mentionsCompany("Apple's memory costs are surging", "AAPL", "Apple Inc"), true);
assert.strictEqual(R.mentionsCompany("Space Capital CEO: 10 predictions for the space economy in 2027", "SPCX", "Space Exploration Technologies Corp"), false);
assert.strictEqual(R.mentionsCompany("SpaceX files for a lunar internet license", "SPCX", "Space Exploration Technologies Corp"), true);
assert.strictEqual(
  R.filterCompanyNews([
    { title: "Snap to pay up to $500 million", publisher: "Reuters", link: "https://www.reuters.com/snap" },
    { title: "Meta Platforms faces advertiser questions", publisher: "CNBC", link: "https://www.cnbc.com/meta" },
  ], "META", "Meta Platforms Inc").map((n) => n.publisher).join(","),
  "CNBC"
);
assert.strictEqual(
  R.filterReliableNews([
    { title: "Meta Platforms faces advertiser questions", publisher: "CNBC", link: "https://www.cnbc.com/meta" },
    { title: "Is Reddit Stock's Next Big Thing Already Here?", publisher: "Trefis", link: "https://www.trefis.com/meta" },
  ]).map((n) => n.publisher).join(","),
  "CNBC"
);
assert.strictEqual(R.filterReliableNews(null).length, 0);

const researchHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "research.html"), "utf8");
assert.ok(researchHtml.includes("filterCompanyNews"));
assert.ok(researchHtml.includes("research-utils.js"));
assert.ok(researchHtml.includes("portfolio-utils.js"));
assert.ok(researchHtml.includes("URLSearchParams"));
assert.ok(researchHtml.includes("YOUR POSITION"));
assert.ok(researchHtml.includes("BUY-AGAIN ZONE"));
assert.ok(researchHtml.includes("MNQResearch.verdict"));
const companiesHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "companies.html"), "utf8");
assert.ok(companiesHtml.includes("keepReliableNews"));
assert.ok(companiesHtml.includes("mentionsCompany"));
assert.ok(companiesHtml.includes("research-utils.js"));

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
