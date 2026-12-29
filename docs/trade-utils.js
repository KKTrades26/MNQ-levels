/* Shared trading helpers: do-now callout, daily bias call, red-news countdown. */
(function (root) {
  function num(n) {
    var x = Number(n);
    return isFinite(x) ? x : null;
  }

  function fmtPx(n) {
    return Math.round(Number(n)).toLocaleString("en-US");
  }

  function pts(n) {
    return Math.round(Math.abs(Number(n)));
  }

  function levelList(src) {
    if (!src) return [];
    if (Array.isArray(src)) return src;
    if (Array.isArray(src.levels)) return src.levels;
    if (Array.isArray(src.watch)) return src.watch;
    return [];
  }

  function namedLevel(list, name) {
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].name === name) return num(list[i].mnq);
    }
    return null;
  }

  function wallsOf(list, prefix) {
    var out = [];
    list.forEach(function (l) {
      if (!l || !l.name) return;
      if (l.name === prefix || l.name.indexOf(prefix + " ") === 0) {
        var px = num(l.mnq);
        if (px != null) out.push({ name: l.name, mnq: px });
      }
    });
    return out;
  }

  function regimePositive(src) {
    if (!src) return false;
    if (src.regime === "positive") return true;
    if (src.tiles && /positive/i.test(src.tiles.regime || "")) return true;
    if (typeof src.regime === "string" && /positive/i.test(src.regime)) return true;
    return false;
  }

  function extraWallsFromBias(bias) {
    var extra = [];
    if (!bias || !bias.trend) return extra;
    var up = bias.trend.up || [];
    var dn = bias.trend.down || [];
    up.forEach(function (px, i) {
      extra.push({ name: i === 0 ? "Call Wall next" : "Call Wall later", mnq: px });
    });
    dn.forEach(function (px, i) {
      extra.push({ name: i === 0 ? "Put Wall next" : "Put Wall later", mnq: px });
    });
    return extra;
  }

  function snapshot(price, src) {
    var list = levelList(src).concat(extraWallsFromBias(src));
    return {
      price: num(price),
      positive: regimePositive(src),
      putWall: namedLevel(list, "Put Wall"),
      callWall: namedLevel(list, "Call Wall"),
      flip: namedLevel(list, "G-Flip"),
      puts: wallsOf(list, "Put Wall"),
      calls: wallsOf(list, "Call Wall"),
    };
  }

  function betweenWalls(s) {
    if (s.putWall == null || s.callWall == null || s.price == null) return false;
    var lo = Math.min(s.putWall, s.callWall);
    var hi = Math.max(s.putWall, s.callWall);
    return s.price >= lo && s.price <= hi;
  }

  function sessionCall(price, src) {
    var s = snapshot(price, src);
    if (s.price == null) {
      return { call: "BALANCE", reason: "Waiting for a live MNQ price.", stall: null, stallName: null };
    }
    if (s.positive && betweenWalls(s)) {
      return {
        call: "BALANCE",
        reason: "Positive gamma, and price is between the Put Wall and Call Wall. Fade the edges.",
        stall: null,
        stallName: null,
        snap: s,
      };
    }
    var bullish = false;
    if (s.callWall != null && s.price > s.callWall) bullish = true;
    else if (s.putWall != null && s.price < s.putWall) bullish = false;
    else if (s.flip != null) bullish = s.price >= s.flip;
    else if (s.callWall != null && s.putWall != null) bullish = s.price >= (s.callWall + s.putWall) / 2;
    else bullish = s.positive ? false : true;

    if (s.putWall != null && s.price < s.putWall) bullish = false;
    if (s.callWall != null && s.price > s.callWall) bullish = true;

    if (bullish) {
      var up = nextAbove(s.calls, s.price) || (s.flip != null && s.flip > s.price ? { name: "Gamma Flip", mnq: s.flip } : null);
      return {
        call: "BULLISH",
        reason: up
          ? "Price is pushing up. Likely to stall near " + prettyName(up.name) + " at " + fmtPx(up.mnq) + "."
          : "Price is pushing up. No Call Wall is left above, so trail carefully.",
        stall: up ? up.mnq : null,
        stallName: up ? prettyName(up.name) : null,
        snap: s,
      };
    }
    var dn = nextBelow(s.puts, s.price) || (s.flip != null && s.flip < s.price ? { name: "Gamma Flip", mnq: s.flip } : null);
    return {
      call: "BEARISH",
      reason: dn
        ? "Price is pushing down. Likely to stall near " + prettyName(dn.name) + " at " + fmtPx(dn.mnq) + "."
        : "Price is pushing down. No Put Wall is left below, so trail carefully.",
      stall: dn ? dn.mnq : null,
      stallName: dn ? prettyName(dn.name) : null,
      snap: s,
    };
  }

  function prettyName(name) {
    if (!name) return "the next level";
    if (name === "G-Flip") return "Gamma Flip";
    if (name === "Call Wall next" || name === "Put Wall next") return name.replace(" next", "");
    if (name === "Call Wall later" || name === "Put Wall later") return name.replace(" later", "");
    return name;
  }

  function nextAbove(walls, price) {
    var best = null;
    walls.forEach(function (w) {
      if (w.mnq > price && (!best || w.mnq < best.mnq)) best = w;
    });
    return best;
  }

  function nextBelow(walls, price) {
    var best = null;
    walls.forEach(function (w) {
      if (w.mnq < price && (!best || w.mnq > best.mnq)) best = w;
    });
    return best;
  }

  function doNowCallout(price, src) {
    var decided = sessionCall(price, src);
    var s = decided.snap || snapshot(price, src);
    if (s.price == null) {
      return { call: decided.call, text: "Waiting for a live MNQ price.", stall: null };
    }
    if (decided.call === "BALANCE") {
      var abovePut = pts(s.price - s.putWall);
      var belowCall = pts(s.callWall - s.price);
      return {
        call: "BALANCE",
        text:
          "Price is " +
          abovePut +
          " pts above Put Wall (" +
          fmtPx(s.putWall) +
          ") and " +
          belowCall +
          " pts below Call Wall (" +
          fmtPx(s.callWall) +
          ") — chop zone, fade the edges.",
        stall: null,
      };
    }
    if (decided.call === "BULLISH") {
      var stallUp = decided.stall;
      var nameUp = decided.stallName || "Call Wall";
      if (stallUp == null) {
        return { call: "BULLISH", text: "Bullish push — no Call Wall left above. Trail carefully.", stall: null };
      }
      return {
        call: "BULLISH",
        text:
          "Bullish push — likely to stall near " +
          nameUp +
          " at " +
          fmtPx(stallUp) +
          " (+" +
          pts(stallUp - s.price) +
          " pts).",
        stall: stallUp,
      };
    }
    var stallDn = decided.stall;
    var nameDn = decided.stallName || "Put Wall";
    if (stallDn == null) {
      return { call: "BEARISH", text: "Bearish push — no Put Wall left below. Trail carefully.", stall: null };
    }
    return {
      call: "BEARISH",
      text:
        "Bearish push — likely to stall near " +
        nameDn +
        " at " +
        fmtPx(stallDn) +
        " (-" +
        pts(s.price - stallDn) +
        " pts).",
      stall: stallDn,
    };
  }

  function dailyBiasCall(price, src) {
    var decided = sessionCall(price, src);
    return {
      call: decided.call,
      reason: decided.reason,
      stall: decided.stall,
      stallName: decided.stallName,
    };
  }

  var SHORT = [
    ["non-farm", "NFP"],
    ["nonfarm", "NFP"],
    ["payroll", "NFP"],
    ["cpi", "CPI"],
    ["ppi", "PPI"],
    ["core pce", "PCE"],
    ["pce", "PCE"],
    ["fomc", "FOMC"],
    ["powell", "Powell"],
    ["fed chair", "Fed"],
    ["gdp", "GDP"],
    ["retail sales", "Retail sales"],
    ["ism", "ISM"],
    ["jolts", "JOLTS"],
    ["adp", "ADP"],
    ["durable", "Durable goods"],
    ["jobless", "Jobless claims"],
    ["claims", "Jobless claims"],
  ];

  function shortEventName(title) {
    var t = String(title || "").toLowerCase();
    for (var i = 0; i < SHORT.length; i++) {
      if (t.indexOf(SHORT[i][0]) !== -1) return SHORT[i][1];
    }
    var clean = String(title || "News").replace(/\s+(MoM|YoY|QoQ|Final|Index).*$/i, "").trim();
    return clean || "News";
  }

  function eventMs(ev) {
    if (!ev) return null;
    if (ev.iso) {
      var t = Date.parse(ev.iso);
      return isFinite(t) ? t : null;
    }
    return null;
  }

  function isHigh(ev) {
    return ev && String(ev.impact || "").toLowerCase() === "high";
  }

  function etClock(ms) {
    return new Date(ms).toLocaleTimeString("en-US", {
      timeZone: "America/New_York",
      hour: "numeric",
      minute: "2-digit",
    }) + " ET";
  }

  function etDay(ms) {
    return new Date(ms).toLocaleDateString("en-US", {
      timeZone: "America/New_York",
      weekday: "short",
    });
  }

  function groupHigh(events) {
    var highs = (events || []).filter(isHigh).map(function (ev) {
      return { ev: ev, t: eventMs(ev) };
    }).filter(function (x) { return x.t != null; });
    highs.sort(function (a, b) { return a.t - b.t; });
    var groups = [];
    highs.forEach(function (x) {
      var last = groups[groups.length - 1];
      if (last && last.t === x.t) last.items.push(x.ev);
      else groups.push({ t: x.t, items: [x.ev] });
    });
    return groups;
  }

  function groupLabel(group) {
    var names = [];
    group.items.forEach(function (ev) {
      var n = shortEventName(ev.title);
      if (names.indexOf(n) === -1) names.push(n);
    });
    if (names.length === 1) return names[0];
    if (names.length === 2) return names[0] + " + " + names[1];
    return names[0] + " + " + (names.length - 1) + " more";
  }

  function groupTime(group) {
    var ev = group.items[0] || {};
    if (ev.time) return ev.time + " ET";
    return etClock(group.t);
  }

  function formatWait(ms) {
    var sec = Math.max(0, Math.ceil(ms / 1000));
    if (sec < 60) return sec + " sec";
    var min = Math.round(sec / 60);
    if (min < 60) return min + " min";
    var h = Math.floor(min / 60);
    var m = min % 60;
    return m ? h + "h " + m + "m" : h + "h";
  }

  var NO_TRADE_BEFORE_MS = 2 * 60 * 60 * 1000; // no-trade window starts 2 hours before red news

  function redNewsCountdown(events, now) {
    now = now == null ? Date.now() : (now instanceof Date ? now.getTime() : Number(now));
    var groups = groupHigh(events);
    var live = null;
    var upcoming = null;
    var later = null;
    groups.forEach(function (g) {
      var dt = now - g.t;
      if (dt >= 0 && dt <= 15 * 60 * 1000) {
        if (!live) live = g;
      } else if (g.t > now && g.t - now <= 24 * 60 * 60 * 1000) {
        if (!upcoming) upcoming = g;
      } else if (g.t > now && !later) {
        later = g;
      }
    });

    if (live) {
      return {
        state: "live",
        tone: "live",
        text: "Red news LIVE (" + groupLabel(live) + ") — stay out",
      };
    }
    if (upcoming) {
      var wait = upcoming.t - now;
      var label = groupLabel(upcoming) + ", " + groupTime(upcoming);
      if (wait > NO_TRADE_BEFORE_MS) {
        // Far away: show the countdown only. "No trade" starts 2 hours before.
        return {
          state: "calm",
          tone: "calm",
          text: "Next red news in " + formatWait(wait) + " (" + label + ")",
        };
      }
      var hot = wait <= 60 * 60 * 1000;
      return {
        state: hot ? "alert" : "soon",
        tone: hot ? "alert" : "soon",
        text: "Red news in " + formatWait(wait) + " (" + label + ") — no trade",
      };
    }
    var nextBit = later
      ? " (next: " + groupLabel(later) + " " + etDay(later.t) + " " + groupTime(later) + ")"
      : "";
    return {
      state: "calm",
      tone: "calm",
      text: "No red news in the next 24h" + nextBit,
    };
  }

  root.MNQTrade = {
    sessionCall: sessionCall,
    doNowCallout: doNowCallout,
    dailyBiasCall: dailyBiasCall,
    redNewsCountdown: redNewsCountdown,
    shortEventName: shortEventName,
    fmtPx: fmtPx,
  };
})(typeof window !== "undefined" ? window : global);
