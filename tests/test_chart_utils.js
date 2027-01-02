const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "chart-utils.js"), "utf8");
const ctx = { console, Intl, Date };
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const { bucketStrike, levelsAreStale, chainAgeLabel, chainStatus } = ctx.MNQChart;

function etDate(isoLocal) {
  // isoLocal like 2026-12-23T15:00:00 interpreted as America/New_York wall time.
  const [date, time] = isoLocal.split("T");
  const [y, m, d] = date.split("-").map(Number);
  const [hh, mm] = time.split(":").map(Number);
  // Convert ET wall time to a Date the same way chart-utils does.
  let guess = Date.UTC(y, m - 1, d, hh, mm);
  for (let i = 0; i < 4; i++) {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(guess));
    const map = {};
    parts.forEach((p) => {
      map[p.type] = p.value;
    });
    const want = Date.UTC(y, m - 1, d, hh, mm);
    const got = Date.UTC(+map.year, +map.month - 1, +map.day, +map.hour, +map.minute);
    guess += want - got;
  }
  return new Date(guess);
}

// Odd strikes must land on the nearest $2 bucket, not the even number below.
assert.strictEqual(bucketStrike(675), 676);
assert.strictEqual(bucketStrike(665), 666);
assert.strictEqual(bucketStrike(670), 670);
assert.strictEqual(bucketStrike(668.03), 668);
assert.notStrictEqual(bucketStrike(675), 674);
assert.notStrictEqual(bucketStrike(665), 664);

// Audit case: 2026-12-22 18:02 snapshot still showing during the 2026-12-23 cash session.
assert.strictEqual(levelsAreStale("2026-12-22 18:02", etDate("2026-12-23T15:00:00")), true);
// Fresh morning snapshot during the same cash session is current.
assert.strictEqual(levelsAreStale("2026-12-23 06:35", etDate("2026-12-23T15:00:00")), false);
// Do not warn during the 6:30 job window.
assert.strictEqual(levelsAreStale("2026-12-22 18:02", etDate("2026-12-23T06:45:00")), false);
// After the evening jobs, a morning-only snapshot is a prior session.
assert.strictEqual(levelsAreStale("2026-12-23 06:35", etDate("2026-12-23T18:30:00")), true);

assert.strictEqual(chainAgeLabel("2026-12-23 15:00", etDate("2026-12-23T15:12:00")), "Chain age: 12 min");
const kept = chainStatus({
  generated_et: "2026-12-23 15:00",
  chain_ok: false,
  chain_kept_previous: true,
  chain_refresh_note: "Yahoo rate-limited the options chain (HTTP 429)",
}, etDate("2026-12-23T15:40:00"));
assert.strictEqual(kept.keptPrevious, true);
assert.strictEqual(kept.warn, true);
assert.ok(kept.text.indexOf("last good chain") > -1);
assert.ok(kept.text.indexOf("40 min") > -1);
const fresh = chainStatus({ generated_et: "2026-12-23 15:00", chain_ok: true }, etDate("2026-12-23T15:05:00"));
assert.strictEqual(fresh.warn, false);
assert.ok(fresh.text.indexOf("Chain age: 5 min") > -1);

const indexHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "index.html"), "utf8");
const surfacesHtml = fs.readFileSync(path.join(__dirname, "..", "docs", "surfaces.html"), "utf8");
assert.ok(indexHtml.indexOf("MNQChart.chainStatus") > -1);
assert.ok(surfacesHtml.indexOf("MNQChart.chainStatus") > -1);

console.log("chart-utils tests passed");
