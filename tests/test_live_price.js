const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "livebar.js"), "utf8");
const ctx = {
  console,
  Math,
  Date,
  Promise,
  AbortController,
  setTimeout,
  clearTimeout,
  fetch: function () { return Promise.reject(new Error("no fetch")); },
};
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const P = ctx.MNQLivePrice;

assert.ok(P && typeof P.parseCnbcQuote === "function", "livebar exports CNBC parser");
assert.ok(typeof P.priceStatus === "function", "livebar exports priceStatus");
assert.ok(typeof P.futuresOpen === "function", "livebar exports futuresOpen");

const now = Date.parse("2026-12-30T19:49:00Z"); // 2:49 PM ET
const yahoo = P.parseYahooQuote({
  "MNQ=F": { price: 27729.25, prev: 28020.75, time: Date.parse("2026-12-30T19:04:59Z") / 1000, delayed: true },
});
assert.ok(yahoo);
assert.strictEqual(yahoo.source, "yahoo");

const cnbc = P.parseCnbcQuote({
  FormattedQuoteResult: {
    FormattedQuote: [{
      last: "27,662.50",
      last_time: "2026-12-30T14:43:02.000-0500",
      previous_day_closing: "28,020.75",
      change: "-358.25",
      change_pct: "-1.28%",
    }],
  },
});
assert.ok(cnbc);
assert.strictEqual(cnbc.price, 27662.5);
assert.strictEqual(cnbc.source, "cnbc");
assert.ok(cnbc.ts != null);

const settlement = P.parseCnbcQuote({
  FormattedQuoteResult: {
    FormattedQuote: [{
      last: "27,819.25",
      last_time: "2026-12-30T00:00:00.000-0500",
      last_timedate: "12:00 AM EST",
      previous_day_closing: "28,020.75",
    }],
  },
});
assert.ok(settlement);
assert.strictEqual(settlement.price, 27819.25);
assert.strictEqual(settlement.ts, null);

const picked = P.pickFreshestQuote([yahoo, cnbc]);
assert.strictEqual(picked.source, "cnbc");
assert.strictEqual(picked.price, 27662.5);

const stale = P.priceStatus(yahoo, now);
assert.strictEqual(stale.stale, true);
assert.ok(stale.text.includes("STALE PRICE"));
assert.ok(stale.text.includes("Yahoo"));
assert.ok(!stale.text.includes("updated "));

const delayed = P.priceStatus(cnbc, now);
assert.strictEqual(delayed.stale, false);
assert.ok(delayed.text.includes("quoted"));
assert.ok(delayed.text.includes("CNBC"));
assert.ok(delayed.text.includes("min old") || delayed.text.includes("s old"));

assert.strictEqual(P.futuresOpen(Date.parse("2026-12-31T21:59:00Z") / 1000), true); // 4:59 PM ET
assert.strictEqual(P.futuresOpen(Date.parse("2026-12-31T22:40:00Z") / 1000), false); // 5:40 PM ET halt
assert.strictEqual(P.futuresOpen(Date.parse("2026-12-31T23:01:00Z") / 1000), false); // 6:01 PM ET New Year close
assert.strictEqual(P.futuresOpen(Date.parse("2026-12-30T23:01:00Z") / 1000), true); // 6:01 PM ET regular reopen

const holidayQuote = P.parseCnbcQuote({
  FormattedQuoteResult: {
    FormattedQuote: [{
      last: "27,471.00",
      last_time: "2026-12-31T18:01:10.000-0500",
      previous_day_closing: "27,819.25",
    }],
  },
});
const holidayStatus = P.priceStatus(holidayQuote, Date.parse("2026-12-31T23:55:00Z"));
assert.strictEqual(holidayStatus.stale, true);
assert.ok(holidayStatus.text.includes("MARKET CLOSED"));
assert.ok(holidayStatus.text.includes("outside Globex hours"));

const biasHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "bias.html"), "utf8");
assert.ok(biasHtml.includes("sessions_closed"), "bias page reads sessions_closed");
assert.ok(biasHtml.includes("Last session"), "bias page labels the last session");
assert.ok(biasHtml.includes("x.live&&!closed"), "bias page never marks a closed session live");

function jsonResponse(body) {
  return Promise.resolve({
    ok: true,
    json: function () { return Promise.resolve(body); },
  });
}

async function runResolveTests() {
  const fetchImpl = function (url) {
    const u = String(url);
    if (u.indexOf("127.0.0.1:8765/price") > -1) {
      return Promise.reject(new Error("ECONNREFUSED"));
    }
    if (u.indexOf("quote.cnbc.com") > -1) {
      return jsonResponse({
        FormattedQuoteResult: {
          FormattedQuote: [{
            last: "27,662.50",
            last_time: new Date(Date.now() - 8 * 60000).toISOString(),
            previous_day_closing: "28,020.75",
            change: "-358.25",
            change_pct: "-1.28%",
          }],
        },
      });
    }
    return jsonResponse({
      "MNQ=F": { price: 27729.25, prev: 28020.75, time: Date.now() / 1000 - 44 * 60, delayed: true },
    });
  };
  const q = await P.resolveLivePrice(fetchImpl, Date.now(), true);
  assert.strictEqual(q.source, "cnbc");
  assert.strictEqual(q.price, 27662.5);
  assert.ok(q.ageSec < 20 * 60);
}

const nowbar = fs.readFileSync(path.join(__dirname, "..", "docs", "nowbar.js"), "utf8");
assert.ok(nowbar.includes("STALE PRICE") || nowbar.includes("liveMeta.stale"));
assert.ok(nowbar.includes("WHAT TO DO NOW"));
const surfaces = fs.readFileSync(path.join(__dirname, "..", "docs", "surfaces.html"), "utf8");
assert.ok(surfaces.includes("live.statusText"));
assert.ok(surfaces.includes("rightnow"));
assert.ok(!surfaces.includes("STALE PRICE · STALE PRICE"));
const livebar = fs.readFileSync(path.join(__dirname, "..", "docs", "livebar.js"), "utf8");
assert.ok(!livebar.includes("Yahoo (~10m delay)"));
assert.ok(livebar.includes("quoteClock"));
assert.ok(!livebar.includes('etClock(new Date())'));

runResolveTests().then(function () {
  console.log("live price tests passed");
}).catch(function (err) {
  console.error(err);
  process.exit(1);
});
