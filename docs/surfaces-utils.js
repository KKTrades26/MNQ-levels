/* Helpers for the 3D views page. All numbers come from levels.json / live price. */
(function (root) {
  function num(v) {
    var n = Number(v);
    return isFinite(n) ? n : null;
  }

  function fmt(n, d) {
    if (n == null || !isFinite(n)) return "—";
    return Number(n).toLocaleString("en-US", {
      minimumFractionDigits: d == null ? 0 : d,
      maximumFractionDigits: d == null ? 0 : d,
    });
  }

  function levelByName(levels, name) {
    var hit = null;
    (levels || []).forEach(function (l) {
      if (!hit && l && l.name === name) hit = l;
    });
    return hit;
  }

  function nearestWall(levels, price, kind) {
    var best = null;
    (levels || []).forEach(function (l) {
      if (!l || !l.name) return;
      var isCall = l.name.indexOf("Call Wall") === 0;
      var isPut = l.name.indexOf("Put Wall") === 0;
      if (kind === "call" && !isCall) return;
      if (kind === "put" && !isPut) return;
      var dist = Math.abs(l.mnq - price);
      if (!best || dist < best.dist) best = { name: l.name, mnq: l.mnq, qqq: l.qqq, dist: dist };
    });
    return best;
  }

  var BS_RATE = 0.04;
  var BS_CONTRACT = 100;
  var INV_SQRT_2PI = 1 / Math.sqrt(2 * Math.PI);

  function chainReady(chain) {
    if (!chain || !(num(chain.ratio) > 0)) return false;
    if (chain._parsed && chain._parsed.n) return true;
    return !!(chain.contracts && chain.contracts.length);
  }

  function chainContracts(chain) {
    var parsed = chain && chain._parsed;
    if (parsed && parsed.rows) return parsed.rows;
    var out = [];
    ((chain && chain.contracts) || []).forEach(function (c) {
      if (!c || c.length < 6) return;
      var strike = num(c[0]), T = num(c[1]), iv = num(c[2]), oi = num(c[3]);
      if (strike == null || T == null || iv == null || oi == null) return;
      if (!(strike > 0) || !(T > 0) || !(iv > 0) || !(oi > 0)) return;
      out.push({
        strike: strike,
        T: T,
        iv: iv,
        oi: oi,
        call: !!c[4],
        bucket: c[5] == null ? 0 : Number(c[5]),
      });
    });
    return out;
  }

  function prepareChain(chain) {
    if (!chain) return null;
    var srcLen = (chain.contracts && chain.contracts.length) || 0;
    if (chain._parsed && chain._parsed.srcLen === srcLen && chain._parsed.n) return chain._parsed;
    var rows = [];
    ((chain && chain.contracts) || []).forEach(function (c) {
      if (!c || c.length < 6) return;
      var strike = num(c[0]), T = num(c[1]), iv = num(c[2]), oi = num(c[3]);
      if (strike == null || T == null || iv == null || oi == null) return;
      if (!(strike > 0) || !(T > 0) || !(iv > 0) || !(oi > 0)) return;
      rows.push({
        strike: strike,
        T: T,
        iv: iv,
        oi: oi,
        call: !!c[4],
        bucket: c[5] == null ? 0 : Number(c[5]),
      });
    });
    var n = rows.length;
    var rate = chain.r != null ? Number(chain.r) : BS_RATE;
    var strike = new Float64Array(n);
    var T = new Float64Array(n);
    var iv = new Float64Array(n);
    var oi = new Float64Array(n);
    var call = new Uint8Array(n);
    var bucket = new Int16Array(n);
    var logK = new Float64Array(n);
    var volSqrtT = new Float64Array(n);
    var drift = new Float64Array(n);
    var signedOi = new Float64Array(n);
    for (var i = 0; i < n; i++) {
      strike[i] = rows[i].strike;
      T[i] = rows[i].T;
      iv[i] = rows[i].iv;
      oi[i] = rows[i].oi;
      call[i] = rows[i].call ? 1 : 0;
      bucket[i] = rows[i].bucket;
      logK[i] = Math.log(rows[i].strike);
      volSqrtT[i] = rows[i].iv * Math.sqrt(rows[i].T);
      drift[i] = (rate + 0.5 * rows[i].iv * rows[i].iv) * rows[i].T;
      signedOi[i] = rows[i].call ? rows[i].oi : -rows[i].oi;
    }
    var parsed = {
      n: n,
      rows: rows,
      strike: strike,
      T: T,
      iv: iv,
      oi: oi,
      call: call,
      bucket: bucket,
      logK: logK,
      volSqrtT: volSqrtT,
      drift: drift,
      signedOi: signedOi,
      r: rate,
      ratio: num(chain.ratio) || 1,
      buckets: (chain.expiry_buckets || []).slice(),
      srcLen: srcLen,
    };
    try {
      Object.defineProperty(chain, "_parsed", {
        value: parsed,
        writable: true,
        enumerable: false,
        configurable: true,
      });
    } catch (e) {
      chain._parsed = parsed;
    }
    return parsed;
  }

  function bsGamma(S, K, T, iv, r) {
    r = r == null ? BS_RATE : r;
    if (!(T > 0) || !(iv > 0) || !(S > 0) || !(K > 0)) return 0;
    var sq = iv * Math.sqrt(T);
    var d1 = (Math.log(S / K) + (r + 0.5 * iv * iv) * T) / sq;
    var phi = Math.exp(-0.5 * d1 * d1) / Math.sqrt(2 * Math.PI);
    return phi / (S * iv * Math.sqrt(T));
  }

  function contractGex(c, S, r) {
    var g = bsGamma(S, c.strike, c.T, c.iv, r) * c.oi * BS_CONTRACT * S * S * 0.01;
    return c.call ? g : -g;
  }

  function parsedGex(parsed, i, S) {
    var vol = parsed.volSqrtT[i];
    if (!(S > 0) || !(vol > 0)) return 0;
    var d1 = (Math.log(S) - parsed.logK[i] + parsed.drift[i]) / vol;
    var phi = Math.exp(-0.5 * d1 * d1) * INV_SQRT_2PI;
    return parsed.signedOi[i] * S * phi / vol;
  }

  function netGex(chain, S) {
    var parsed = prepareChain(chain);
    if (!parsed || !(S > 0)) return 0;
    var logS = Math.log(S);
    var sum = 0;
    var n = parsed.n;
    var logK = parsed.logK;
    var drift = parsed.drift;
    var volSqrtT = parsed.volSqrtT;
    var signedOi = parsed.signedOi;
    for (var i = 0; i < n; i++) {
      var vol = volSqrtT[i];
      var d1 = (logS - logK[i] + drift[i]) / vol;
      var phi = Math.exp(-0.5 * d1 * d1) * INV_SQRT_2PI;
      sum += signedOi[i] * S * phi / vol;
    }
    return sum;
  }

  function gammaFlip(chain, spot) {
    var px = num(spot);
    if (!chainReady(chain) || px == null) return null;
    prepareChain(chain);
    var pts = [];
    var steps = 80;
    for (var i = 0; i <= steps; i++) {
      var S = px * (0.92 + 0.16 * i / steps);
      pts.push([S, netGex(chain, S)]);
    }
    var flip = null, best = null;
    for (var j = 0; j < pts.length - 1; j++) {
      var s1 = pts[j][0], g1 = pts[j][1], s2 = pts[j + 1][0], g2 = pts[j + 1][1];
      if (g1 === 0 || (g1 < 0) !== (g2 < 0)) {
        var x = g1 === g2 ? s1 : s1 + (s2 - s1) * (0 - g1) / (g2 - g1);
        var dist = Math.abs(x - px);
        if (best == null || dist < best) {
          best = dist;
          flip = x;
        }
      }
    }
    return flip;
  }

  function alignHeatmapBuckets(heatmap) {
    return heatmapForSurface(heatmap);
  }

  function expiryTicks(expiries) {
    var list = expiries || [];
    var yden = Math.max(list.length - 1, 1);
    return list.map(function (e, j) {
      return { at: list.length < 2 ? 0 : j / yden, s: e };
    });
  }

  function liveHeatmap(chain, levels, spotQ) {
    var H = levels && levels.heatmap;
    var parsed = prepareChain(chain);
    var buckets = (parsed && parsed.buckets && parsed.buckets.length)
      ? parsed.buckets.slice()
      : ((chain && chain.expiry_buckets && chain.expiry_buckets.length)
        ? chain.expiry_buckets.slice()
        : ((H && H.expiries) || []).slice());
    var rowsSrc = (H && H.rows) || [];
    var ratio = (parsed && parsed.ratio) || (chain && num(chain.ratio)) || (levels && num(levels.ratio)) || 1;
    var nB = buckets.length;
    var rows = rowsSrc.map(function (row) {
      var k = row.strike;
      var values = [];
      var j;
      for (j = 0; j < nB; j++) values.push(0);
      if (parsed) {
        for (var i = 0; i < parsed.n; i++) {
          if (parsed.strike[i] >= k - 2.5 && parsed.strike[i] < k + 2.5) {
            var b = parsed.bucket[i];
            if (b >= 0 && b < nB) values[b] += parsedGex(parsed, i, spotQ);
          }
        }
      }
      for (j = 0; j < nB; j++) values[j] = Math.round(values[j] / 1e6 * 10) / 10;
      return {
        strike: k,
        mnq: row.mnq != null ? row.mnq : Math.round(k * ratio * 100) / 100,
        values: values,
      };
    });
    var heat = {
      expiries: buckets,
      rows: rows,
      listed_days: H && H.listed_days,
      omitted: H && H.omitted,
    };
    return alignHeatmapBuckets(heat) || heat;
  }

  function liveStrikeRows(chain, levels, priceMnq) {
    var parsed = prepareChain(chain);
    var ratio = (parsed && parsed.ratio) || (chain && num(chain.ratio)) || (levels && num(levels.ratio)) || 1;
    var px = num(priceMnq);
    var spotQ = px != null ? px / ratio : (chain && chain.qqq_spot);
    var by = {};
    if (parsed) {
      for (var i = 0; i < parsed.n; i++) {
        var k0 = parsed.strike[i];
        var slot = by[k0] || (by[k0] = { call: 0, put: 0 });
        var g = parsedGex(parsed, i, spotQ);
        if (parsed.call[i]) slot.call += g;
        else slot.put += g;
      }
    }
    var near = Object.keys(by).map(Number).filter(function (k) {
      return spotQ != null && Math.abs(k - spotQ) <= 0.06 * spotQ;
    }).sort(function (a, b) { return a - b; });
    return near.map(function (k) {
      var call = Math.round(by[k].call / 1e6 * 10) / 10;
      var put = Math.round(by[k].put / 1e6 * 10) / 10;
      var mnq = Math.round(k * ratio * 100) / 100;
      return {
        strike: k,
        mnq: mnq,
        call: call,
        put: put,
        net: Math.round((call + put) * 10) / 10,
        dist: px != null ? Math.round(mnq - px) : null,
      };
    }).sort(function (a, b) { return b.strike - a.strike; });
  }

  function landscapeFromHeatmap(heatmap) {
    var H = heatmapForSurface(heatmap);
    if (!H || !H.rows || !H.rows.length || !H.expiries || !H.expiries.length) return null;
    var rows = H.rows.slice().reverse();
    var z = H.expiries.map(function (_e, j) {
      return rows.map(function (r) {
        var v = r.values[j] || 0;
        return (v < 0 ? -1 : 1) * Math.sqrt(Math.abs(v));
      });
    });
    var mn = Infinity, mx = -Infinity;
    z.forEach(function (r) { r.forEach(function (v) { mn = Math.min(mn, v); mx = Math.max(mx, v); }); });
    var m = Math.max(Math.abs(mn), Math.abs(mx), 0.01);
    return {
      heatmap: H,
      rows: rows,
      strikes: rows.map(function (r) { return r.strike; }),
      z: z,
      zmin: -m,
      zmax: m,
    };
  }

  function withLiveFlip(d, flipQ, ratio) {
    if (!d) return d;
    var copy = {};
    Object.keys(d).forEach(function (k) { copy[k] = d[k]; });
    var levels = (d.levels || []).slice();
    var mnq = flipQ != null && ratio ? Math.round(flipQ * ratio * 100) / 100 : null;
    var found = false;
    levels = levels.map(function (l) {
      if (l && l.name === "G-Flip" && flipQ != null) {
        found = true;
        return { name: "G-Flip", qqq: Math.round(flipQ * 100) / 100, mnq: mnq };
      }
      return l;
    });
    if (!found && flipQ != null) levels.push({ name: "G-Flip", qqq: Math.round(flipQ * 100) / 100, mnq: mnq });
    copy.levels = levels;
    return copy;
  }

  function recomputeLive(chain, levels, priceMnq) {
    if (!chainReady(chain) || !levels) return null;
    prepareChain(chain);
    var px = num(priceMnq);
    if (px == null) px = num(levels.mnq_price);
    if (px == null) return null;
    var ratio = num(chain.ratio) || num(levels.ratio) || 1;
    var spotQ = px / ratio;
    var flipQ = gammaFlip(chain, spotQ);
    var heat = liveHeatmap(chain, levels, spotQ);
    var land = landscapeFromHeatmap(heat);
    var liveLevels = withLiveFlip(levels, flipQ, ratio);
    liveLevels.heatmap = heat;
    var net = netGex(chain, spotQ);
    return {
      priceMnq: px,
      spotQ: spotQ,
      ratio: ratio,
      flipQ: flipQ,
      flipMnq: flipQ != null ? flipQ * ratio : null,
      netGex: net,
      regime: net > 0 ? "positive" : "negative",
      heatmap: heat,
      landscape: land,
      hedge: hedgeStrip({ heatmap: heat }),
      strikes: liveStrikeRows(chain, levels, px),
      levels: liveLevels,
    };
  }

  function rightNowLine(d, price) {
    if (!d) return "Waiting for the latest levels snapshot.";
    var px = num(price) != null ? num(price) : num(d.mnq_price);
    var flip = levelByName(d.levels, "G-Flip");
    var cw = nearestWall(d.levels, px, "call");
    var pw = nearestWall(d.levels, px, "put");
    var em = num(d.expected_move_mnq);
    var bits = [];
    bits.push("MNQ " + fmt(px, 0));
    if (flip) {
      var side = px >= flip.mnq ? "above" : "below";
      bits.push(side + " Gamma Flip " + fmt(flip.mnq, 0));
    }
    if (em != null) {
      var lo = (d.mnq_price || px) - em;
      var hi = (d.mnq_price || px) + em;
      var inside = px >= lo && px <= hi;
      bits.push((inside ? "inside" : "outside") + " today's ±" + fmt(em, 0) + " pt expected move");
    }
    if (pw) bits.push("Put Wall " + fmt(pw.mnq, 0));
    if (cw) bits.push("Call Wall " + fmt(cw.mnq, 0));
    return "Right now: " + bits.join(" · ") + ".";
  }

  function strikeRows(d, price) {
    var px = num(price) != null ? num(price) : num(d && d.mnq_price);
    var rows = ((d && d.gamma_by_strike) || []).map(function (r) {
      var net = (num(r.call) || 0) + (num(r.put) || 0);
      return {
        strike: r.strike,
        mnq: r.mnq,
        call: r.call,
        put: r.put,
        net: Math.round(net * 10) / 10,
        dist: px != null && r.mnq != null ? Math.round(r.mnq - px) : null,
      };
    });
    rows.sort(function (a, b) { return b.strike - a.strike; });
    return rows;
  }

  function scenario(d, hypoMnq, chain, live) {
    var px = num(hypoMnq);
    if (!d || px == null) return null;
    var liveResult = live && live.levels ? live : (chainReady(chain) ? recomputeLive(chain, d, px) : null);
    live = liveResult;
    var src = live ? live.levels : d;
    var flip = levelByName(src.levels, "G-Flip");
    var cw = nearestWall(src.levels, px, "call");
    var pw = nearestWall(src.levels, px, "put");
    var side = !flip ? "unknown" : px >= flip.mnq ? "above Gamma Flip" : "below Gamma Flip";
    var zone;
    if (live) {
      zone = live.netGex >= 0 ? "positive net GEX (moves tend to slow)" : "negative net GEX (moves tend to speed up)";
    } else {
      zone = !flip ? (d.regime === "positive" ? "positive net GEX" : "negative net GEX")
        : px >= flip.mnq ? "positive net GEX (moves tend to slow)" : "negative net GEX (moves tend to speed up)";
    }
    return {
      price: px,
      side: side,
      zone: zone,
      flip: flip ? flip.mnq : null,
      flipDist: flip ? Math.round(px - flip.mnq) : null,
      callWall: cw,
      putWall: pw,
      netGex: live ? live.netGex : null,
      live: !!live,
      note: live
        ? "Re-prices today's options chain at this MNQ price (IV & OI from last snapshot)."
        : "Uses today's strikes and walls from this snapshot, not a live reprice.",
    };
  }

  function topGex(d) {
    if (d && d.top_gex && d.top_gex.length) return d.top_gex.slice(0, 5);
    var rows = strikeRows(d, d && d.mnq_price);
    rows.sort(function (a, b) { return Math.abs(b.net) - Math.abs(a.net); });
    return rows.slice(0, 5);
  }

  function bsReadout(d) {
    var s = d && d.bs_atm;
    if (s && s.S != null && s.sigma != null) {
      return {
        S: s.S,
        K: s.K,
        T: s.T,
        sigma: s.sigma,
        d1: s.d1,
        d2: s.d2,
        gamma: s.gamma,
        oi: s.oi,
        days: s.days,
        rate: s.rate != null ? s.rate : 0.04,
        live: true,
      };
    }
    if (!d || d.qqq_price == null || d.atm_iv_pct == null) return null;
    var S = d.qqq_price;
    var sigma = d.atm_iv_pct / 100;
    var T = 1 / 252;
    var K = S;
    var sq = sigma * Math.sqrt(T);
    var d1 = (Math.log(S / K) + (0.04 + 0.5 * sigma * sigma) * T) / sq;
    var d2 = d1 - sq;
    var gamma = Math.exp(-0.5 * d1 * d1) / Math.sqrt(2 * Math.PI) / (S * sigma * Math.sqrt(T));
    return {
      S: S, K: K, T: T, sigma: sigma, d1: d1, d2: d2, gamma: gamma,
      oi: null, days: null, rate: 0.04, live: false,
    };
  }

  function greekMatrix(d) {
    if (d && d.greek_matrix && d.greek_matrix.length) {
      return { rows: d.greek_matrix, missing: false };
    }
    return {
      rows: [],
      missing: true,
      note: "Charm and Vanna by expiry appear after the next levels update. GEX walls on this page still use this snapshot.",
    };
  }

  function termSeries(d) {
    return ((d && d.iv_by_expiry) || []).map(function (x) {
      return { days: x.days, iv: x.iv, label: x.days === 0 ? "today" : x.days + "d" };
    });
  }

  function skewSeries(d) {
    var S = d && d.iv_surface;
    if (!S || !S.iv || !S.iv.length) return [];
    var row = S.iv[0];
    return (S.strikes || []).map(function (k, i) {
      return { strike: k, iv: row[i] };
    }).filter(function (p) { return p.iv != null; });
  }

  function skewLabel(series) {
    if (!series || series.length < 3) return "n/a";
    var low = series[0].iv;
    var high = series[series.length - 1].iv;
    var mid = series[Math.floor(series.length / 2)].iv;
    if (low > high + 3) return "Fear";
    if (high > low + 3) return "Chase";
    if (mid + 1 < low && mid + 1 < high) return "Smile";
    return "Flat";
  }

  function termLabel(series) {
    if (!series || series.length < 2) return "n/a";
    var near = series[0].iv;
    var far = series[series.length - 1].iv;
    if (near > far * 1.05) return "Bump";
    if (near < far * 0.95) return "Calm";
    return "Even";
  }

  function dataHealth(d) {
    if (!d) return { ok: false, text: "No snapshot" };
    var n = d.options_used;
    var t = d.generated_et || "unknown time";
    var listed = (d.heatmap && d.heatmap.listed_days) || ((d.iv_by_expiry || []).map(function (x) { return x.days; }));
    return {
      ok: n > 0,
      contracts: n,
      updated: t,
      listed: listed,
      text: (n != null ? n + " contracts" : "contracts n/a") + " · updated " + t + " ET" +
        (d.chain_kept_previous ? " · last good chain" : ""),
    };
  }

  function zeroDteNote(d) {
    if (d && d.zero_dte && d.zero_dte.note) return d.zero_dte.note;
    var days = ((d && d.iv_surface && d.iv_surface.expiries) || []).concat(
      ((d && d.iv_by_expiry) || []).map(function (x) { return x.days; })
    );
    if (days.indexOf(0) === -1) {
      return "0DTE is omitted from this snapshot (expired, weekend, holiday, or placeholder IV).";
    }
    return "";
  }

  function surfaceWithoutPlaceholder(surface) {
    if (!surface || !surface.iv) return surface;
    var expiries = [];
    var iv = [];
    (surface.iv || []).forEach(function (row, i) {
      var vals = (row || []).filter(function (v) { return v != null; });
      if (!vals.length) return;
      var share25 = vals.filter(function (v) { return Math.abs(v - 25) < 0.06; }).length / vals.length;
      var mean = vals.reduce(function (a, b) { return a + b; }, 0) / vals.length;
      var std = Math.sqrt(vals.reduce(function (a, b) { return a + (b - mean) * (b - mean); }, 0) / vals.length);
      if (share25 >= 0.8 && std < 1.2) return;
      expiries.push(surface.expiries[i]);
      iv.push(row);
    });
    return { strikes: surface.strikes, expiries: expiries, iv: iv };
  }

  function heatmapForSurface(H) {
    if (!H || !H.rows || !H.expiries) return H;
    var keep = [];
    H.expiries.forEach(function (name, j) {
      var any = H.rows.some(function (r) { return r.values && r.values[j]; });
      if (any) keep.push(j);
    });
    if (!keep.length) return H;
    return {
      expiries: keep.map(function (j) { return H.expiries[j]; }),
      rows: H.rows.map(function (r) {
        return {
          strike: r.strike,
          mnq: r.mnq,
          values: keep.map(function (j) { return r.values[j]; }),
        };
      }),
      listed_days: H.listed_days,
      omitted: H.omitted,
    };
  }

  function hedgeStrip(d) {
    var rows = ((d && d.heatmap && d.heatmap.rows) || []).slice().reverse();
    if (!rows.length) {
      rows = ((d && d.gamma_by_strike) || []).map(function (r) {
        return { strike: r.strike, mnq: r.mnq, net: (r.call || 0) + (r.put || 0) };
      });
      return rows.map(function (r) {
        return {
          strike: r.strike,
          mnq: r.mnq,
          net: r.net,
          tone: r.net >= 0 ? "calms" : "amplifies",
        };
      });
    }
    return rows.map(function (r) {
      var net = (r.values || []).reduce(function (a, b) { return a + (b || 0); }, 0);
      return {
        strike: r.strike,
        mnq: r.mnq,
        net: Math.round(net * 10) / 10,
        tone: net >= 0 ? "calms" : "amplifies",
      };
    });
  }

  function strikeToAt(strikes, q) {
    if (!strikes || !strikes.length || q == null) return null;
    if (q <= strikes[0]) return 0;
    if (q >= strikes[strikes.length - 1]) return 1;
    for (var i = 0; i < strikes.length - 1; i++) {
      if (q >= strikes[i] && q <= strikes[i + 1]) {
        var span = strikes[i + 1] - strikes[i] || 1;
        return (i + (q - strikes[i]) / span) / (strikes.length - 1);
      }
    }
    return 0.5;
  }

  function overlaySpec(d, priceMnq, strikes, liveFlipQ) {
    var ratio = d && d.ratio ? d.ratio : 1;
    var pxMnq = num(priceMnq) != null ? num(priceMnq) : num(d && d.mnq_price);
    var pxQ = pxMnq != null ? pxMnq / ratio : d.qqq_price;
    var flip = levelByName(d.levels, "G-Flip");
    var flipQ = liveFlipQ != null ? liveFlipQ : (flip ? flip.qqq : null);
    var emQ = d.expected_move_mnq != null ? d.expected_move_mnq / ratio : null;
    var spotQ = d.qqq_price;
    return {
      priceAt: strikeToAt(strikes, pxQ),
      flipAt: flipQ != null ? strikeToAt(strikes, flipQ) : null,
      emLo: emQ != null ? strikeToAt(strikes, spotQ - emQ) : null,
      emHi: emQ != null ? strikeToAt(strikes, spotQ + emQ) : null,
      priceLabel: "You are here",
      emLabel: "±EM",
    };
  }

  root.MNQSurfaces = {
    chainReady: chainReady,
    chainContracts: chainContracts,
    prepareChain: prepareChain,
    bsGamma: bsGamma,
    contractGex: contractGex,
    netGex: netGex,
    gammaFlip: gammaFlip,
    liveHeatmap: liveHeatmap,
    liveStrikeRows: liveStrikeRows,
    landscapeFromHeatmap: landscapeFromHeatmap,
    alignHeatmapBuckets: alignHeatmapBuckets,
    expiryTicks: expiryTicks,
    withLiveFlip: withLiveFlip,
    recomputeLive: recomputeLive,
    rightNowLine: rightNowLine,
    strikeRows: strikeRows,
    scenario: scenario,
    topGex: topGex,
    bsReadout: bsReadout,
    greekMatrix: greekMatrix,
    termSeries: termSeries,
    skewSeries: skewSeries,
    skewLabel: skewLabel,
    termLabel: termLabel,
    dataHealth: dataHealth,
    zeroDteNote: zeroDteNote,
    surfaceWithoutPlaceholder: surfaceWithoutPlaceholder,
    heatmapForSurface: heatmapForSurface,
    hedgeStrip: hedgeStrip,
    strikeToAt: strikeToAt,
    overlaySpec: overlaySpec,
    nearestWall: nearestWall,
    levelByName: levelByName,
  };
})(typeof window !== "undefined" ? window : global);
