/* Portfolio page: local holdings, free quotes, optional encrypted sync. */
(function () {
  var API = "https://empty-hill-c668mnq-helper.keyaank28.workers.dev";
  var P = window.MNQPortfolio;
  var C = window.MNQPortfolioCrypto;
  var R = window.MNQResearch;
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  };
  var COLORS = ["#00c853", "#b266ff", "#ffc857", "#4da3ff", "#ff9800", "#69d98e", "#f07178", "#8b93a7"];

  var state = P.loadPortfolio();
  var quotes = {};
  var details = {};
  var qqqBars = [];
  var usdcad = null;
  var sortMode = "size";
  var editId = null;
  var undoHold = null;
  var syncTab = "login";
  var session = null;
  var priceNote = "Free Yahoo data, delayed a few minutes";

  function syncUrl() {
    var typed = "";
    try { typed = localStorage.getItem("mnqPortfolioSyncUrl") || ""; } catch (e) {}
    return String(typed || window.MNQ_PORTFOLIO_SYNC || "").replace(/\/+$/, "");
  }

  function api(path) {
    return fetch(API + path).then(function (r) { return r.json(); });
  }

  function money(n, cur) {
    if (n == null || !isFinite(n)) return "–";
    var sign = n < 0 ? "-" : "";
    return sign + (cur === "CAD" ? "C$" : "$") + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function pct(n) {
    if (n == null || !isFinite(n)) return "–";
    return (n >= 0 ? "+" : "") + n.toFixed(2) + "%";
  }

  function setSyncNote(text, kind) {
    var el = $("syncNote");
    el.textContent = text || "";
    el.classList.toggle("err", kind === "err");
  }

  function persist() {
    var saved = P.savePortfolio(state);
    state = saved.state;
    if (!saved.ok) {
      $("storeNote").hidden = false;
      $("storeNote").textContent = "Could not save on this device. Holdings still show on this page until you reload.";
    }
  }

  function rowsNow() {
    return state.holdings.map(function (h) {
      var q = quotes[h.ticker] || {};
      var d = details[h.ticker] || {};
      var px = q.price != null ? q.price : null;
      var value = P.holdingValue(h, px, state.currency, usdcad);
      var costNative = h.buyPrice * h.shares;
      var cost = P.toDisplay(costNative, P.nativeCurrency(h.ticker), state.currency, usdcad);
      var dayPct = q.changePct != null ? q.changePct : null;
      var dayVal = q.change != null ? P.toDisplay(q.change * h.shares, P.nativeCurrency(h.ticker), state.currency, usdcad) : null;
      var gain = value != null && cost != null ? value - cost : null;
      var gainPct = cost ? (gain / cost) * 100 : null;
      var tag = d.tag || { v: "NONE", label: px == null ? "…" : "No read." };
      var chips = d.chips || [];
      var vs = null;
      if (h.buyDate && gainPct != null && qqqBars.length) {
        var q0 = P.closeOnOrBefore(qqqBars, h.buyDate);
        var q1 = quotes.QQQ && quotes.QQQ.price;
        if (q0 && q1) vs = P.vsQqq(gainPct, ((q1 / q0) - 1) * 100);
      }
      return {
        holding: h,
        ticker: h.ticker,
        value: value || 0,
        cost: cost,
        price: px,
        dayPct: dayPct,
        dayVal: dayVal,
        gain: gain,
        gainPct: gainPct,
        tag: tag.v,
        tagLabel: tag.label,
        why: tag.why,
        chips: chips,
        sector: d.sector,
        fund: d.fund,
        vs: vs,
      };
    });
  }

  function renderTiles(rows) {
    var total = 0, day = 0, cost = 0, dayOk = false;
    rows.forEach(function (r) {
      total += r.value || 0;
      cost += r.cost || 0;
      if (r.dayVal != null) { day += r.dayVal; dayOk = true; }
    });
    var gain = total - cost;
    $("tiles").innerHTML =
      tile("Total value", money(total, state.currency), rows.length + " holding" + (rows.length === 1 ? "" : "s")) +
      tile("Today's change", dayOk ? money(day, state.currency) : "–", dayOk ? pct(total - day ? (day / (total - day)) * 100 : 0) : "Waiting for prices", day) +
      tile("Total gain", rows.length ? money(gain, state.currency) : "–", rows.length ? pct(cost ? (gain / cost) * 100 : 0) : "Add a holding", gain);
  }

  function tile(k, v, s, n) {
    var cls = n == null ? "" : n >= 0 ? " pf-ok" : " pf-bad";
    return '<div class="tile"><div class="k">' + esc(k) + '</div><div class="v' + cls + '">' + v + '</div><div class="s">' + esc(s) + "</div></div>";
  }

  function tagClass(tag) {
    if (tag === "BUY NOW" || tag === "BUY THE DIP") return "buy";
    if (tag === "WAIT FOR A DIP" || tag === "HOLD") return "wait";
    if (tag === "SELL") return "sell";
    return "";
  }

  function renderHoldings(rows) {
    if (!rows.length) {
      $("holds").innerHTML = '<div class="pf-note">No holdings yet. Add a ticker above. Example: AAPL, 2 shares, buy price 180.</div>';
      return;
    }
    var sorted = P.sortHoldings(rows, sortMode);
    var h = '<table class="pf-table"><thead><tr><th>Holding</th><th>Value</th><th>Today</th><th>Since buy</th><th></th></tr></thead><tbody>';
    sorted.forEach(function (r) {
      var hold = r.holding;
      h += '<tr class="pf-hold" data-go="' + esc(hold.ticker) + '">';
      h += "<td><b>" + esc(hold.ticker) + "</b> · " + hold.shares + " sh @ " + hold.buyPrice;
      if (hold.buyDate) h += '<div class="pf-note">Bought ' + esc(hold.buyDate) + "</div>";
      h += '<div><span class="pf-tag ' + tagClass(r.tag) + '">' + esc(r.tagLabel) + "</span>";
      (r.chips || []).forEach(function (c) {
        h += '<span class="pf-chip ' + (c === "In buy zone" ? "zone" : "earn") + '">' + esc(c) + "</span>";
      });
      h += "</div>";
      if (r.vs) h += '<div class="pf-note">' + esc(r.vs.label) + " (" + pct(r.vs.diff) + ")</div>";
      h += "</td>";
      h += "<td>" + money(r.value, state.currency) + '<div class="pf-note">' + (r.price != null ? r.price.toFixed(2) : "price pending") + "</div></td>";
      h += '<td class="' + (r.dayPct >= 0 ? "pf-ok" : "pf-bad") + '">' + pct(r.dayPct) + "</td>";
      h += '<td class="' + (r.gain >= 0 ? "pf-ok" : "pf-bad") + '">' + money(r.gain, state.currency) + '<div class="pf-note">' + pct(r.gainPct) + "</div></td>";
      h += '<td><div class="pf-actions"><button class="pf-btn" type="button" data-edit="' + esc(hold.id) + '">Edit</button><button class="pf-btn" type="button" data-del="' + esc(hold.id) + '">Remove</button></div></td>';
      h += "</tr>";
    });
    h += "</tbody></table>";
    $("holds").innerHTML = h;
  }

  function renderRating(rows) {
    var rated = P.ratePortfolio(rows);
    $("score").textContent = rows.length ? String(rated.score) : "–";
    $("scoreNote").textContent = rows.length ? "Out of 100. Each rule says how to raise it." : "Add holdings to get a score out of 100.";
    $("rules").innerHTML = rated.rules.map(function (rule) {
      return '<div class="pf-rule"><b>' + esc(rule.name) + " · " + rule.score + "/" + rule.max + "</b><div class=\"pf-note\">" + esc(rule.how) + "</div></div>";
    }).join("");
  }

  function renderDonut(rows) {
    var cv = $("donut");
    var g = cv.getContext("2d");
    var alloc = P.allocation(rows);
    g.clearRect(0, 0, cv.width, cv.height);
    var cx = 110, cy = 110, r = 86, ir = 52;
    var total = alloc.reduce(function (a, x) { return a + x.value; }, 0);
    if (!total) {
      g.fillStyle = "#1a2030";
      g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.fill();
      $("legend").innerHTML = '<span class="pf-note">Add holdings to see the mix.</span>';
      return;
    }
    var a0 = -Math.PI / 2;
    alloc.forEach(function (x, i) {
      var a1 = a0 + (x.value / total) * Math.PI * 2;
      g.beginPath();
      g.moveTo(cx, cy);
      g.fillStyle = COLORS[i % COLORS.length];
      g.arc(cx, cy, r, a0, a1);
      g.closePath();
      g.fill();
      a0 = a1;
    });
    g.fillStyle = "#12161f";
    g.beginPath(); g.arc(cx, cy, ir, 0, Math.PI * 2); g.fill();
    $("legend").innerHTML = alloc.map(function (x, i) {
      return "<span><i style=\"background:" + COLORS[i % COLORS.length] + "\"></i>" + esc(x.ticker) + " · " + x.pct.toFixed(1) + "%</span>";
    }).join("");
  }

  function renderChart() {
    var cv = $("valueChart");
    var dpr = window.devicePixelRatio || 1;
    var W = cv.clientWidth || 600, H = 220;
    cv.width = W * dpr; cv.height = H * dpr;
    var g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    var snaps = state.snapshots || [];
    if (snaps.length < 2) {
      $("chartNote").textContent = snaps.length ? "One snapshot saved today. The line appears after the next day." : "The line fills in as daily snapshots are saved.";
      return;
    }
    $("chartNote").textContent = snaps.length + " daily snapshots on this device.";
    var min = snaps[0].v, max = snaps[0].v;
    snaps.forEach(function (s) { if (s.v < min) min = s.v; if (s.v > max) max = s.v; });
    if (max === min) { max += 1; min -= 1; }
    var pad = 16;
    g.strokeStyle = "#00c853";
    g.lineWidth = 2;
    g.beginPath();
    snaps.forEach(function (s, i) {
      var x = pad + (i / (snaps.length - 1)) * (W - pad * 2);
      var y = pad + (1 - (s.v - min) / (max - min)) * (H - pad * 2);
      if (i) g.lineTo(x, y); else g.moveTo(x, y);
    });
    g.stroke();
  }

  function render() {
    try {
      var rows = rowsNow();
      $("storeNote").hidden = !state.storageNote;
      if (state.storageNote) $("storeNote").textContent = state.storageNote;
      $("chips").innerHTML = '<span class="chip">' + esc(priceNote) + "</span><span class=\"chip\">" + esc(state.currency) + "</span>";
      document.querySelectorAll("#curToggle [data-cur]").forEach(function (b) {
        b.classList.toggle("on", b.getAttribute("data-cur") === state.currency);
      });
      renderTiles(rows);
      renderHoldings(rows);
      renderRating(rows);
      renderDonut(rows);
      renderChart();
    } catch (e) {
      $("holds").innerHTML = '<div class="pf-note">The portfolio page hit a display problem, but your saved holdings were not deleted.</div>';
    }
  }

  function parseChart(ch) {
    var t = (ch && ch.timestamp) || [];
    var q = ch && ch.indicators && ch.indicators.quote && ch.indicators.quote[0];
    var o = [];
    if (!q) return o;
    for (var i = 0; i < t.length; i++) {
      if (q.close[i] != null) o.push({ t: t[i] * 1000, o: q.open[i], h: q.high[i], l: q.low[i], c: q.close[i] });
    }
    return o;
  }

  function raw(o) { return o && o.raw != null ? o.raw : (typeof o === "number" ? o : null); }

  async function loadMarket() {
    var tickers = [];
    state.holdings.forEach(function (h) { if (tickers.indexOf(h.ticker) < 0) tickers.push(h.ticker); });
    if (tickers.indexOf("QQQ") < 0) tickers.push("QQQ");
    if (tickers.indexOf("USDCAD=X") < 0) tickers.push("USDCAD=X");
    if (!tickers.length) { render(); return; }
    try {
      var q = await api("/quote?s=" + tickers.join(","));
      quotes = q || {};
      if (quotes["USDCAD=X"] && quotes["USDCAD=X"].price) usdcad = quotes["USDCAD=X"].price;
      priceNote = "Free Yahoo data, delayed a few minutes";
    } catch (e) {
      priceNote = "Prices did not load. Holdings still show from your buy prices.";
    }
    try {
      var qqq = await api("/chart?s=QQQ&range=5y&interval=1d");
      var qr = qqq.chart && qqq.chart.result && qqq.chart.result[0];
      qqqBars = qr ? parseChart(qr) : [];
    } catch (e) { qqqBars = []; }

    await Promise.all(state.holdings.map(async function (h) {
      var info = { price: quotes[h.ticker] && quotes[h.ticker].price };
      try {
        var chart = await api("/chart?s=" + h.ticker + "&range=6mo&interval=1d");
        var cr = chart.chart && chart.chart.result && chart.chart.result[0];
        var bars = cr ? parseChart(cr) : [];
        info.sma50 = R.sma(bars, 50);
        info.sma200 = R.sma(bars, 200);
        info.rsi = R.rsi(bars);
        info.low60 = R.lowN(bars, 60);
        if (info.price == null && cr && cr.meta) info.price = cr.meta.regularMarketPrice;
        info.quoteType = cr && cr.meta && cr.meta.instrumentType;
      } catch (e) {}
      try {
        var sum = await api("/summary?s=" + h.ticker);
        var bad = R.summaryUnavailable(sum);
        var qs = (!bad && sum.quoteSummary && sum.quoteSummary.result && sum.quoteSummary.result[0]) || {};
        var pr = qs.price || {};
        var fd = qs.financialData || {};
        var ap = qs.assetProfile || {};
        info.summaryBad = bad;
        info.summaryNote = bad ? R.summaryErrorText(sum) : "";
        info.quoteType = pr.quoteType || info.quoteType;
        info.mean = raw(fd.recommendationMean);
        info.nAnalysts = raw(fd.numberOfAnalystOpinions) || 0;
        info.recommendationKey = fd.recommendationKey;
        info.targetMean = raw(fd.targetMeanPrice);
        info.sector = ap.sector || "";
        var ed = raw((((qs.calendarEvents || {}).earnings || {}).earningsDate || [])[0]);
        info.earningsUnix = ed;
        info.earningsDays = R.earningsDays(ed);
      } catch (e) {
        info.summaryBad = true;
      }
      info.fund = R.isFund(info.quoteType);
      if (info.fund) info.sector = info.sector || "Fund";
      info.tag = P.researchTag(info);
      info.chips = P.chipsFor(info);
      details[h.ticker] = info;
    }));

    var rows = rowsNow();
    var total = rows.reduce(function (a, r) { return a + (r.value || 0); }, 0);
    if (rows.length && total) {
      state = P.addSnapshot(state, total);
      persist();
    }
    render();
  }

  function startEdit(id) {
    var h = state.holdings.filter(function (x) { return x.id === id; })[0];
    if (!h) return;
    editId = id;
    $("fTicker").value = h.ticker;
    $("fShares").value = h.shares;
    $("fPrice").value = h.buyPrice;
    $("fDate").value = h.buyDate || "";
    $("saveHold").textContent = "Save";
    $("cancelEdit").hidden = false;
  }

  function stopEdit() {
    editId = null;
    $("addForm").reset();
    $("saveHold").textContent = "Add";
    $("cancelEdit").hidden = true;
  }

  $("addForm").addEventListener("submit", function (e) {
    e.preventDefault();
    var holding = P.normalizeHolding({
      id: editId || undefined,
      ticker: $("fTicker").value,
      shares: $("fShares").value,
      buyPrice: $("fPrice").value,
      buyDate: $("fDate").value,
    });
    if (!holding) return;
    if (editId) {
      state.holdings = state.holdings.map(function (h) { return h.id === editId ? holding : h; });
    } else {
      state.holdings.push(holding);
    }
    persist();
    stopEdit();
    render();
    loadMarket();
    maybePush();
  });
  $("cancelEdit").onclick = stopEdit;

  $("holds").addEventListener("click", function (e) {
    var edit = e.target.getAttribute("data-edit");
    var del = e.target.getAttribute("data-del");
    if (edit) { e.stopPropagation(); startEdit(edit); return; }
    if (del) {
      e.stopPropagation();
      var gone = state.holdings.filter(function (h) { return h.id === del; })[0];
      state.holdings = state.holdings.filter(function (h) { return h.id !== del; });
      undoHold = gone || null;
      persist();
      render();
      if (undoHold) {
        $("undoBar").hidden = false;
        $("undoText").textContent = "Removed " + undoHold.ticker + ".";
      }
      maybePush();
      return;
    }
    var row = e.target.closest("[data-go]");
    if (row) location.href = "research.html?s=" + encodeURIComponent(row.getAttribute("data-go"));
  });

  $("undoBtn").onclick = function () {
    if (!undoHold) return;
    state.holdings.push(undoHold);
    undoHold = null;
    $("undoBar").hidden = true;
    persist();
    render();
    loadMarket();
    maybePush();
  };

  $("curToggle").addEventListener("click", function (e) {
    var cur = e.target.getAttribute("data-cur");
    if (!cur) return;
    state.currency = cur;
    persist();
    render();
  });

  $("sortBar").addEventListener("click", function (e) {
    var mode = e.target.getAttribute("data-sort");
    if (!mode) return;
    sortMode = mode;
    document.querySelectorAll("#sortBar [data-sort]").forEach(function (b) {
      b.classList.toggle("on", b.getAttribute("data-sort") === mode);
    });
    render();
  });

  $("copyBtn").onclick = function () {
    var text = P.backupText(state);
    $("backupBox").value = text;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        $("backupNote").textContent = "Copied. Paste it somewhere private.";
      }).catch(function () {
        $("backupNote").textContent = "Copy the text from the box.";
      });
    } else {
      $("backupNote").textContent = "Copy the text from the box.";
    }
  };

  $("pasteBtn").onclick = function () {
    try {
      var parsed = P.parseBackup($("backupBox").value);
      state.holdings = parsed.holdings;
      state.currency = parsed.currency || state.currency;
      persist();
      render();
      loadMarket();
      maybePush();
      $("backupNote").textContent = "Pasted " + state.holdings.length + " holdings.";
    } catch (err) {
      $("backupNote").textContent = "Could not read that backup. " + (err && err.message ? err.message : "");
    }
  };

  function setTab(tab) {
    syncTab = tab;
    document.querySelectorAll("#syncTabs [data-tab]").forEach(function (b) {
      b.classList.toggle("on", b.getAttribute("data-tab") === tab);
    });
    $("syncGo").textContent = tab === "create" ? "Create login" : "Log in";
    $("syncPass").autocomplete = tab === "create" ? "new-password" : "current-password";
    $("confirmWrap").hidden = tab !== "create";
    if (tab !== "create") $("syncPass2").value = "";
  }
  $("syncTabs").addEventListener("click", function (e) {
    var tab = e.target.getAttribute("data-tab");
    if (tab) setTab(tab);
  });

  $("saveUrl").onclick = function () {
    var url = $("syncUrl").value.trim().replace(/\/+$/, "");
    try { localStorage.setItem("mnqPortfolioSyncUrl", url); } catch (e) {}
    $("syncStatus").textContent = url ? "Worker URL saved on this device." : "Sync is off.";
  };

  async function postSync(path, body) {
    var url = syncUrl();
    if (!url) throw new Error("Paste your Worker URL first. The page still works without sync.");
    var r = await fetch(url + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    var j = await r.json().catch(function () { return {}; });
    if (!r.ok) {
      var err = new Error(j.error || ("Sync failed (" + r.status + ")"));
      err.status = r.status;
      err.payload = j;
      throw err;
    }
    return j;
  }

  async function maybePush() {
    if (!session) return;
    try {
      var pack = await C.encryptJson(session.aesKey, {
        currency: state.currency,
        holdings: state.holdings,
        snapshots: state.snapshots,
      });
      var saved = await postSync("/save", {
        username: session.username,
        writeToken: session.writeToken,
        ciphertext: pack.ciphertext,
        iv: pack.iv,
        expectedVersion: state.syncVersion || 1,
      });
      state.syncVersion = saved.version;
      persist();
      setSyncNote("Synced. Version " + saved.version + ".", "ok");
    } catch (e) {
      setSyncNote(e.message || "Sync did not save.", "err");
    }
  }

  $("syncForm").addEventListener("submit", async function (e) {
    e.preventDefault();
    setSyncNote("Working…");
    try {
      var inputErr = C.loginInputError($("syncUser").value, $("syncPass").value, $("syncPass2").value, syncTab === "create");
      if (inputErr) throw new Error(inputErr);
      var keys = await C.deriveFromLogin($("syncUser").value, $("syncPass").value);
      if (syncTab === "create") {
        var createdPack = await C.encryptJson(keys.aesKey, {
          currency: state.currency,
          holdings: state.holdings,
          snapshots: state.snapshots,
        });
        var created = await postSync("/create", {
          username: keys.username,
          writeToken: keys.writeToken,
          ciphertext: createdPack.ciphertext,
          iv: createdPack.iv,
        });
        session = keys;
        state.syncVersion = created.version;
        persist();
        $("syncOut").hidden = false;
        setSyncNote("Login created. Use the same username and passcode on your other device.", "ok");
      } else {
        var got = await postSync("/login", { username: keys.username, writeToken: keys.writeToken });
        var plain = await C.decryptJson(keys.aesKey, got);
        var incoming = P.normalizeState(plain);
        state.holdings = incoming.holdings;
        state.currency = incoming.currency || state.currency;
        if (incoming.snapshots && incoming.snapshots.length) state.snapshots = incoming.snapshots;
        state.syncVersion = got.version || 1;
        session = keys;
        persist();
        render();
        loadMarket();
        $("syncOut").hidden = false;
        setSyncNote("Logged in. Holdings from the cloud copy are on this device.", "ok");
      }
      $("syncPass").value = "";
      $("syncPass2").value = "";
    } catch (err) {
      setSyncNote(err.message || "Could not sync.", "err");
    }
  });

  $("syncOut").onclick = function () {
    session = null;
    $("syncOut").hidden = true;
    setSyncNote("Logged out of sync. Holdings stay on this device.");
  };

  $("syncUrl").value = syncUrl();
  $("syncStatus").textContent = syncUrl() ? "Worker URL is set. Create a login or log in." : "Sync is off. The page still works.";
  setTab("login");
  render();
  loadMarket();
  window.addEventListener("resize", renderChart);
})();
