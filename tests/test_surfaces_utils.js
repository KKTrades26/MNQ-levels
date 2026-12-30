const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { execFileSync } = require("child_process");

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "surfaces-utils.js"), "utf8");
const ctx = { console, Math };
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const U = ctx.MNQSurfaces;

const liveSrc = fs.readFileSync(path.join(__dirname, "..", "docs", "livebar.js"), "utf8");
const liveCtx = {
  console,
  Math,
  Date,
  Promise,
  AbortController,
  setTimeout,
  clearTimeout,
  fetch: function () { return Promise.reject(new Error("no fetch")); },
};
liveCtx.global = liveCtx;
liveCtx.window = liveCtx;
vm.createContext(liveCtx);
vm.runInContext(liveSrc, liveCtx);
const Live = liveCtx.MNQLivePrice;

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

function pyJson(code) {
  const out = execFileSync("python3", ["-c", code], {
    cwd: path.join(__dirname, ".."),
    encoding: "utf8",
  });
  return JSON.parse(out);
}

const py = pyJson(`
import json, sys
sys.path.insert(0, "engine")
import gex
S, K, T, iv = 670.0, 675.0, 7/365.0, 0.18
call = {"call": True, "strike": K, "T": T, "iv": iv, "oi": 250.0}
put = {"call": False, "strike": K, "T": T, "iv": iv, "oi": 180.0}
print(json.dumps({
  "gamma": gex.gamma(S, K, T, iv),
  "call_gex": gex.gex_of(call, S),
  "put_gex": gex.gex_of(put, S),
  "rate": gex.RATE,
}))
`);

const jsGamma = U.bsGamma(670, 675, 7 / 365, 0.18, py.rate);
assert.ok(Math.abs(jsGamma - py.gamma) < 1e-10, "JS gamma " + jsGamma + " vs py " + py.gamma);
const jsCall = U.contractGex({ strike: 675, T: 7 / 365, iv: 0.18, oi: 250, call: true }, 670, py.rate);
const jsPut = U.contractGex({ strike: 675, T: 7 / 365, iv: 0.18, oi: 180, call: false }, 670, py.rate);
assert.ok(Math.abs(jsCall - py.call_gex) / Math.max(1, Math.abs(py.call_gex)) < 1e-9);
assert.ok(Math.abs(jsPut - py.put_gex) / Math.max(1, Math.abs(py.put_gex)) < 1e-9);
assert.ok(jsCall > 0);
assert.ok(jsPut < 0);

const compact = {
  ratio: 41.5,
  r: 0.04,
  qqq_spot: 670,
  expiry_buckets: ["1d", "1w"],
  contracts: [
    [670, 1 / 365, 0.16, 400, 1, 0],
    [670, 1 / 365, 0.17, 900, 0, 0],
    [680, 7 / 365, 0.18, 300, 1, 1],
    [660, 7 / 365, 0.19, 350, 0, 1],
    [690, 7 / 365, 0.20, 200, 1, 1],
    [650, 7 / 365, 0.21, 220, 0, 1],
  ],
};
const pyNet = pyJson(`
import json, sys
sys.path.insert(0, "engine")
import gex
rows = [
  {"call": True, "strike": 670.0, "T": 1/365.0, "iv": 0.16, "oi": 400.0},
  {"call": False, "strike": 670.0, "T": 1/365.0, "iv": 0.17, "oi": 900.0},
  {"call": True, "strike": 680.0, "T": 7/365.0, "iv": 0.18, "oi": 300.0},
  {"call": False, "strike": 660.0, "T": 7/365.0, "iv": 0.19, "oi": 350.0},
  {"call": True, "strike": 690.0, "T": 7/365.0, "iv": 0.20, "oi": 200.0},
  {"call": False, "strike": 650.0, "T": 7/365.0, "iv": 0.21, "oi": 220.0},
]
print(json.dumps({"net": sum(gex.gex_of(o, 670.0) for o in rows), "flip_spot": 670.0}))
`);
const jsNet = U.netGex(compact, 670);
assert.ok(Math.abs(jsNet - pyNet.net) / Math.max(1, Math.abs(pyNet.net)) < 1e-8, "net GEX mismatch");

