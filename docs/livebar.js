/* Live MNQ price bar.
   Prefers the local MotiveWave bridge at http://127.0.0.1:8765/price.
   If that bridge is closed or stale, uses the freshest free quote from
   CNBC Nasdaq-100 futures or the Cloudflare Yahoo feed. */
(function (root) {
  var YAHOO_API = "https://empty-hill-c668mnq-helper.keyaank28.workers.dev";
  var CNBC_QUOTE = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=%40ND.1&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1";
  var MOTIVE_URL = "http://127.0.0.1:8765/price";
  var MOTIVE_TIMEOUT_MS = 600;
  var MOTIVE_FRESH_SEC = 5 * 60;
  var MOTIVE_POLL_MS = 2000;
  var YAHOO_POLL_MS = 10000;
  var MOTIVE_RECHECK_MS = 15000;
  var PRICE_STALE_SEC = 20 * 60;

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
    return decorateQuote({
      price: price,
      ts: ts,
      prev: finitePositive(payload.prev),
      change: payload.change != null && isFinite(Number(payload.change)) ? Number(payload.change) : null,
      changePct: payload.changePct != null && isFinite(Number(payload.changePct)) ? Number(payload.changePct) : null,
      source: "motivewave",
      delayed: false,
    }, nowMs);
  }

  function parseYahooQuote(payload) {
    var q = payload && payload["MNQ=F"];
    if (!q || q.price == null) return null;
    var price = finitePositive(q.price);
    if (price == null) return null;
    var ts = q.time != null ? tsSeconds(q.time) : null;
    var delayed = true;
    if (q.delayed === false && ts != null && Date.now() / 1000 - ts <= 90) delayed = false;
    if (q.delayed) delayed = true;
    if (ts == null) delayed = true;
    else if (Date.now() / 1000 - ts > 90) delayed = true;
    return decorateQuote({
      price: price,
      ts: ts,
      prev: q.prev,
      change: q.change,
      changePct: q.changePct,
      source: "yahoo",
      delayed: delayed,
      raw: q,
    });
  }

  function parseCnbcNumber(v) {
    if (v == null || v === "") return null;
    return finitePositive(String(v).replace(/,/g, "").replace(/%/g, "").replace("+", ""));
  }

  function parseCnbcTime(value) {
    if (!value) return null;
    var text = String(value).trim();
    if (/[+-]\d{4}$/.test(text)) text = text.slice(0, -2) + ":" + text.slice(-2);
    var ms = Date.parse(text);
    if (!isFinite(ms)) return tsSeconds(value);
    var parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(ms));
    var hh = "00", mm = "00", ss = "00";
    parts.forEach(function (p) {
      if (p.type === "hour") hh = p.value;
      if (p.type === "minute") mm = p.value;
      if (p.type === "second") ss = p.value;
    });
    // CNBC settlement quotes use YYYY-MM-DDT00:00:00, which is a date stamp.
    if (hh === "00" && mm === "00" && ss === "00") return null;
    return ms / 1000;
  }

  function parseCnbcQuote(payload) {
    var rows = payload && payload.FormattedQuoteResult && payload.FormattedQuoteResult.FormattedQuote;
    var q = rows && rows[0];
    if (!q) return null;
    var price = parseCnbcNumber(q.last);
    if (price == null) return null;
    var change = q.change != null && q.change !== "" ? Number(String(q.change).replace(/,/g, "").replace("+", "")) : null;
    var changePct = q.change_pct != null && q.change_pct !== "" ? Number(String(q.change_pct).replace(/,/g, "").replace("%", "").replace("+", "")) : null;
    return decorateQuote({
      price: price,
      ts: parseCnbcTime(q.last_time),
      prev: parseCnbcNumber(q.previous_day_closing),
      change: isFinite(change) ? change : null,
      changePct: isFinite(changePct) ? changePct : null,
      source: "cnbc",
      delayed: true,
      raw: q,
    });
  }

  function quoteAgeSec(q, nowMs) {
    if (!q || q.ts == null) return null;
    var ts = tsSeconds(q.ts);
    if (ts == null) return null;
    return ((nowMs == null ? Date.now() : nowMs) / 1000) - ts;
  }

  function etParts(ms) {
    var parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      weekday: "short",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(ms));
    var out = { weekday: "", year: 0, month: 0, day: 0, hour: 0, minute: 0 };
    parts.forEach(function (p) {
      if (p.type === "weekday") out.weekday = p.value;
      if (p.type === "year") out.year = Number(p.value);
      if (p.type === "month") out.month = Number(p.value);
      if (p.type === "day") out.day = Number(p.value);
      if (p.type === "hour") out.hour = Number(p.value);
      if (p.type === "minute") out.minute = Number(p.value);
    });
    return out;
  }

  function ymd(year, month, day) {
    return year + "-" + String(month).padStart(2, "0") + "-" + String(day).padStart(2, "0");
  }

  function observedFixed(year, month, day) {
    var dt = new Date(Date.UTC(year, month - 1, day));
    var wd = dt.getUTCDay();
    if (wd === 6) dt.setUTCDate(dt.getUTCDate() - 1);
    if (wd === 0) dt.setUTCDate(dt.getUTCDate() + 1);
    return ymd(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
  }

  function nthWeekday(year, month, weekday, n) {
    var dt = new Date(Date.UTC(year, month - 1, 1));
    var add = (weekday - dt.getUTCDay() + 7) % 7;
    dt.setUTCDate(1 + add + 7 * (n - 1));
    return ymd(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
  }

  function lastWeekday(year, month, weekday) {
    var dt = new Date(Date.UTC(year, month, 0));
    dt.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() - weekday + 7) % 7));
    return ymd(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
  }

  function easterDate(year) {
    var a = year % 19, b = Math.floor(year / 100), c = year % 100;
    var d = Math.floor(b / 4), e = b % 4, f = Math.floor((b + 8) / 25);
    var g = Math.floor((b - f + 1) / 3), h = (19 * a + b - d - g + 15) % 30;
    var i = Math.floor(c / 4), k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7;
    var m = Math.floor((a + 11 * h + 22 * l) / 451);
    var month = Math.floor((h + l - 7 * m + 114) / 31);
    var day = ((h + l - 7 * m + 114) % 31) + 1;
    return { month: month, day: day };
  }

  function cmeFullClose(year, month, day) {
    var stamp = ymd(year, month, day);
    var wd = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
    if (wd === 0 || wd === 6) return false;
    for (var y = year - 1; y <= year + 1; y++) {
      if (stamp === ymd(y, 1, 1) || stamp === observedFixed(y, 1, 1)) return true;
      if (stamp === ymd(y, 12, 25) || stamp === observedFixed(y, 12, 25)) return true;
    }
    return false;
  }

  function cmeEarlyCloseMinute(year, month, day) {
    if (cmeFullClose(year, month, day)) return null;
    var wd = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
    if (wd === 0 || wd === 6) return null;
    var stamp = ymd(year, month, day);
    var easter = easterDate(year);
    var gf = new Date(Date.UTC(year, easter.month - 1, easter.day - 2));
    if (stamp === ymd(gf.getUTCFullYear(), gf.getUTCMonth() + 1, gf.getUTCDate())) return 9 * 60 + 15;
    var holidays = [
      nthWeekday(year, 1, 1, 3),
      nthWeekday(year, 2, 1, 3),
      lastWeekday(year, 5, 1),
      observedFixed(year, 6, 19),
      observedFixed(year, 7, 4),
      nthWeekday(year, 9, 1, 1),
      nthWeekday(year, 11, 4, 4),
    ];
    if (holidays.indexOf(stamp) > -1) return 13 * 60;
    var thanksgiving = nthWeekday(year, 11, 4, 4);
    var tg = thanksgiving.split("-");
    var next = new Date(Date.UTC(+tg[0], +tg[1] - 1, +tg[2] + 1));
    if (stamp === ymd(next.getUTCFullYear(), next.getUTCMonth() + 1, next.getUTCDate())) return 13 * 60 + 15;
    if (month === 12 && day === 24 && !cmeFullClose(year, 12, 24)) return 13 * 60 + 15;
    if (month === 12 && day === 23 && new Date(Date.UTC(year, 11, 25)).getUTCDay() === 6) return 13 * 60 + 15;
    return null;
  }

  function cmeEveningReopens(year, month, day) {
    var wd = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
    if (wd === 6 || wd === 5) return false;
    if (wd === 0) return true;
    var early = cmeEarlyCloseMinute(year, month, day);
    if (early != null && early !== 13 * 60) return false;
    var next = new Date(Date.UTC(year, month - 1, day + 1));
    if (cmeFullClose(next.getUTCFullYear(), next.getUTCMonth() + 1, next.getUTCDate())) return false;
    return true;
  }

  function futuresOpen(ts) {
    var sec = tsSeconds(ts);
    var ms = sec != null ? sec * 1000 : (typeof ts === "number" ? ts : Date.parse(ts));
    if (!isFinite(ms)) return false;
    var p = etParts(ms);
    var minutes = p.hour * 60 + p.minute;
    var wdMap = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
    var wd = wdMap[p.weekday];
    if (wd === 6) return false;
    if (minutes >= 18 * 60) return cmeEveningReopens(p.year, p.month, p.day);
    if (wd === 0) return false;
    if (cmeFullClose(p.year, p.month, p.day)) return false;
    var early = cmeEarlyCloseMinute(p.year, p.month, p.day);
    var dayClose = early != null ? early : 17 * 60;
    return minutes < dayClose;
  }

  function decorateQuote(q, nowMs) {
    if (!q) return null;
    var age = quoteAgeSec(q, nowMs);
    q.ageSec = age;
    q.closedMarket = q.ts != null && !futuresOpen(q.ts);
    q.stale = q.source !== "motivewave" && (q.closedMarket || age == null || age > PRICE_STALE_SEC);
    return q;
  }

  function quoteRank(q) {
    if (!q || q.price == null) return -1;
    var ts = tsSeconds(q.ts);
    return ts == null ? 0 : ts;
  }

  function pickFreshestQuote(quotes) {
    var best = null;
    (quotes || []).forEach(function (q) {
      if (!q || q.price == null) return;
      if (!best || quoteRank(q) > quoteRank(best)) best = q;
    });
    return best;
  }

  function formatAge(ageSec) {
    if (ageSec == null || !isFinite(ageSec)) return "age unknown";
    var sec = Math.max(0, Math.round(ageSec));
    if (sec < 90) return sec + "s old";
    var min = Math.round(sec / 60);
    if (min < 90) return min + " min old";
    return Math.round(min / 60) + " h old";
  }

  function quoteClock(ts) {
    var sec = tsSeconds(ts);
    if (sec == null) return null;
    return new Date(sec * 1000).toLocaleTimeString("en-US", {
      timeZone: "America/New_York",
      hour: "numeric",
      minute: "2-digit",
      second: "2-digit",
    }) + " ET";
  }

  function priceStatus(q, nowMs) {
    q = decorateQuote(q, nowMs);
    if (!q) return { stale: true, text: "live price unavailable", ageSec: null };
    var clock = quoteClock(q.ts);
    var age = formatAge(quoteAgeSec(q, nowMs));
    var src = q.source === "motivewave" ? "MotiveWave" : q.source === "cnbc" ? "CNBC" : "Yahoo";
    if (q.source === "motivewave") {
      return { stale: false, ageSec: q.ageSec, text: "quoted " + (clock || "now") + " · " + src };
    }
    var text = "quoted " + (clock || "unknown") + " · " + age + " · " + src;
    if (q.closedMarket) text = "MARKET CLOSED · last stamp " + (clock || "unknown") + " is outside Globex hours · " + src + ". Do not treat this as a live MNQ print.";
    else if (q.stale) text = "STALE PRICE · " + text + ". Do not treat this as the current MNQ print.";
    else if (q.delayed) text += " · delayed";
    return { stale: !!q.stale, ageSec: q.ageSec, text: text };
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

  function fetchCnbc(fetchImpl) {
    fetchImpl = fetchImpl || (typeof fetch === "function" ? fetch : null);
    if (!fetchImpl) return Promise.resolve(null);
    return Promise.resolve()
      .then(function () { return fetchImpl(CNBC_QUOTE + "&t=" + Date.now()); })
      .then(function (r) { return r.json(); })
      .then(function (j) { return parseCnbcQuote(j); })
      .catch(function () { return null; });
  }

  function resolveLivePrice(fetchImpl, nowMs, preferMotive) {
    var tryMotive = preferMotive !== false;
    var first = tryMotive ? fetchMotive(fetchImpl, nowMs) : Promise.resolve(null);
    return first.then(function (motive) {
      if (motive) return decorateQuote(motive, nowMs);
      return Promise.all([fetchYahoo(fetchImpl), fetchCnbc(fetchImpl)]).then(function (pair) {
        return decorateQuote(pickFreshestQuote(pair), nowMs);
      });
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
    CNBC_QUOTE: CNBC_QUOTE,
    PRICE_STALE_SEC: PRICE_STALE_SEC,
    MOTIVE_URL: MOTIVE_URL,
    MOTIVE_TIMEOUT_MS: MOTIVE_TIMEOUT_MS,
    MOTIVE_FRESH_SEC: MOTIVE_FRESH_SEC,
    MOTIVE_POLL_MS: MOTIVE_POLL_MS,
    YAHOO_POLL_MS: YAHOO_POLL_MS,
    MOTIVE_RECHECK_MS: MOTIVE_RECHECK_MS,
    NEWS_STALE_MIN: NEWS_STALE_MIN,
    parseMotiveQuote: parseMotiveQuote,
    parseYahooQuote: parseYahooQuote,
    parseCnbcQuote: parseCnbcQuote,
    futuresOpen: futuresOpen,
    fetchMotive: fetchMotive,
    fetchYahoo: fetchYahoo,
    fetchCnbc: fetchCnbc,
    pickFreshestQuote: pickFreshestQuote,
    quoteAgeSec: quoteAgeSec,
    priceStatus: priceStatus,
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

  function paintBadge(q) {
    var el = $("lbsrc");
    if (!el) return;
    var src = q && q.source;
    if (src === "motivewave") {
      el.textContent = "LIVE · MotiveWave";
      el.style.color = "#00c853";
      el.style.borderColor = "#1d5a38";
      el.style.background = "#0f1a15";
    } else if (q && q.stale) {
      el.textContent = "STALE · " + (src === "cnbc" ? "CNBC" : "Yahoo");
      el.style.color = "#ffc857";
      el.style.borderColor = "#5c4515";
      el.style.background = "#2a2111";
    } else if (src === "cnbc") {
      el.textContent = "CNBC delayed";
      el.style.color = "#8b93a7";
      el.style.borderColor = "#1e2533";
      el.style.background = "transparent";
    } else {
      el.textContent = "Yahoo delayed";
      el.style.color = "#8b93a7";
      el.style.borderColor = "#1e2533";
      el.style.background = "transparent";
    }
  }

  function applyQuote(q) {
    if (!q || q.price == null) throw 0;
    q = decorateQuote(q);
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
    var status = priceStatus(q);
    $("lbt").textContent = status.text;
    $("lbt").style.color = status.stale ? "#ffc857" : "#8b93a7";
    $("lbt").style.fontWeight = status.stale ? "700" : "400";
    paintBadge(q);
    source = q.source;
    root.MNQ_LIVE = {
      price: q.price,
      levels: lv,
      delayed: q.source !== "motivewave" && !!q.delayed,
      source: q.source,
      ts: q.ts,
      ageSec: q.ageSec,
      stale: !!q.stale,
      statusText: status.text,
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
