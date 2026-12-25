const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "surfaces-utils.js"), "utf8");
const ctx = { console, Math };
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const U = ctx.MNQSurfaces;

const levels = {
  ratio: 41.5,
  mnq_price: 28277,
  qqq_price: 680.84,
  expected_move_mnq: 132,
  atm_iv_pct: 7.4,
  options_used: 2320,
  generated_et: "2026-12-24 18:10",
  regime: "positive",
  levels: [
    { name: "Call Wall", qqq: 700, mnq: 29072.76 },
    { name: "Put Wall", qqq: 680, mnq: 28242.11 },
    { name: "G-Flip", qqq: 667.11, mnq: 27706.7 },
  ],
  gamma_by_strike: [
    { strike: 680, mnq: 28242.11, call: 1051.0, put: -418.7 },
    { strike: 700, mnq: 29072.76, call: 627.4, put: -269.6 },
    { strike: 660, mnq: 27411.46, call: 171.7, put: -311.5 },
    { strike: 670, mnq: 27826.79, call: 502.3, put: -226.3 },
    { strike: 685, mnq: 28449.77, call: 455.5, put: -64.0 },
    { strike: 650, mnq: 26996.14, call: 125.4, put: -238.8 },
  ],
  heatmap: {
    expiries: ["0d", "1w", "1m"],
    rows: [
      { strike: 680, mnq: 28242, values: [0, 496.4, 277.2] },
      { strike: 660, mnq: 27411, values: [0, -32.1, -79.5] },
    ],
  },
  iv_by_expiry: [
    { days: 4, iv: 7.4 },
    { days: 36, iv: 18.0 },
  ],
  iv_surface: {
    strikes: [650, 680, 710],
    expiries: [0, 4],
    iv: [
      [25.0, 25.0, 25.0],
      [12.5, 7.4, 9.8],
    ],
  },
};

const line = U.rightNowLine(levels, 28277);
assert.ok(line.indexOf("Right now:") === 0);
assert.ok(line.indexOf("Gamma Flip") > -1);
assert.ok(line.indexOf("expected move") > -1);

const rows = U.strikeRows(levels, 28277);
assert.strictEqual(rows[0].strike, 700);
const atm = rows.filter((r) => r.strike === 680)[0];
assert.strictEqual(atm.call, 1051.0);
assert.strictEqual(atm.put, -418.7);
assert.ok(Math.abs(atm.net - 632.3) < 0.05);
assert.strictEqual(atm.dist, Math.round(28242.11 - 28277));

const above = U.scenario(levels, 28300);
assert.ok(above.side.indexOf("above") > -1);
assert.ok(above.note.indexOf("today's strikes") > -1);
assert.ok(above.callWall);
assert.ok(above.putWall);
const below = U.scenario(levels, 27600);
assert.ok(below.side.indexOf("below") > -1);

const top = U.topGex(levels);
assert.strictEqual(top.length, 5);
assert.ok(Math.abs(top[0].net) >= Math.abs(top[1].net));

const bs = U.bsReadout(levels);
assert.ok(bs.S > 0);
assert.ok(bs.sigma > 0);
assert.ok(isFinite(bs.d1));
assert.ok(isFinite(bs.gamma));

const missing = U.greekMatrix(levels);
assert.strictEqual(missing.missing, true);
const withGreeks = U.greekMatrix({
  greek_matrix: [{ bucket: "1-7D", gex: 1.2, charm: 0.3, vanna: -0.4, contracts: 10 }],
});
assert.strictEqual(withGreeks.missing, false);
assert.strictEqual(withGreeks.rows[0].charm, 0.3);

const health = U.dataHealth(levels);
assert.ok(health.text.indexOf("2320") > -1);
assert.ok(health.text.indexOf("2026-12-24 18:10") > -1);

const cleaned = U.surfaceWithoutPlaceholder(levels.iv_surface);
assert.deepStrictEqual(Array.from(cleaned.expiries), [4]);
assert.ok(U.zeroDteNote({ iv_surface: { expiries: [4] }, iv_by_expiry: [{ days: 4 }] }).indexOf("0DTE") > -1);

const heat = U.heatmapForSurface(levels.heatmap);
assert.deepStrictEqual(Array.from(heat.expiries), ["1w", "1m"]);

const strip = U.hedgeStrip(levels);
assert.ok(strip.length >= 2);
assert.ok(strip.some((c) => c.tone === "calms"));
assert.ok(strip.some((c) => c.tone === "amplifies"));

assert.strictEqual(U.skewLabel([{ iv: 20 }, { iv: 10 }, { iv: 12 }]), "Fear");
assert.strictEqual(U.termLabel([{ iv: 8 }, { iv: 16 }]), "Calm");

const at = U.strikeToAt([650, 680, 710], 680);
assert.ok(Math.abs(at - 0.5) < 1e-9);
const ov = U.overlaySpec(levels, 28277, [650, 680, 710]);
assert.ok(ov.priceAt != null);
assert.ok(ov.flipAt != null);
assert.ok(ov.emLo != null && ov.emHi != null);

console.log("surfaces-utils tests passed");