const live = U.recomputeLive(compact, levels, 28277);
assert.ok(live);
assert.ok(live.landscape);
assert.ok(live.hedge.length);
assert.ok(U.chainReady(compact));
assert.ok(!U.chainReady(null));
const liveScen = U.scenario(levels, 28300, compact);
assert.ok(liveScen.live);
assert.ok(liveScen.note.indexOf("IV & OI") > -1);
const ovLive = U.overlaySpec(levels, 28350, [650, 680, 710], 668.2);
assert.ok(ovLive.priceAt != null);
assert.ok(ovLive.flipAt != null);

function jsonResponse(body, ok) {
  return Promise.resolve({
    ok: ok !== false,
    json: function () { return Promise.resolve(body); },
  });
}

async function runPollerTests() {
  const now = Date.now();
  const fresh = Live.parseMotiveQuote({ price: 28111.25, ts: now / 1000 }, now);
  assert.ok(fresh);
  assert.strictEqual(fresh.source, "motivewave");
  assert.strictEqual(Live.parseMotiveQuote({ price: 28111.25, ts: now / 1000 - 400 }, now), null);
  assert.strictEqual(Live.parseMotiveQuote({ price: -1, ts: now / 1000 }, now), null);

  const motiveFetch = function (url) {
    if (String(url).indexOf("127.0.0.1:8765/price") > -1) {
      return jsonResponse({ price: 28150.5, ts: Date.now() / 1000 });
    }
    return jsonResponse({ "MNQ=F": { price: 28000, prev: 27900, time: Date.now() / 1000, delayed: true } });
  };
  const prefer = await Live.resolveLivePrice(motiveFetch, Date.now(), true);
  assert.strictEqual(prefer.source, "motivewave");
  assert.strictEqual(prefer.price, 28150.5);

  const staleFetch = function (url) {
    if (String(url).indexOf("127.0.0.1:8765/price") > -1) {
      return jsonResponse({ price: 28150.5, ts: Date.now() / 1000 - 600 });
    }
    return jsonResponse({ "MNQ=F": { price: 28010, prev: 27900, time: Date.now() / 1000 - 700, delayed: true } });
  };
  const stale = await Live.resolveLivePrice(staleFetch, Date.now(), true);
  assert.strictEqual(stale.source, "yahoo");
  assert.strictEqual(stale.price, 28010);

  const downFetch = function (url) {
    if (String(url).indexOf("127.0.0.1:8765/price") > -1) {
      return Promise.reject(new Error("ECONNREFUSED"));
    }
    return jsonResponse({ "MNQ=F": { price: 28020, prev: 27910, time: Date.now() / 1000 - 700, delayed: true } });
  };
  const down = await Live.resolveLivePrice(downFetch, Date.now(), true);
  assert.strictEqual(down.source, "yahoo");
  assert.strictEqual(down.price, 28020);

  const html = fs.readFileSync(path.join(__dirname, "..", "docs", "surfaces.html"), "utf8");
  assert.ok(html.indexOf("Live price re-prices today's options chain in real time (IV &amp; OI from last snapshot).") > -1);
  assert.ok(html.indexOf("Reset to Live") > -1);
  assert.ok(html.indexOf("chain_compact.json") > -1);
  const livebar = fs.readFileSync(path.join(__dirname, "..", "docs", "livebar.js"), "utf8");
  assert.ok(livebar.indexOf("127.0.0.1:8765/price") > -1);
  assert.ok(livebar.indexOf("LIVE · MotiveWave") > -1);
  assert.ok(livebar.indexOf("Yahoo delayed") > -1);
  assert.ok(livebar.indexOf("quoted ") > -1);
  assert.ok(livebar.indexOf("STALE PRICE") > -1);
  assert.ok(livebar.indexOf("quote.cnbc.com") > -1);
  assert.ok(livebar.indexOf("source === \"motivewave\" || source === \"yahoo\"") === -1);
  assert.ok(html.indexOf("paintScenario(+this.value,LIVE)") > -1);
  assert.ok(html.indexOf("U.prepareChain(CHAIN)") > -1);
  assert.ok(html.indexOf("U.expiryTicks") > -1);
}

