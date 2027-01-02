/* Shared chart helpers for the GEX pages. */
(function (root) {
  function bucketStrike(strike, step) {
    step = step || 2;
    return Math.round(Number(strike) / step) * step;
  }

  function etParts(now) {
    now = now || new Date();
    var fmt = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      weekday: "short",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
    var parts = {};
    fmt.formatToParts(now).forEach(function (p) {
      parts[p.type] = p.value;
    });
    var dow = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 }[parts.weekday];
    return {
      date: parts.year + "-" + parts.month + "-" + parts.day,
      year: +parts.year,
      month: +parts.month,
      day: +parts.day,
      hour: +parts.hour,
      minute: +parts.minute,
      weekday: dow,
      minutes: +parts.hour * 60 + +parts.minute,
    };
  }

  function parseGeneratedET(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})$/.exec(s || "");
    if (!m) return null;
    return {
      date: m[1] + "-" + m[2] + "-" + m[3],
      year: +m[1],
      month: +m[2],
      day: +m[3],
      hour: +m[4],
      minute: +m[5],
      minutes: +m[4] * 60 + +m[5],
    };
  }

  function etWallTimeMs(g) {
    var guess = Date.UTC(g.year, g.month - 1, g.day, g.hour, g.minute);
    for (var i = 0; i < 4; i++) {
      var p = etParts(new Date(guess));
      var want = Date.UTC(g.year, g.month - 1, g.day, g.hour, g.minute);
      var got = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute);
      guess += want - got;
    }
    return guess;
  }

  function levelsAreStale(generatedEt, now) {
    var gen = parseGeneratedET(generatedEt);
    if (!gen) return false;
    now = now || new Date();
    var n = etParts(now);
    var ageH = (now.getTime() - etWallTimeMs(gen)) / 36e5;
    if (ageH > 30) return true;
    var weekday = n.weekday >= 1 && n.weekday <= 5;
    if (!weekday) return false;
    // 6:30 AM ET job + delay: after 7:30, yesterday's snapshot is stale.
    if (n.minutes >= 7 * 60 + 30 && gen.date < n.date) return true;
    var cashOpen = n.minutes >= 9 * 60 + 30 && n.minutes < 16 * 60;
    if (cashOpen && gen.date !== n.date) return true;
    // Evening jobs run ~5:00/5:30 PM ET. After 6 PM, a morning snapshot is a prior session.
    if (n.minutes >= 18 * 60 && (gen.date < n.date || gen.minutes < 16 * 60)) return true;
    return false;
  }

  function chainAgeMinutes(generatedEt, now) {
    var gen = parseGeneratedET(generatedEt);
    if (!gen) return null;
    now = now || new Date();
    return Math.max(0, (now.getTime() - etWallTimeMs(gen)) / 60000);
  }

  function formatChainAge(ageMin) {
    if (ageMin == null || !isFinite(ageMin)) return "age unknown";
    if (ageMin < 1.5) return "just updated";
    if (ageMin < 90) return Math.round(ageMin) + " min old";
    var hours = ageMin / 60;
    if (hours < 36) return (Math.round(hours * 10) / 10) + " hours old";
    return Math.round(hours / 24) + " days old";
  }

  function chainStatus(data, now) {
    data = data || {};
    now = now || new Date();
    var stamp = data.chain_last_good_et || data.generated_et || data.updated_et;
    var ageMin = chainAgeMinutes(stamp, now);
    var kept = data.chain_refresh_ok === false || data.chain_kept_previous === true;
    var n = etParts(now);
    var inWindow = n.weekday >= 1 && n.weekday <= 5 && n.minutes >= 6 * 60 + 30 && n.minutes <= 18 * 60;
    var old = ageMin != null && ((inWindow && ageMin > 45) || levelsAreStale(stamp, now));
    var ageText = formatChainAge(ageMin);
    var text;
    if (kept) {
      text = "Showing last good chain (" + ageText + "). Latest refresh failed.";
    } else {
      text = "Options chain is " + ageText;
    }
    return {
      stamp: stamp,
      ageMin: ageMin,
      keptPrevious: kept,
      stale: !!old,
      text: text,
    };
  }

  root.MNQChart = {
    bucketStrike: bucketStrike,
    levelsAreStale: levelsAreStale,
    etParts: etParts,
    parseGeneratedET: parseGeneratedET,
    chainAgeMinutes: chainAgeMinutes,
    formatChainAge: formatChainAge,
    chainStatus: chainStatus,
  };
})(typeof window !== "undefined" ? window : global);
