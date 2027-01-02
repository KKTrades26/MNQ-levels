const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const { execFileSync } = require("child_process");
["trade-utils.js", "nowbar.js", "livebar.js"].forEach((f) => {
  execFileSync(process.execPath, ["--check", path.join(__dirname, "..", "docs", f)]);
});

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "trade-utils.js"), "utf8");
const ctx = { console, Intl, Date };
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const T = ctx.MNQTrade;

const levels = {
  regime: "positive",
  mnq_price: 28143.5,
  levels: [
    { name: "Call Wall", mnq: 28257.36 },
    { name: "Call Wall 2", mnq: 28465.13 },
    { name: "Put Wall", mnq: 28049.59 },
    { name: "Put Wall 2", mnq: 27841.81 },
    { name: "G-Flip", mnq: 27850.99 },
  ],
};

// Balance / chop: positive gamma and price between Put Wall 1 and Call Wall 1.
const chop = T.doNowCallout(28143, levels);
assert.strictEqual(chop.call, "BALANCE");
assert.ok(chop.text.includes("93 pts above Put Wall (28,050)"));
assert.ok(chop.text.includes("114 pts below Call Wall (28,257)"));
assert.ok(chop.text.includes("chop zone, fade the edges"));

const chopBias = T.dailyBiasCall(28143, levels);
assert.strictEqual(chopBias.call, "BALANCE");
assert.ok(!/BULLISH|BEARISH/.test(chopBias.call));
assert.ok(!/bullish|bearish/i.test(chopBias.reason));

// Old bias.json can say Bullish while expected_day is Balanced. The new call must not.
const oldBias = {
  bias: "Bullish",
  expected_day: "Balanced",
  price: 28143.5,
  tiles: { regime: "Positive gamma" },
  watch: [
    { name: "Call Wall", mnq: 28257.36 },
    { name: "G-Flip", mnq: 27850.99 },
    { name: "Put Wall", mnq: 28049.59 },
  ],
  trend: { up: [28465.13, 28880.68], down: [27841.81, 28049.59] },
};
const fromOld = T.dailyBiasCall(oldBias.price, oldBias);
assert.strictEqual(fromOld.call, "BALANCE");
assert.notStrictEqual(fromOld.call, "BULLISH");

// Bullish: price above Call Wall. Stall is the next Call Wall above price.
const bull = T.doNowCallout(28272.5, levels);
assert.strictEqual(bull.call, "BULLISH");
assert.strictEqual(Math.round(bull.stall), 28465);
assert.ok(bull.text.includes("Bullish push"));
assert.ok(bull.text.includes("28,465"));
assert.ok(bull.text.includes("+193 pts"));

const bullBias = T.dailyBiasCall(28272.5, levels);
assert.strictEqual(bullBias.call, "BULLISH");
assert.ok(bullBias.reason.includes("28,465"));
assert.ok(!/BALANCE|Balanced|BEARISH|Bearish/.test(bullBias.call + " " + bullBias.reason));

// Negative gamma between the walls, price above the flip: bullish breakout regime.
const neg = {
  regime: "negative",
  levels: levels.levels,
};
const negBull = T.doNowCallout(28180, neg);
assert.strictEqual(negBull.call, "BULLISH");
assert.ok(negBull.text.includes("Call Wall"));
assert.ok(negBull.stall > 28180);

// Bearish: price below Put Wall. Stall is the next Put Wall below price.
const bear = T.doNowCallout(27970, levels);
assert.strictEqual(bear.call, "BEARISH");
assert.strictEqual(Math.round(bear.stall), 27842);
assert.ok(bear.text.includes("Bearish push"));
assert.ok(bear.text.includes("27,842"));
assert.ok(bear.text.includes("-128 pts"));

const bearBias = T.dailyBiasCall(27970, levels);
assert.strictEqual(bearBias.call, "BEARISH");
assert.ok(bearBias.reason.includes("27,842"));
assert.ok(!/BALANCE|Balanced|BULLISH|Bullish/.test(bearBias.call + " " + bearBias.reason));

// Negative gamma and price below the flip is bearish even if still above Put Wall 2.
const negBear = T.dailyBiasCall(27900, neg);
assert.strictEqual(negBear.call, "BEARISH");

function etMs(isoLocal) {
  const [date, time] = isoLocal.split("T");
  const [y, m, d] = date.split("-").map(Number);
  const [hh, mm, ss] = time.split(":").map(Number);
  let guess = Date.UTC(y, m - 1, d, hh, mm, ss || 0);
  for (let i = 0; i < 4; i++) {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(guess));
    const map = {};
    parts.forEach((p) => {
      map[p.type] = p.value;
    });
    const want = Date.UTC(y, m - 1, d, hh, mm, ss || 0);
    const got = Date.UTC(+map.year, +map.month - 1, +map.day, +map.hour, +map.minute, +map.second);
    guess += want - got;
  }
  return guess;
}