async function runCooldownTests() {
  const gate = Live.createMotiveGate(Live.MOTIVE_RECHECK_MS);
  const t0 = 1_000_000;
  assert.strictEqual(gate.shouldProbe("yahoo", t0, true), true);
  gate.noteProbe(false, t0);
  assert.strictEqual(Live.shouldProbeMotive("yahoo", t0, t0 + 10000), false);
  assert.strictEqual(gate.shouldProbe("yahoo", t0 + 10000, false), false);
  assert.strictEqual(gate.shouldProbe("yahoo", t0 + 14999, false), false);
  assert.strictEqual(gate.shouldProbe("yahoo", t0 + 15000, false), true);
  assert.strictEqual(gate.shouldProbe("motivewave", t0 + 2000, false), true);

  let motiveHits = 0;
  const closedFetch = function (url) {
    if (String(url).indexOf("127.0.0.1:8765/price") > -1) {
      motiveHits += 1;
      return Promise.reject(new Error("ECONNREFUSED"));
    }
    return jsonResponse({ "MNQ=F": { price: 28020, prev: 27910, time: Date.now() / 1000 - 700, delayed: true } });
  };

  const first = await Live.resolveLivePrice(closedFetch, t0, gate.shouldProbe("yahoo", t0, true));
  gate.noteProbe(first && first.source === "motivewave", t0);
  assert.strictEqual(first.source, "yahoo");
  assert.strictEqual(motiveHits, 1);

  const yahooTickPrefer = gate.shouldProbe("yahoo", t0 + 10000, false);
  assert.strictEqual(yahooTickPrefer, false);
  const yahooTick = await Live.resolveLivePrice(closedFetch, t0 + 10000, yahooTickPrefer);
  assert.strictEqual(yahooTick.source, "yahoo");
  assert.strictEqual(motiveHits, 1, "Yahoo 10s tick must not re-probe MotiveWave during the 15s cooldown");

  const recheckPrefer = gate.shouldProbe("yahoo", t0 + 15000, false);
  assert.strictEqual(recheckPrefer, true);
  await Live.resolveLivePrice(closedFetch, t0 + 15000, recheckPrefer);
  assert.strictEqual(motiveHits, 2);
}

function labelsMatchLandscape(live) {
  assert.ok(live && live.landscape);
  const expiries = live.landscape.heatmap.expiries;
  assert.strictEqual(live.landscape.z.length, expiries.length);
  assert.deepStrictEqual(live.heatmap.expiries, expiries);
  const ticks = U.expiryTicks(expiries);
  assert.strictEqual(ticks.length, live.landscape.z.length);
  ticks.forEach(function (tick, i) {
    assert.strictEqual(tick.s, expiries[i]);
  });
}

