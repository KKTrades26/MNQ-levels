/* Live MNQ price bar.
   Prefers the local MotiveWave bridge at http://127.0.0.1:8765/price.
   If that bridge is closed or stale, silently falls back to the Cloudflare Yahoo feed. */
(function (root) {
  var YAHOO_API = "https://empty-hill-c668mnq-helper.keyaank28.workers.dev";
  var MOTIVE_URL = "http://127.0.0.1:8765/price";
  var MOTIVE_TIMEOUT_MS = 600;
  var MOTIVE_FRESH_SEC = 5 * 60;
  var MOTIVE_POLL_MS = 2000;
  var YAHOO_POLL_MS = 10000;
  var MOTIVE_RECHECK_MS = 15000;

  function finitePositive(v) {
    var n = Number(v);
    return isFinite(n) && n > 0 ? n : null;
  }

  function tsSeconds(ts) {
    var n = Number(ts);
    if (!isFinite(n) || n <= 0) return null;
    if (n > 1e12) return n / 1000;
    return n;
  }

  function parseMotiveQuote(payload, nowMs) {
    if (!payload || typeof payload !== "object") return null;
    var price = finitePositive(payload.price);
    if (price == null) return null;
    var ts = tsSeconds(payload.ts);
    if (ts == null) return null;
    var nowSec = (nowMs == null ? Date.now() : nowMs) / 1000;
    if (nowSec - ts > MOTIVE_FRESH_SEC || ts - nowSec > 60) return null;
    return {
      price: price,
      ts: ts,
      prev: finitePositive(payload.prev),
      change: payload.change != null && isFinite(Number(payload.change)) ? Number(payload.change) : null,
      changePct: payload.changePct != null && isFinite(Number(payload.changePct)) ? Number(payload.changePct) : null,
      source: "motivewave",
      delayed: false,
    };
  }

  function parseYahooQuote(payload) {
    var q = payload && payload["MNQ=F"];
    if (!q || q.price == null) return null;
    var price = finitePositive(q.price);
    if (price == null) return null;
    var delayed = true;
    if (q.delayed === false && q.time != null && Date.now() / 1000 - Number(q.time) <= 90) delayed = false;
    if (q.delayed) delayed = true;
    if (q.time == null) delayed = true;
    else if (Date.now() / 1000 - Number(q.time) > 90) delayed = true;
    return {
      price: price,
      ts: q.time != null ? Number(q.time) : null,
      prev: q.prev,
      change: q.change,
      changePct: q.changePct,
      source: "yahoo",
      delayed: delayed,
      raw: q,
    };
  }

  function abortAfter(ms) {
    if (typeof AbortController === "undefined") return { signal: undefined, cancel: function () {} };
    var ctl = new AbortController();
    var timer = setTimeout(function () {
      try { ctl.abort(); } catch (e) {}
    }, ms);
    return {
      signal: ctl.signal,
      cancel: function () { clearTimeout(timer); },
    };
  }

  function fetchMotive(fetchImpl, nowMs) {
    fetchImpl = fetchImpl || (typeof fetch === "function" ? fetch : null);
    if (!fetchImpl) return Promise.resolve(null);
    var ab = abortAfter(MOTIVE_TIMEOUT_MS);
    var opts = { cache: "no-store" };
    if (ab.signal) opts.signal = ab.signal;
    return Promise.resolve()
      .then(function () { return fetchImpl(MOTIVE_URL + "?t=" + Date.now(), opts); })
      .then(function (r) {
        if (!r || !r.ok) return null;
        return r.json();
      })
      .then(function (j) { return parseMotiveQuote(j, nowMs); })
      .catch(function () { return null; })
      .then(function (q) {
        ab.cancel();
        return q;
      });
  }

  function fetchYahoo(fetchImpl) {
    fetchImpl = fetchImpl || (typeof fetch === "function" ? fetch : null);
    if (!fetchImpl) return Promise.resolve(null);
    return Promise.resolve()
      .then(function () { return fetchImpl(YAHOO_API + "/quote?s=MNQ%3DF&t=" + Date.now()); })
      .then(function (r) { return r.json(); })
      .then(function (j) { return parseYahooQuote(j); })
      .catch(function () { return null; });
  }

  function resolveLivePrice(fetchImpl, nowMs, preferMotive) {
    var tryMotive = preferMotive !== false;
    var first = tryMotive ? fetchMotive(fetchImpl, nowMs) : Promise.resolve(null);
    return first.then(function (motive) {
      if (motive) return motive;
      return fetchYahoo(fetchImpl);
    });
  }

  function shouldProbeMotive(source, lastFailAt, nowMs, recheckMs) {
    recheckMs = recheckMs == null ? MOTIVE_RECHECK_MS : recheckMs;
    if (source === "motivewave") return true;
    if (lastFailAt == null) return true;
    nowMs = nowMs == null ? Date.now() : nowMs;
    return nowMs - lastFailAt >= recheckMs;
  }

  function createMotiveGate(recheckMs) {
    recheckMs = recheckMs == null ? MOTIVE_RECHECK_MS : recheckMs;
    var lastFailAt = null;
    var probedOnce = false;
    return {
      recheckMs: recheckMs,
      lastFailAt: function () { return lastFailAt; },
      probedOnce: function () { return probedOnce; },
      shouldProbe: function (source, nowMs, force) {
        nowMs = nowMs == null ? Date.now() : nowMs;
        if (force) return true;
        if (source === "motivewave") return true;
        if (!probedOnce) return true;
        return shouldProbeMotive(source, lastFailAt, nowMs, recheckMs);
      },
      noteProbe: function (ok, nowMs) {
        probedOnce = true;
        nowMs = nowMs == null ? Date.now() : nowMs;
        lastFailAt = ok ? null : nowMs;
      },
    };
  }

  var NEWS_STALE_MIN = 15;

  function parseUpdatedEt(stamp) {
    var m = String(stamp || "").match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
    if (!m) return null;
    var utc = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], 0);
    for (var i = 0; i < 4; i++) {
      var parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "America/New_York",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      }).formatToParts(new Date(utc));
      var got = {};
      parts.forEach(function (p) { got[p.type] = p.value; });
      var asUtc = Date.UTC(+got.year, +got.month - 1, +got.day, +got.hour, +got.minute, 0);
      var want = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], 0);
      var diff = want - asUtc;
      if (!diff) break;
      utc += diff;
    }
    return utc;
  }

  function newsAgeMin(stamp, nowMs) {
    var ts = parseUpdatedEt(stamp);
    if (ts == null) return null;
    return ((nowMs == null ? Date.now() : nowMs) - ts) / 60000;
  }

  function newsStatus(stamp, nowMs, staleMin) {
    staleMin = staleMin == null ? NEWS_STALE_MIN : staleMin;
    var age = newsAgeMin(stamp, nowMs);
    if (age == null) {
      return { stale: true, text: "News last updated: unknown", ageMin: null };
    }
    var when = new Date(parseUpdatedEt(stamp)).toLocaleString("en-US", {
      timeZone: "America/New_York",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    }) + " ET";
    if (age > staleMin) {
      return {
        stale: true,
        ageMin: age,
        text: "News is stale. Last updated " + when + " (" + Math.round(age) + " min ago).",
      };
    }
    return { stale: false, ageMin: age, text: "News last updated " + when };
  }

  root.MNQLivePrice = {
    YAHOO_API: YAHOO_API,
    MOTIVE_URL: MOTIVE_URL,
    MOTIVE_TIMEOUT_MS: MOTIVE_TIMEOUT_MS,
    MOTIVE_FRESH_SEC: MOTIVE_FRESH_SEC,
    MOTIVE_POLL_MS: MOTIVE_POLL_MS,
    YAHOO_POLL_MS: YAHOO_POLL_MS,
    MOTIVE_RECHECK_MS: MOTIVE_RECHECK_MS,
    NEWS_STALE_MIN: NEWS_STALE_MIN,
    parseMotiveQuote: parseMotiveQuote,
    parseYahooQuote: parseYahooQuote,
    fetchMotive: fetchMotive,
    fetchYahoo: fetchYahoo,
    resolveLivePrice: resolveLivePrice,
    shouldProbeMotive: shouldProbeMotive,
    createMotiveGate: createMotiveGate,
    parseUpdatedEt: parseUpdatedEt,
    newsAgeMin: newsAgeMin,
    newsStatus: newsStatus,
  };

  if (typeof document === "undefined") return;
  var nav = document.querySelector(".nav");
  if (!nav) return;

  var bar = document.createElement("div");
  bar.style.cssText = "display:flex;flex-wrap:wrap;align-items:center;gap:14px;background:#12161f;border:1px solid #1e2533;border-radius:14px;padding:12px 16px;margin:14px 0 0;font-variant-numeric:tabular-nums";
  bar.innerHTML = '<span style="font-size:12px;font-weight:600;letter-spacing:.06em;color:#8b93a7">MNQ LIVE</span><span id="lbp" style="font-size:24px;font-weight:700">…</span><span id="lbc" style="font-size:15px;font-weight:600"></span><span id="lbsrc" style="font-size:12px;font-weight:700;letter-spacing:.04em;border-radius:999px;padding:4px 10px;border:1px solid #1e2533;color:#8b93a7"></span><span id="lbn" style="font-size:13px;color:#aab2c5;flex:1 1 260px"></span><span id="lbt" style="font-size:12px;color:#8b93a7"></span>';
  nav.parentNode.insertBefore(bar, nav.nextSibling);

  var newsBar = document.createElement("div");
  newsBar.id = "newsstat";
  newsBar.className = "newsstat";
  newsBar.textContent = "News last updated: checking…";
  bar.parentNode.insertBefore(newsBar, bar.nextSibling);

  function paintNewsStatus(stamp) {
    var info = newsStatus(stamp);
    newsBar.className = "newsstat" + (info.stale ? " stale" : "");
    newsBar.textContent = info.text;
  }

  function loadNewsStatus() {
    fetch("data/live.json?t=" + Date.now())
      .then(function (r) { return r.json(); })
      .then(function (d) { paintNewsStatus(d && d.updated_et); })
      .catch(function () {
        newsBar.className = "newsstat stale";
        newsBar.textContent = "News last updated: could not load live.json";
      });
  }
  loadNewsStatus();
  setInterval(loadNewsStatus, 60000);

  var $ = function (i) { return document.getElementById(i); };
  var lv = null;
  var fx = function (n) { return Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
  var source = "yahoo";
  var pollTimer = null;
  var probeTimer = null;
  var lastPrev = null;
  var motiveGate = createMotiveGate();
  var initialTick = true;

  fetch("data/levels.json?t=" + Date.now()).then(function (r) { return r.json(); }).then(function (d) {
    lv = d;
    root.MNQ_LIVE = root.MNQ_LIVE || {};
    root.MNQ_LIVE.levels = d;
    tick();
  }).catch(function () { tick(); });

  function etClock(d) {
    return d.toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit", second: "2-digit" }) + " ET";
  }

  function paintBadge(src) {
    var el = $("lbsrc");
    if (!el) return;
    if (src === "motivewave") {
      el.textContent = "LIVE · MotiveWave";
      el.style.color = "#00c853";
      el.style.borderColor = "#1d5a38";
      el.style.background = "#0f1a15";
    } else {
      el.textContent = "Yahoo (~10m delay)";
      el.style.color = "#8b93a7";
      el.style.borderColor = "#1e2533";
      el.style.background = "transparent";
    }
  }

  function applyQuote(q) {
    if (!q || q.price == null) throw 0;
    var prev = q.prev != null ? q.prev : lastPrev;
    if (q.prev != null) lastPrev = q.prev;
    var ch = q.change != null ? q.change : (prev != null ? q.price - prev : 0);
    var pc = q.changePct != null ? q.changePct : (prev ? ch / prev * 100 : 0);
    $("lbp").textContent = fx(q.price);
    $("lbc").textContent = (ch >= 0 ? "+" : "") + fx(ch) + " (" + (pc >= 0 ? "+" : "") + Number(pc).toFixed(2) + "%)";
    $("lbc").style.color = ch >= 0 ? "#00c853" : "#b266ff";
    if (lv && lv.levels) {
      var up = null, dn = null;
      lv.levels.forEach(function (l) {
        var d = l.mnq - q.price;
        if (d >= 0 && (!up || d < up.d)) up = { n: l.name, d: d };
        if (d < 0 && (!dn || -d < dn.d)) dn = { n: l.name, d: -d };
      });
      $("lbn").innerHTML = (up ? 'Next above: <b style="color:#e6e9ef">' + up.n + "</b> " + Math.round(up.d) + " pts" : "") + (up && dn ? " &nbsp;&middot;&nbsp; " : "") + (dn ? 'Next below: <b style="color:#e6e9ef">' + dn.n + "</b> " + Math.round(dn.d) + " pts" : "");
    }
    var stamp = "updated " + etClock(new Date());
    if (q.source !== "motivewave" && q.delayed) stamp += " · ~10m delayed";
    $("lbt").textContent = stamp;
    paintBadge(q.source);
    source = q.source;
    root.MNQ_LIVE = {
      price: q.price,
      levels: lv,
      delayed: q.source !== "motivewave" && !!q.delayed,
      source: q.source,
    };
    try { root.dispatchEvent(new CustomEvent("mnq-live", { detail: root.MNQ_LIVE })); } catch (e) {}
  }

  function schedule() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(tick, source === "motivewave" ? MOTIVE_POLL_MS : YAHOO_POLL_MS);
    if (probeTimer) clearInterval(probeTimer);
    probeTimer = null;
    if (source !== "motivewave") {
      probeTimer = setInterval(probeMotive, MOTIVE_RECHECK_MS);
    }
  }

  function probeMotive() {
    if (document.hidden) return;
    var now = Date.now();
    if (!motiveGate.shouldProbe(source, now, false)) return;
    fetchMotive().then(function (q) {
      motiveGate.noteProbe(!!q, Date.now());
      if (!q) return;
      applyQuote(q);
      schedule();
    });
  }

  function tick(opts) {
    if (document.hidden) return;
    opts = opts || {};
    var now = Date.now();
    var preferMotive = source === "motivewave" || !!opts.preferMotive || initialTick;
    initialTick = false;
    if (preferMotive && source !== "motivewave" && !motiveGate.shouldProbe(source, now, !!opts.preferMotive)) {
      preferMotive = false;
    }
    resolveLivePrice(null, now, preferMotive).then(function (q) {
      if (preferMotive) motiveGate.noteProbe(!!(q && q.source === "motivewave"), Date.now());
      if (!q) {
        $("lbt").textContent = "live price unavailable";
        return;
      }
      var changed = q.source !== source;
      applyQuote(q);
      if (changed || !pollTimer) schedule();
    }).catch(function () {
      if (preferMotive) motiveGate.noteProbe(false, Date.now());
      $("lbt").textContent = "live price unavailable";
    });
  }

  tick({ preferMotive: true });
  schedule();
  document.addEventListener("visibilitychange", function () { tick(); });
})(typeof window !== "undefined" ? window : global);
