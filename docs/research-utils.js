/* Helpers for the Research page: today's change, ETF yield, summary errors. */
(function (root) {
  function raw(o) {
    return o && o.raw != null ? o.raw : (typeof o === "number" ? o : null);
  }

  function todayChange(quote, meta1d, fallbackPrice) {
    var px = (quote && quote.price != null) ? quote.price : fallbackPrice;
    var prev = null, chg = null, pc = null;
    if (quote) {
      if (quote.change != null && quote.changePct != null) {
        chg = Number(quote.change);
        pc = Number(quote.changePct);
        prev = quote.prev != null ? Number(quote.prev) : (px != null && chg != null ? px - chg : null);
      } else if (quote.prev != null && px != null) {
        prev = Number(quote.prev);
        chg = px - prev;
        pc = prev ? (chg / prev) * 100 : null;
      }
    }
    if ((prev == null || chg == null) && meta1d) {
      // range=1d chartPreviousClose / previousClose is yesterday, not the 1-year start.
      prev = meta1d.previousClose != null ? meta1d.previousClose : meta1d.chartPreviousClose;
      if (px == null) px = meta1d.regularMarketPrice;
      if (prev != null && px != null) {
        chg = px - prev;
        pc = prev ? (chg / prev) * 100 : null;
      }
    }
    return { px: px, prev: prev, chg: chg, pc: pc };
  }

  function dividendYieldPct(summaryDetail, keyStats) {
    var sd = summaryDetail || {};
    var ks = keyStats || {};
    var candidates = [
      raw(sd.dividendYield),
      raw(sd.yield),
      raw(sd.trailingAnnualDividendYield),
      raw(ks.yield),
      raw(ks.trailingAnnualDividendYield),
      raw(ks.dividendYield),
    ];
    for (var i = 0; i < candidates.length; i++) {
      var v = candidates[i];
      if (v == null || v === 0) continue;
      // Yahoo stores most yields as decimals (0.012 = 1.2%). Values already > 1 are percents.
      var pct = v > 1 ? v : v * 100;
      return Math.round(pct * 100) / 100;
    }
    return null;
  }

  function summaryUnavailable(payload) {
    if (!payload || typeof payload !== "object") return true;
    if (payload.error) return true;
    if (payload.retry) return true;
    if (payload.finance && payload.finance.error) return true;
    var qs = payload.quoteSummary;
    if (!qs) return true;
    if (qs.error) return true;
    if (!qs.result || !qs.result[0]) return true;
    return false;
  }

  function summaryErrorText(payload) {
    if (!payload) return "Company details did not load. Retry in a moment.";
    if (typeof payload.error === "string" && payload.error) return payload.error;
    var err = (payload.finance && payload.finance.error) || (payload.quoteSummary && payload.quoteSummary.error);
    if (err && (err.description || err.code)) {
      return "Company details are unavailable (" + (err.description || err.code) + "). Retry in a moment.";
    }
    return "Company details did not load (Yahoo crumb or summary feed). Retry in a moment.";
  }

  var RELIABLE_SOURCES = [
    "cnbc", "marketwatch", "npr", "bbc", "new york times", "nyt", "federal reserve",
    "reuters", "bloomberg", "associated press", "ap news", "ap", "abc news", "cbs news",
    "nbc news", "cnn", "wall street journal", "wsj", "financial times", "ft",
    "yahoo finance", "politico", "axios", "washington post", "fox business",
    "barron's", "barrons", "the economist", "economist", "nikkei", "dow jones",
    "the hill", "semafor", "kitco", "pbs", "npr news",
    "business wire", "businesswire", "pr newswire", "prnewswire",
    "globe newswire", "globenewswire", "accesswire", "access wire",
  ];
  var HOST_SOURCES = [
    ["cnbc.com", "CNBC"], ["marketwatch.com", "MarketWatch"], ["npr.org", "NPR"],
    ["bbc.co.uk", "BBC"], ["bbc.com", "BBC"], ["nytimes.com", "New York Times"],
    ["federalreserve.gov", "Federal Reserve"], ["reuters.com", "Reuters"],
    ["bloomberg.com", "Bloomberg"], ["apnews.com", "Associated Press"],
    ["wsj.com", "WSJ"], ["ft.com", "Financial Times"],
    ["abcnews.go.com", "ABC News"], ["abcnews.com", "ABC News"],
    ["dowjones.com", "Dow Jones"], ["washingtonpost.com", "Washington Post"],
    ["politico.com", "Politico"], ["axios.com", "Axios"], ["barrons.com", "Barron's"],
    ["businesswire.com", "Business Wire"], ["prnewswire.com", "PR Newswire"],
    ["globenewswire.com", "Globe Newswire"], ["accesswire.com", "Accesswire"],
  ];
  var OPINION_SOURCES = [
    "motley fool", "fool.com", "seeking alpha", "zacks", "investorplace",
    "investor place", "benzinga", "thestreet", "the street", "marketbeat",
    "tipranks", "gurufocus", "insider monkey", "insidermonkey", "24/7 wall",
    "247wallst", "kiplinger", "nerdwallet", "investopedia", "trefis", "tikr",
    "simply wall", "stocktwits", "moby", "reddit",
  ];

  function cleanSourceName(name) {
    var n = String(name || "").replace(/\s+/g, " ").trim();
    return n.split(/\s+-\s+/)[0].trim();
  }

  function linkHost(link) {
    try {
      var host = String(new URL(link || "", "https://example.invalid").hostname || "").toLowerCase();
      return host.indexOf("www.") === 0 ? host.slice(4) : host;
    } catch (e) {
      return "";
    }
  }

  function hostMatches(host, domain) {
    host = String(host || "").toLowerCase();
    domain = String(domain || "").toLowerCase();
    return !!(host && domain && (host === domain || host.slice(-(domain.length + 1)) === "." + domain));
  }

  function sourceFromLink(link) {
    var host = linkHost(link);
    for (var i = 0; i < HOST_SOURCES.length; i++) {
      if (hostMatches(host, HOST_SOURCES[i][0])) return HOST_SOURCES[i][1];
    }
    return "";
  }

  function sourceNameReliable(source) {
    var cleaned = cleanSourceName(source);
    var low = cleaned.toLowerCase();
    if (!low) return false;
    for (var i = 0; i < RELIABLE_SOURCES.length; i++) {
      var name = RELIABLE_SOURCES[i];
      if (low === name) return true;
      var re = new RegExp("(^|[^a-z0-9])" + name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "([^a-z0-9]|$)");
      if (re.test(low)) return true;
    }
    return false;
  }

  function reliableSource(source, link) {
    if (sourceNameReliable(source)) return true;
    return !!sourceFromLink(link);
  }

  function opinionSource(source, link, title) {
    var blob = (String(source || "") + " " + String(link || "") + " " + String(title || "")).toLowerCase();
    for (var i = 0; i < OPINION_SOURCES.length; i++) {
      if (blob.indexOf(OPINION_SOURCES[i]) !== -1) return true;
    }
    return false;
  }

  function keepReliableNews(item) {
    try {
      item = item || {};
      var title = item.title || "";
      var source = item.publisher || item.source || "";
      var link = item.link || item.url || "";
      var lowSrc = String(source).toLowerCase();
      var lowLink = String(link).toLowerCase();
      if (!title) return false;
      if (lowLink.indexOf("reddit.com") !== -1 || lowSrc === "reddit") return false;
      if (lowSrc.indexOf("video") !== -1 || lowSrc.indexOf("prediction market") !== -1) return false;
      if (opinionSource(source, link, title)) return false;
      if (!reliableSource(source, link)) return false;
      return true;
    } catch (e) {
      return false;
    }
  }

  function filterReliableNews(items) {
    try {
      return (items || []).filter(keepReliableNews);
    } catch (e) {
      return [];
    }
  }

  var NAME_SKIP = {
    inc: 1, corp: 1, corporation: 1, company: 1, companies: 1, platforms: 1,
    technologies: 1, technology: 1, holdings: 1, group: 1, the: 1, class: 1,
    ltd: 1, limited: 1, plc: 1, co: 1, and: 1, space: 1, advanced: 1, micro: 1,
    american: 1, national: 1, general: 1, united: 1, international: 1, global: 1,
    digital: 1, first: 1, capital: 1,
  };
  var TICKER_ALIASES = {
    META: ["meta", "facebook"],
    GOOGL: ["google", "alphabet"],
    GOOG: ["google", "alphabet"],
    SPCX: ["spacex", "space exploration"],
    AMD: ["amd", "advanced micro"],
    AVGO: ["broadcom"],
    NVDA: ["nvidia"],
    AAPL: ["apple"],
    MSFT: ["microsoft"],
    AMZN: ["amazon"],
  };

  function mentionsCompany(title, ticker, name) {
    try {
      var blob = " " + String(title || "").toLowerCase().replace(/[^a-z0-9 ]/g, " ") + " ";
      var tick = String(ticker || "").toLowerCase();
      if (tick && blob.indexOf(" " + tick + " ") !== -1) return true;
      var aliases = TICKER_ALIASES[String(ticker || "").toUpperCase()] || [];
      for (var i = 0; i < aliases.length; i++) {
        if (blob.indexOf(" " + aliases[i] + " ") !== -1) return true;
      }
      var words = String(name || "").toLowerCase().replace(/[^a-z0-9 ]/g, " ").split(/\s+/);
      for (var j = 0; j < words.length; j++) {
        var w = words[j];
        if (w.length >= 4 && !NAME_SKIP[w] && blob.indexOf(" " + w + " ") !== -1) return true;
      }
      return false;
    } catch (e) {
      return false;
    }
  }

  function filterCompanyNews(items, ticker, name) {
    try {
      return filterReliableNews(items).filter(function (item) {
        return mentionsCompany(item.title || "", ticker, name);
      });
    } catch (e) {
      return [];
    }
  }

  function sma(bars, n) {
    if (!bars || bars.length < n) return null;
    var s = 0;
    for (var i = bars.length - n; i < bars.length; i++) s += bars[i].c;
    return s / n;
  }

  function rsi(bars) {
    if (!bars || bars.length < 16) return null;
    var g = 0, l = 0;
    for (var i = bars.length - 14; i < bars.length; i++) {
      var d = bars[i].c - bars[i - 1].c;
      if (d > 0) g += d;
      else l -= d;
    }
    return l === 0 ? 100 : 100 - 100 / (1 + g / l);
  }

  function lowN(bars, n) {
    if (!bars || !bars.length) return null;
    var start = Math.max(0, bars.length - n);
    var lo = Infinity;
    for (var i = start; i < bars.length; i++) {
      var v = bars[i].l != null ? bars[i].l : bars[i].c;
      if (v != null && v < lo) lo = v;
    }
    return isFinite(lo) ? lo : null;
  }

  function isFund(quoteType) {
    var t = String(quoteType || "").toUpperCase().replace(/\s+/g, "");
    return t === "ETF" || t === "MUTUALFUND" || t === "INDEX" || t === "MONEYMARKET";
  }

  function buyZone(price, sma50, low60) {
    var lo = low60, hi = sma50;
    if (lo != null && hi != null && lo > hi) {
      var tmp = lo;
      lo = hi;
      hi = tmp;
    }
    var inZone = price != null && lo != null && hi != null && price >= lo && price <= hi;
    return { inZone: inZone, low: lo, high: hi };
  }

  function earningsDays(earningsUnix, nowMs) {
    if (earningsUnix == null || earningsUnix === "") return null;
    var t = Number(earningsUnix);
    if (!isFinite(t) || t <= 0) return null;
    if (t < 1e12) t *= 1000;
    var now = nowMs == null ? Date.now() : nowMs;
    return Math.round((t - now) / 864e5);
  }

  function earningsChip(days) {
    if (days == null || days < 0 || days > 7) return null;
    if (days === 0) return "Earnings today";
    if (days === 1) return "Earnings in 1 day";
    return "Earnings in " + days + " days";
  }

  // Same checklist as the Research page "What to do" box.
  function verdict(input) {
    input = input || {};
    var L = [];
    if (input.fund) {
      return { v: "NONE", why: "This is a fund, so there is no simple stock read.", L: ["Funds show No read."] };
    }
    if (input.summaryBad) {
      return {
        v: "NONE",
        why: input.summaryNote || "Company details did not load. Retry in a moment.",
        L: ["⚠️ Summary feed unavailable"],
      };
    }
    var mean = input.mean;
    var n = input.nAnalysts || 0;
    var px = input.price;
    var tgt = input.targetMean;
    var s50 = input.sma50;
    var s200 = input.sma200;
    var rs = input.rsi;
    var up = tgt && px ? (tgt / px - 1) * 100 : null;
    if (mean == null || n < 3) {
      return { v: "NONE", why: "Not enough analysts cover this stock, so there is no simple read.", L: ["⚠️ Fewer than 3 analysts"] };
    }
    var A = mean <= 2.0 ? "strong" : mean <= 2.6 ? "good" : mean <= 3.4 ? "mixed" : "weak";
    L.push((A === "strong" || A === "good" ? "✅" : A === "mixed" ? "⚠️" : "❌") + " Analysts: " + String(input.recommendationKey || "").replace("_", " ") + " (mean " + Number(mean).toFixed(1) + " of 5, " + n + " analysts)");
    if (up != null) L.push((up >= 10 ? "✅" : up >= 0 ? "⚠️" : "❌") + " Price is " + Math.abs(up).toFixed(0) + "% " + (up >= 0 ? "below" : "above") + " the average target");
    if (rs != null) L.push(rs <= 35 ? "✅ RSI " + rs.toFixed(0) + " = pushed down hard (bounce zone)" : rs >= 70 ? "⚠️ RSI " + rs.toFixed(0) + " = overheated" : "⚠️ RSI " + rs.toFixed(0) + " = normal");
    if (s50 && s200 && px != null) L.push(px > s50 && px > s200 ? "✅ Above its 50-day and 200-day average = uptrend" : px < s50 && px < s200 ? "⚠️ Below its 50-day and 200-day average = still a downtrend" : "⚠️ Mixed trend (between its averages)");
    var dd = earningsDays(input.earningsUnix, input.nowMs);
    if (dd != null && dd >= 0 && dd <= 14) L.push("⚠️ Earnings in " + dd + " days. Big move risk, so size small before it");
    var hot = rs != null && (rs >= 70 || (s50 && px > s50 * 1.12));
    var dn = s50 && px < s50;
    var v, why;
    if (A === "weak") {
      v = dn ? "SELL" : "HOLD";
      why = dn ? "Analysts are negative and the price is falling." : "Analysts are negative but the price is holding up.";
    } else if (A === "mixed") {
      v = "HOLD";
      why = "Analysts are split. No edge either way.";
    } else if (hot) {
      v = "WAIT FOR A DIP";
      why = "Analysts like it, but price ran hot. Let it cool off first.";
    } else if (rs != null && rs <= 40 && (up == null || up >= 10)) {
      v = "BUY THE DIP";
      why = "Analysts like it and it already fell. Buying in 2 or 3 smaller pieces is safer than all at once.";
    } else if (!dn && (up == null || up >= 5)) {
      v = "BUY NOW";
      why = "Analysts like it and the trend is up.";
    } else if (dn) {
      v = "WAIT FOR A DIP";
      why = "Analysts like it but it is still falling. Wait for it to settle.";
    } else {
      v = "HOLD";
      why = "Little upside left to the analysts' target.";
    }
    return { v: v, why: why, L: L };
  }

  function tagLabel(v) {
    if (!v || v === "NONE") return "No read.";
    return v;
  }

  root.MNQResearch = {
    todayChange: todayChange,
    dividendYieldPct: dividendYieldPct,
    summaryUnavailable: summaryUnavailable,
    summaryErrorText: summaryErrorText,
    reliableSource: reliableSource,
    keepReliableNews: keepReliableNews,
    filterReliableNews: filterReliableNews,
    mentionsCompany: mentionsCompany,
    filterCompanyNews: filterCompanyNews,
    sma: sma,
    rsi: rsi,
    lowN: lowN,
    isFund: isFund,
    buyZone: buyZone,
    earningsDays: earningsDays,
    earningsChip: earningsChip,
    verdict: verdict,
    tagLabel: tagLabel,
  };
})(typeof window !== "undefined" ? window : global);
