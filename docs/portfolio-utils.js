/* Portfolio math, tags, chips, rating, and device storage. */
(function (root) {
  var KEY = "mnqPortfolio";
  var RESEARCH = root.MNQResearch || null;

  function emptyState() {
    return {
      v: 1,
      currency: "USD",
      holdings: [],
      snapshots: [],
      syncVersion: 0,
      updatedAt: 0,
      storageOk: true,
      storageNote: "",
    };
  }

  function safeStorage(storage) {
    if (storage) return storage;
    try {
      if (root.localStorage) return root.localStorage;
    } catch (e) {}
    return null;
  }

  function cleanTicker(s) {
    return String(s || "").toUpperCase().replace(/[^A-Z0-9.\-^=]/g, "").slice(0, 15);
  }

  function num(v) {
    var n = Number(v);
    return isFinite(n) ? n : null;
  }

  function normalizeHolding(h) {
    if (!h || typeof h !== "object") return null;
    var ticker = cleanTicker(h.ticker);
    var shares = num(h.shares);
    var buyPrice = num(h.buyPrice);
    if (!ticker || shares == null || shares <= 0 || buyPrice == null || buyPrice < 0) return null;
    var buyDate = h.buyDate ? String(h.buyDate).slice(0, 10) : "";
    if (buyDate && !/^\d{4}-\d{2}-\d{2}$/.test(buyDate)) buyDate = "";
    return {
      id: String(h.id || ("h_" + ticker + "_" + Math.random().toString(36).slice(2, 8))),
      ticker: ticker,
      shares: shares,
      buyPrice: buyPrice,
      buyDate: buyDate || null,
    };
  }

  function normalizeState(raw) {
    var st = emptyState();
    if (!raw || typeof raw !== "object") return st;
    st.currency = raw.currency === "CAD" ? "CAD" : "USD";
    st.syncVersion = Math.max(0, parseInt(raw.syncVersion, 10) || 0);
    st.updatedAt = num(raw.updatedAt) || 0;
    var seen = {};
    (raw.holdings || []).forEach(function (h) {
      var n = normalizeHolding(h);
      if (!n) return;
      if (seen[n.id]) n.id = n.id + "_" + Math.random().toString(36).slice(2, 6);
      seen[n.id] = 1;
      st.holdings.push(n);
    });
    (raw.snapshots || []).forEach(function (s) {
      if (!s || !/^\d{4}-\d{2}-\d{2}$/.test(String(s.d || ""))) return;
      var v = num(s.v);
      if (v == null) return;
      st.snapshots.push({ d: String(s.d), v: v });
    });
    st.snapshots.sort(function (a, b) { return a.d < b.d ? -1 : a.d > b.d ? 1 : 0; });
    return st;
  }

  function loadPortfolio(storage) {
    var store = safeStorage(storage);
    var st = emptyState();
    if (!store) {
      st.storageOk = false;
      st.storageNote = "This browser blocked saved data, so holdings stay on this page only until you reload.";
      return st;
    }
    try {
      var raw = store.getItem(KEY);
      if (!raw) return st;
      return normalizeState(JSON.parse(raw));
    } catch (e) {
      st.storageOk = false;
      st.storageNote = "Saved holdings could not be read, so the page started empty instead of breaking.";
      return st;
    }
  }

  function savePortfolio(state, storage) {
    var store = safeStorage(storage);
    var st = normalizeState(state);
    st.updatedAt = Date.now();
    if (!store) return { ok: false, state: st };
    try {
      store.setItem(KEY, JSON.stringify({
        v: 1,
        currency: st.currency,
        holdings: st.holdings,
        snapshots: st.snapshots,
        syncVersion: st.syncVersion,
        updatedAt: st.updatedAt,
      }));
      return { ok: true, state: st };
    } catch (e) {
      return { ok: false, state: st };
    }
  }

  function backupText(state) {
    var st = normalizeState(state);
    return JSON.stringify({
      kind: "mnq-portfolio",
      v: 1,
      currency: st.currency,
      holdings: st.holdings.map(function (h) {
        return { ticker: h.ticker, shares: h.shares, buyPrice: h.buyPrice, buyDate: h.buyDate };
      }),
    }, null, 2);
  }

  function parseBackup(text) {
    var raw = JSON.parse(String(text || ""));
    if (raw && raw.kind && raw.kind !== "mnq-portfolio") throw new Error("That backup is not a portfolio copy.");
    var st = normalizeState(raw && raw.holdings ? raw : { holdings: raw });
    if (!st.holdings.length && !(raw && raw.holdings && raw.holdings.length === 0)) {
      throw new Error("No holdings found in that paste.");
    }
    return st;
  }

  function nativeCurrency(ticker) {
    return /\.TO$|\.V$|\.CN$/i.test(ticker) ? "CAD" : "USD";
  }

  function toDisplay(amount, fromCur, displayCur, usdcad) {
    if (amount == null) return null;
    var from = fromCur || "USD";
    var to = displayCur || "USD";
    if (from === to) return amount;
    var fx = num(usdcad);
    if (!fx || fx <= 0) return amount;
    if (from === "USD" && to === "CAD") return amount * fx;
    if (from === "CAD" && to === "USD") return amount / fx;
    return amount;
  }

  function positionLots(holdings, ticker) {
    var t = cleanTicker(ticker);
    return (holdings || []).filter(function (h) { return h.ticker === t; });
  }

  function aggregatePosition(holdings, ticker) {
    var lots = positionLots(holdings, ticker);
    if (!lots.length) return null;
    var shares = 0, cost = 0, dated = [];
    lots.forEach(function (h) {
      shares += h.shares;
      cost += h.shares * h.buyPrice;
      if (h.buyDate) dated.push(h.buyDate);
    });
    dated.sort();
    return {
      ticker: cleanTicker(ticker),
      lots: lots.length,
      shares: shares,
      buyPrice: shares ? cost / shares : 0,
      cost: cost,
      buyDate: dated[0] || null,
    };
  }

  function holdingValue(h, price, displayCur, usdcad) {
    var px = num(price);
    if (px == null) px = h.buyPrice;
    var native = px * h.shares;
    return toDisplay(native, nativeCurrency(h.ticker), displayCur, usdcad);
  }

  function todayKey(now) {
    var d = now ? new Date(now) : new Date();
    var y = d.getFullYear();
    var m = String(d.getMonth() + 1).padStart(2, "0");
    var day = String(d.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + day;
  }

  function addSnapshot(state, value, now) {
    var st = normalizeState(state);
    var d = todayKey(now);
    var v = num(value);
    if (v == null) return st;
    var found = false;
    st.snapshots = st.snapshots.map(function (s) {
      if (s.d === d) {
        found = true;
        return { d: d, v: v };
      }
      return s;
    });
    if (!found) st.snapshots.push({ d: d, v: v });
    if (st.snapshots.length > 400) st.snapshots = st.snapshots.slice(-400);
    return st;
  }

  function sortHoldings(rows, mode) {
    var list = (rows || []).slice();
    if (mode === "today") {
      list.sort(function (a, b) { return (b.dayPct || 0) - (a.dayPct || 0); });
    } else if (mode === "since") {
      list.sort(function (a, b) { return (b.gainPct || 0) - (a.gainPct || 0); });
    } else {
      list.sort(function (a, b) { return (b.value || 0) - (a.value || 0); });
    }
    return list;
  }

  function closeOnOrBefore(bars, dateStr) {
    if (!bars || !bars.length || !dateStr) return null;
    var target = Date.parse(dateStr + "T00:00:00Z");
    if (!isFinite(target)) return null;
    var best = null;
    for (var i = 0; i < bars.length; i++) {
      if (bars[i].t <= target + 864e5 - 1) best = bars[i];
      else break;
    }
    return best ? best.c : (bars[0] ? bars[0].c : null);
  }

  function vsQqq(holdingReturnPct, qqqReturnPct) {
    if (holdingReturnPct == null || qqqReturnPct == null) return null;
    var diff = holdingReturnPct - qqqReturnPct;
    return {
      diff: diff,
      label: diff >= 0 ? "Ahead of QQQ" : "Behind QQQ",
    };
  }

  function researchTag(info) {
    info = info || {};
    var R = root.MNQResearch || RESEARCH;
    if (info.fund || (R && R.isFund && R.isFund(info.quoteType))) {
      return { v: "NONE", label: "No read.", why: "This is a fund, so there is no simple stock read." };
    }
    if (!R || !R.verdict) return { v: "NONE", label: "No read.", why: "Research rules did not load." };
    var out = R.verdict(info);
    return { v: out.v, label: R.tagLabel(out.v), why: out.why, L: out.L };
  }

  function chipsFor(info) {
    info = info || {};
    var R = root.MNQResearch || RESEARCH;
    var chips = [];
    if (R && R.buyZone) {
      var z = R.buyZone(info.price, info.sma50, info.low60);
      if (z.inZone) chips.push("In buy zone");
    }
    if (R && R.earningsChip) {
      var chip = R.earningsChip(info.earningsDays);
      if (chip) chips.push(chip);
    }
    return chips;
  }

  function ratePortfolio(rows) {
    rows = rows || [];
    var rules = [];
    if (!rows.length) {
      return {
        score: 0,
        rules: [
          { name: "Not too much in one stock", score: 0, max: 25, how: "Add holdings first. Then keep any one stock near 20% or less of the total." },
          { name: "Enough holdings", score: 0, max: 25, how: "Add more holdings. About 8 or more is healthier than 1 or 2." },
          { name: "Holdings in good shape", score: 0, max: 25, how: "After prices load, this checks the Research tags on your stocks." },
          { name: "Different kinds of business", score: 0, max: 25, how: "Add holdings from different kinds of business, or a broad fund." },
        ],
      };
    }

    var total = 0;
    rows.forEach(function (r) { total += r.value || 0; });
    var maxW = 0, maxName = "";
    rows.forEach(function (r) {
      var w = total ? (r.value || 0) / total : 0;
      if (w > maxW) { maxW = w; maxName = r.ticker; }
    });
    var cScore = maxW <= 0.20 ? 25 : maxW <= 0.25 ? 20 : maxW <= 0.35 ? 12 : maxW <= 0.50 ? 6 : 0;
    rules.push({
      name: "Not too much in one stock",
      score: cScore,
      max: 25,
      how: cScore === 25
        ? "No single holding is more than about 20% of the total."
        : "Trim " + maxName + " until it is closer to 20% of the total. Right now it is about " + Math.round(maxW * 100) + "%.",
    });

    var n = rows.length;
    var nScore = n >= 10 ? 25 : n >= 8 ? 22 : n >= 5 ? 15 : n >= 3 ? 8 : n >= 1 ? 3 : 0;
    rules.push({
      name: "Enough holdings",
      score: nScore,
      max: 25,
      how: nScore >= 22
        ? "You have enough different holdings."
        : "Add more holdings. You have " + n + ". About 8 or more spreads the risk.",
    });

    var tagged = rows.filter(function (r) { return r.tag && r.tag !== "NONE" && r.tag !== "No read."; });
    var shape = 12;
    var shapeHow = "Funds with No read are skipped. Stocks tagged WAIT FOR A DIP or SELL pull this down.";
    if (tagged.length) {
      var map = { "BUY NOW": 25, "BUY THE DIP": 22, HOLD: 16, "WAIT FOR A DIP": 8, SELL: 0 };
      var sum = 0;
      tagged.forEach(function (r) { sum += map[r.tag] != null ? map[r.tag] : 12; });
      shape = Math.round(sum / tagged.length);
      var weak = tagged.filter(function (r) { return r.tag === "WAIT FOR A DIP" || r.tag === "SELL"; }).map(function (r) { return r.ticker; });
      shapeHow = weak.length
        ? "Check " + weak.join(", ") + " on the Research page. WAIT FOR A DIP or SELL lowers this score."
        : "Your tagged stocks look fine on the Research checklist.";
    } else {
      shapeHow = "No stock tags yet. Funds show No read, so they do not raise or lower this rule.";
    }
    rules.push({ name: "Holdings in good shape", score: shape, max: 25, how: shapeHow });

    var sectors = {};
    rows.forEach(function (r) {
      var s = r.sector || (r.fund ? "Fund" : "Unknown");
      sectors[s] = 1;
    });
    var sc = Object.keys(sectors).length;
    var sScore = sc >= 5 ? 25 : sc === 4 ? 20 : sc === 3 ? 14 : sc === 2 ? 8 : 2;
    rules.push({
      name: "Different kinds of business",
      score: sScore,
      max: 25,
      how: sScore === 25
        ? "Your holdings cover several kinds of business."
        : "Add a holding from a different kind of business, or a broad fund. You have " + sc + " kind" + (sc === 1 ? "" : "s") + " now.",
    });

    var score = rules.reduce(function (a, r) { return a + r.score; }, 0);
    return { score: score, rules: rules };
  }

  function allocation(rows) {
    var total = 0;
    (rows || []).forEach(function (r) { total += r.value || 0; });
    return (rows || []).map(function (r) {
      return { ticker: r.ticker, value: r.value || 0, pct: total ? ((r.value || 0) / total) * 100 : 0 };
    }).sort(function (a, b) { return b.value - a.value; });
  }

  root.MNQPortfolio = {
    KEY: KEY,
    emptyState: emptyState,
    cleanTicker: cleanTicker,
    normalizeHolding: normalizeHolding,
    normalizeState: normalizeState,
    loadPortfolio: loadPortfolio,
    savePortfolio: savePortfolio,
    backupText: backupText,
    parseBackup: parseBackup,
    nativeCurrency: nativeCurrency,
    toDisplay: toDisplay,
    positionLots: positionLots,
    aggregatePosition: aggregatePosition,
    holdingValue: holdingValue,
    todayKey: todayKey,
    addSnapshot: addSnapshot,
    sortHoldings: sortHoldings,
    closeOnOrBefore: closeOnOrBefore,
    vsQqq: vsQqq,
    researchTag: researchTag,
    chipsFor: chipsFor,
    ratePortfolio: ratePortfolio,
    allocation: allocation,
  };
})(typeof window !== "undefined" ? window : global);