const cpi = {
  iso: "2026-12-24T08:30:00-05:00",
  time: "8:30 AM",
  title: "CPI MoM",
  impact: "High",
};
const pce = {
  iso: "2026-12-26T08:30:00-05:00",
  day: "Sat Dec 26",
  time: "8:30 AM",
  title: "Core PCE Price Index MoM",
  impact: "High",
};
const medium = {
  iso: "2026-12-24T10:00:00-05:00",
  time: "10:00 AM",
  title: "Consumer Sentiment",
  impact: "Medium",
};

const soon = T.redNewsCountdown([cpi, medium], etMs("2026-12-24T08:07:00"));
assert.strictEqual(soon.state, "alert");
assert.ok(soon.text.includes("Red news in 23 min"));
assert.ok(soon.text.includes("CPI"));
assert.ok(soon.text.includes("8:30 AM ET"));
assert.ok(soon.text.includes("no trade"));

const within2h = T.redNewsCountdown([cpi], etMs("2026-12-24T07:00:00"));
assert.strictEqual(within2h.state, "soon");
assert.ok(within2h.text.includes("Red news in 1h 30m"));
assert.ok(within2h.text.includes("no trade"));

const exactly2h = T.redNewsCountdown([cpi], etMs("2026-12-24T06:30:00"));
assert.strictEqual(exactly2h.state, "soon");
assert.ok(exactly2h.text.includes("no trade"));

const laterToday = T.redNewsCountdown([cpi], etMs("2026-12-24T06:00:00"));
assert.strictEqual(laterToday.state, "calm");
assert.ok(laterToday.text.includes("Next red news in 2h 30m"));
assert.ok(laterToday.text.includes("CPI"));
assert.ok(!laterToday.text.includes("no trade"));

const farAway = T.redNewsCountdown([cpi], etMs("2026-12-23T12:00:00"));
assert.strictEqual(farAway.state, "calm");
assert.ok(farAway.text.includes("Next red news in 20h 30m"));
assert.ok(!farAway.text.includes("no trade"));

const live = T.redNewsCountdown([cpi], etMs("2026-12-24T08:40:00"));
assert.strictEqual(live.state, "live");
assert.strictEqual(live.text, "Red news LIVE (CPI) — stay out");

const afterWindow = T.redNewsCountdown([cpi, pce], etMs("2026-12-24T08:46:00"));
assert.strictEqual(afterWindow.state, "calm");
assert.ok(afterWindow.text.includes("No red news in the next 24h"));
assert.ok(afterWindow.text.includes("PCE"));
assert.ok(afterWindow.text.includes("Sat"));
assert.ok(afterWindow.text.includes("8:30 AM ET"));

const none = T.redNewsCountdown([medium], etMs("2026-12-24T12:00:00"));
assert.strictEqual(none.state, "calm");
assert.strictEqual(none.text, "No red news in the next 24h");

assert.strictEqual(T.shortEventName("Core PCE Price Index MoM"), "PCE");
assert.strictEqual(T.shortEventName("CPI YoY"), "CPI");

const NAV = [
  "GEX levels",
  "Daily bias",
  "Calendar",
  "Company news",
  "Research",
  "Portfolio",
  "3D views",
];
["index.html", "bias.html", "calendar.html", "companies.html", "research.html", "portfolio.html", "surfaces.html"].forEach((f) => {
  const html = fs.readFileSync(path.join(__dirname, "..", "docs", f), "utf8");
  const nav = html.match(/<nav class="nav"[\s\S]*?<\/nav>/)[0];
  const labels = [...nav.matchAll(/>([^<]+)<\/a>/g)].map((m) => m[1]);
  assert.deepStrictEqual(labels, NAV, f + " nav order");
  assert.ok(/class="on"/.test(nav), f + " keeps an active tab");
  const active = {
    "index.html": "GEX levels",
    "bias.html": "Daily bias",
    "calendar.html": "Calendar",
    "companies.html": "Company news",
    "research.html": "Research",
    "portfolio.html": "Portfolio",
    "surfaces.html": "3D views",
  }[f];
  assert.ok(nav.includes('class="on"') && nav.includes(">" + active + "</a>"), f + " active tab");
  assert.ok(html.includes("livebar.js"), f + " must load livebar.js");
});

const indexHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "index.html"), "utf8");
assert.ok(indexHtml.includes('id="donow"'));
assert.ok(indexHtml.includes('id="rednews"'));
assert.ok(indexHtml.includes("trade-utils.js"));
assert.ok(indexHtml.includes("nowbar.js"));

const biasHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "bias.html"), "utf8");
assert.ok(biasHtml.includes('id="biascall"'));
assert.ok(biasHtml.includes('id="rednews"'));
assert.ok(!biasHtml.includes("If it trends"));
assert.ok(!biasHtml.includes("Up: likely target zone"));
assert.ok(!biasHtml.includes("Down: likely target zone"));
assert.ok(biasHtml.includes("BALANCE, BULLISH, or BEARISH"));

console.log("trade-utils tests passed");
