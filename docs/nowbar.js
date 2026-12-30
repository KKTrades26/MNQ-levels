/* Red-news countdown and live "what to do now" callout. */
(function () {
  var T = window.MNQTrade;
  if (!T) return;
  var newsEl = document.getElementById("rednews");
  var nowEl = document.getElementById("donow");
  var callEl = document.getElementById("biascall");
  if (!newsEl && !nowEl && !callEl) return;

  var levels = null;
  var bias = null;
  var events = [];
  var livePrice = null;
  var liveMeta = null;

  function src() {
    if (levels) return levels;
    return bias;
  }

  function priceNow() {
    if (livePrice != null) return livePrice;
    if (window.MNQ_LIVE && window.MNQ_LIVE.price != null) return window.MNQ_LIVE.price;
    // Bias page already stores a live/quote price. Prefer that over the older levels snapshot.
    if (callEl && bias && bias.price != null) return bias.price;
    if (levels && levels.mnq_price != null) return levels.mnq_price;
    if (bias && bias.price != null) return bias.price;
    return null;
  }

  function paintNews() {
    if (!newsEl) return;
    var info = T.redNewsCountdown(events, Date.now());
    newsEl.hidden = false;
    newsEl.className = "rednews " + info.tone;
    newsEl.textContent = info.text;
  }

  function paintNow() {
    var px = priceNow();
    var data = src();
    if (nowEl && data && px != null) {
      var line = T.doNowCallout(px, data);
      nowEl.hidden = false;
      nowEl.className = "donow " + line.call.toLowerCase() + (liveMeta && liveMeta.stale ? " stale" : "");
      var warn = "";
      if (liveMeta && liveMeta.stale) {
        warn = '<span class="w">' + (liveMeta.statusText || "STALE PRICE · this call uses an old MNQ print.") + "</span>";
      } else if (liveMeta && liveMeta.statusText) {
        warn = '<span class="s">' + liveMeta.statusText + "</span>";
      }
      nowEl.innerHTML = '<span class="k">WHAT TO DO NOW</span><span class="t">' + line.text + "</span>" + warn;
    }
    if (callEl && data && px != null && (livePrice != null || (window.MNQ_LIVE && window.MNQ_LIVE.price != null) || bias)) {
      var call = T.dailyBiasCall(px, data);
      var stall = "";
      if (call.call === "BULLISH" && call.stall != null) {
        stall = '<div class="s">Upside stall: ' + (call.stallName || "Call Wall") + " " + T.fmtPx(call.stall) + "</div>";
      } else if (call.call === "BEARISH" && call.stall != null) {
        stall = '<div class="s">Downside stall: ' + (call.stallName || "Put Wall") + " " + T.fmtPx(call.stall) + "</div>";
      }
      callEl.hidden = false;
      callEl.className = "biascall " + call.call.toLowerCase();
      callEl.innerHTML =
        '<div class="k">TODAY\'S CALL</div><div class="v">' +
        call.call +
        '</div><div class="t">' +
        call.reason +
        "</div>" +
        stall;
    }
  }

  function paint() {
    paintNews();
    paintNow();
  }

  window.addEventListener("mnq-live", function (e) {
    if (e && e.detail && e.detail.price != null) livePrice = e.detail.price;
    if (e && e.detail) liveMeta = e.detail;
    if (e && e.detail && e.detail.levels) levels = e.detail.levels;
    paintNow();
  });

  fetch("data/calendar.json?t=" + Date.now())
    .then(function (r) { return r.json(); })
    .then(function (d) { events = (d && d.events) || []; paintNews(); })
    .catch(function () {
      if (newsEl) {
        newsEl.hidden = false;
        newsEl.className = "rednews calm";
        newsEl.textContent = "No red news in the next 24h";
      }
    });

  fetch("data/levels.json?t=" + Date.now())
    .then(function (r) { return r.json(); })
    .then(function (d) { levels = d; paintNow(); })
    .catch(function () {});

  if (callEl) {
    fetch("data/bias.json?t=" + Date.now())
      .then(function (r) { return r.json(); })
      .then(function (d) { bias = d; paintNow(); })
      .catch(function () {});
  }

  paint();
  setInterval(paintNews, 1000);
  setInterval(function () {
    fetch("data/calendar.json?t=" + Date.now())
      .then(function (r) { return r.json(); })
      .then(function (d) { events = (d && d.events) || []; paintNews(); })
      .catch(function () {});
  }, 300000);
})();