function runPlaceholderExpiryTests() {
  const placeholderLevels = JSON.parse(JSON.stringify(levels));
  placeholderLevels.heatmap = {
    expiries: ["0d", "1d", "1w"],
    rows: [
      { strike: 680, mnq: 28242, values: [12.4, 40.1, 18.2] },
      { strike: 660, mnq: 27411, values: [-8.1, -11.0, -6.4] },
    ],
  };
  const staleCompact = {
    ratio: 41.5,
    r: 0.04,
    qqq_spot: 670,
    expiry_buckets: ["0d", "1d", "1w"],
    contracts: [
      [680, 1 / 365, 0.16, 400, 1, 1],
      [660, 1 / 365, 0.17, 900, 0, 1],
      [680, 7 / 365, 0.18, 300, 1, 2],
      [660, 7 / 365, 0.19, 350, 0, 2],
    ],
  };
  const live = U.recomputeLive(staleCompact, placeholderLevels, 28277);
  labelsMatchLandscape(live);
  assert.deepStrictEqual(Array.from(live.landscape.heatmap.expiries), ["1d", "1w"]);
  assert.ok(live.landscape.heatmap.expiries.indexOf("0d") === -1);

  const alignedCompact = {
    ratio: 41.5,
    r: 0.04,
    qqq_spot: 670,
    expiry_buckets: ["1d", "1w"],
    contracts: [
      [680, 1 / 365, 0.16, 400, 1, 0],
      [660, 1 / 365, 0.17, 900, 0, 0],
      [680, 7 / 365, 0.18, 300, 1, 1],
      [660, 7 / 365, 0.19, 350, 0, 1],
    ],
  };
  const alignedLevels = JSON.parse(JSON.stringify(levels));
  alignedLevels.heatmap = {
    expiries: ["1d", "1w"],
    rows: [
      { strike: 680, mnq: 28242, values: [40.1, 18.2] },
      { strike: 660, mnq: 27411, values: [-11.0, -6.4] },
    ],
  };
  const aligned = U.recomputeLive(alignedCompact, alignedLevels, 28277);
  labelsMatchLandscape(aligned);
  assert.deepStrictEqual(Array.from(aligned.landscape.heatmap.expiries), ["1d", "1w"]);
}

function makeBigChain(n) {
  const contracts = [];
  const buckets = ["1d", "1w", "2w", "1m"];
  for (let i = 0; i < n; i++) {
    const strike = 620 + (i % 80);
    const bucket = i % buckets.length;
    const T = (1 + bucket * 7) / 365;
    const iv = 0.14 + (i % 9) * 0.005;
    const oi = 50 + (i % 40);
    const call = i % 2;
    contracts.push([strike, T, iv, oi, call, bucket]);
  }
  return {
    ratio: 41.5,
    r: 0.04,
    qqq_spot: 670,
    expiry_buckets: buckets,
    contracts: contracts,
  };
}

function naiveNetGex(chain, S) {
  const rows = [];
  (chain.contracts || []).forEach(function (c) {
    rows.push({ strike: c[0], T: c[1], iv: c[2], oi: c[3], call: !!c[4] });
  });
  let sum = 0;
  rows.forEach(function (c) { sum += U.contractGex(c, S, chain.r); });
  return sum;
}

function runPerfTests() {
  const big = makeBigChain(2600);
  const heatLevels = JSON.parse(JSON.stringify(levels));
  heatLevels.heatmap = {
    expiries: ["1d", "1w", "2w", "1m"],
    rows: [],
  };
  for (let k = 640; k <= 700; k += 5) {
    heatLevels.heatmap.rows.push({ strike: k, mnq: Math.round(k * 41.5), values: [1, 1, 1, 1] });
  }
  const parsed = U.prepareChain(big);
  assert.strictEqual(parsed.n, 2600);
  assert.ok(big._parsed);
  const jsNet = U.netGex(big, 670);
  const refNet = naiveNetGex(big, 670);
  assert.ok(Math.abs(jsNet - refNet) / Math.max(1, Math.abs(refNet)) < 1e-12, "parsed net GEX drifted");

  const t0 = Date.now();
  const liveA = U.recomputeLive(big, heatLevels, 28277);
  const liveB = U.recomputeLive(big, heatLevels, 28310);
  const elapsed = Date.now() - t0;
  assert.ok(liveA && liveB);
  labelsMatchLandscape(liveA);
  assert.ok(Math.abs(liveA.netGex - U.netGex(big, liveA.spotQ)) < 1e-6);
  const scen = U.scenario(heatLevels, 28310, big, liveB);
  assert.ok(scen.live);
  assert.strictEqual(scen.netGex, liveB.netGex);
  assert.ok(elapsed < 250, "two live recomputes on 2600 contracts took " + elapsed + "ms");
}

runPlaceholderExpiryTests();
runPerfTests();
runPollerTests().then(runCooldownTests).then(function () {
  console.log("surfaces-utils tests passed");
}).catch(function (err) {
  console.error(err);
  process.exit(1);
});
