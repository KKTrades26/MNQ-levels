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

  function scenario(d, hypoMnq) {
    var px = num(hypoMnq);
    if (!d || px == null) return null;
    var flip = levelByName(d.levels, "G-Flip");
    var cw = nearestWall(d.levels, px, "call");
    var pw = nearestWall(d.levels, px, "put");
    var side = !flip ? "unknown" : px >= flip.mnq ? "above Gamma Flip" : "below Gamma Flip";
    var zone = !flip ? (d.regime === "positive" ? "positive net GEX" : "negative net GEX")
      : px >= flip.mnq ? "positive net GEX (moves tend to slow)" : "negative net GEX (moves tend to speed up)";
    return {
      price: px,
      side: side,
      zone: zone,
      flip: flip ? flip.mnq : null,
      flipDist: flip ? Math.round(px - flip.mnq) : null,
      callWall: cw,
      putWall: pw,
      note: "Uses today's strikes and walls from this snapshot, not a live reprice.",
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
      text: (n != null ? n + " contracts" : "contracts n/a") + " · updated " + t + " ET",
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

  function overlaySpec(d, priceMnq, strikes) {
    var ratio = d && d.ratio ? d.ratio : 1;
    var pxMnq = num(priceMnq) != null ? num(priceMnq) : num(d && d.mnq_price);
    var pxQ = pxMnq != null ? pxMnq / ratio : d.qqq_price;
    var flip = levelByName(d.levels, "G-Flip");
    var emQ = d.expected_move_mnq != null ? d.expected_move_mnq / ratio : null;
    var spotQ = d.qqq_price;
    return {
      priceAt: strikeToAt(strikes, pxQ),
      flipAt: flip ? strikeToAt(strikes, flip.qqq) : null,
      emLo: emQ != null ? strikeToAt(strikes, spotQ - emQ) : null,
      emHi: emQ != null ? strikeToAt(strikes, spotQ + emQ) : null,
      priceLabel: "You are here",
      emLabel: "±EM",
    };
  }

  root.MNQSurfaces = {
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
