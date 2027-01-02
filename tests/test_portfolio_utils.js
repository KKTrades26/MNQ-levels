const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

function load(file, ctx) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "docs", file), "utf8"), ctx);
}

const ctx = { console, URL, Date, Math, JSON };
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
load("research-utils.js", ctx);
load("portfolio-utils.js", ctx);
const R = ctx.MNQResearch;
const P = ctx.MNQPortfolio;

assert.strictEqual(R.tagLabel("NONE"), "No read.");
assert.strictEqual(R.isFund("ETF"), true);
assert.strictEqual(R.isFund("EQUITY"), false);

const zone = R.buyZone(100, 105, 95);
assert.strictEqual(zone.inZone, true);
assert.strictEqual(R.buyZone(110, 105, 95).inZone, false);
assert.strictEqual(R.earningsChip(7), "Earnings in 7 days");
assert.strictEqual(R.earningsChip(8), null);
assert.strictEqual(R.earningsChip(0), "Earnings today");

const fundTag = P.researchTag({ fund: true, quoteType: "ETF" });
assert.strictEqual(fundTag.label, "No read.");

const buyNow = R.verdict({
  mean: 1.8, nAnalysts: 12, recommendationKey: "buy", targetMean: 130, price: 100,
  sma50: 95, sma200: 90, rsi: 55,
});
assert.strictEqual(buyNow.v, "BUY NOW");

const chips = P.chipsFor({ price: 100, sma50: 105, low60: 95, earningsDays: 3 });
assert.ok(chips.includes("In buy zone"));
assert.ok(chips.includes("Earnings in 3 days"));
assert.strictEqual(P.chipsFor({ price: 120, sma50: 105, low60: 95, earningsDays: 20 }).length, 0);

const empty = P.ratePortfolio([]);
assert.strictEqual(empty.score, 0);
assert.strictEqual(empty.rules.length, 4);
empty.rules.forEach((rule) => assert.ok(rule.how.length > 10));

const concentrated = P.ratePortfolio([
  { ticker: "AAA", value: 80, tag: "BUY NOW", sector: "Technology" },
  { ticker: "BBB", value: 20, tag: "HOLD", sector: "Technology" },
]);
assert.ok(concentrated.rules[0].score < 25);
assert.ok(/Trim AAA/.test(concentrated.rules[0].how));

const spread = P.ratePortfolio([
  { ticker: "A", value: 12, tag: "BUY NOW", sector: "Technology" },
  { ticker: "B", value: 12, tag: "BUY NOW", sector: "Healthcare" },
  { ticker: "C", value: 12, tag: "HOLD", sector: "Energy" },
  { ticker: "D", value: 12, tag: "BUY THE DIP", sector: "Financial" },
  { ticker: "E", value: 13, tag: "HOLD", sector: "Fund", fund: true },
  { ticker: "F", value: 13, tag: "BUY NOW", sector: "Staples" },
  { ticker: "G", value: 13, tag: "HOLD", sector: "Utilities" },
  { ticker: "H", value: 13, tag: "BUY NOW", sector: "Industrial" },
]);
assert.ok(spread.score >= 80, "spread book should score high, got " + spread.score);
assert.ok(spread.rules.every((r) => r.how));

const mem = {};
const storage = {
  getItem: (k) => (Object.prototype.hasOwnProperty.call(mem, k) ? mem[k] : null),
  setItem: (k, v) => { mem[k] = String(v); },
};
const saved = P.savePortfolio({
  holdings: [{ ticker: "aapl", shares: 2, buyPrice: 10, buyDate: "2026-01-02" }],
  currency: "CAD",
}, storage);
assert.strictEqual(saved.ok, true);
const loaded = P.loadPortfolio(storage);
assert.strictEqual(loaded.holdings[0].ticker, "AAPL");
assert.strictEqual(loaded.currency, "CAD");

const broken = {
  getItem: () => "{not json",
  setItem: () => { throw new Error("nope"); },
};
const fallback = P.loadPortfolio(broken);
assert.strictEqual(fallback.holdings.length, 0);
assert.strictEqual(fallback.storageOk, false);
assert.ok(fallback.storageNote);

const blocked = {
  getItem: () => { throw new Error("blocked"); },
  setItem: () => { throw new Error("blocked"); },
};
const blockedLoad = P.loadPortfolio(blocked);
assert.strictEqual(blockedLoad.holdings.length, 0);
assert.strictEqual(P.savePortfolio({ holdings: [] }, blocked).ok, false);

const backup = P.backupText(loaded);
const parsed = P.parseBackup(backup);
assert.strictEqual(parsed.holdings[0].ticker, "AAPL");

assert.strictEqual(P.toDisplay(10, "USD", "CAD", 1.4), 14);
assert.ok(Math.abs(P.toDisplay(14, "CAD", "USD", 1.4) - 10) < 1e-9);

const html = fs.readFileSync(path.join(__dirname, "..", "docs", "portfolio.html"), "utf8");
assert.ok(html.includes("Copy my portfolio"));
assert.ok(html.includes("Paste my portfolio"));
assert.ok(html.includes("I have a login"));
assert.ok(html.includes("Create a login"));
assert.ok(html.includes("Nobody can reset a forgotten passcode"));
assert.ok(html.includes("A short sentence is best"));
assert.ok(html.includes("Passcode again"));
assert.ok(html.includes('rows="4"'));
assert.ok(html.includes("pf-backup-box"));
assert.ok(html.includes("pf-sync-fields"));
assert.ok(html.includes("pf-sync-msg"));
assert.ok(html.includes("3 to 20 characters"));
assert.ok(html.includes("portfolio-utils.js"));
assert.ok(!/localStorage\.getItem\('mnqPortfolio'\)/.test(html));

console.log("portfolio utils tests passed");
