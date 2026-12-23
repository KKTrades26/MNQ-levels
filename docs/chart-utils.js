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

  root.MNQChart = {
    bucketStrike: bucketStrike,
    levelsAreStale: levelsAreStale,
    etParts: etParts,
    parseGeneratedET: parseGeneratedET,
  };
})(typeof window !== "undefined" ? window : global);
