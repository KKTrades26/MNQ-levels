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

  root.MNQResearch = {
    todayChange: todayChange,
    dividendYieldPct: dividendYieldPct,
    summaryUnavailable: summaryUnavailable,
    summaryErrorText: summaryErrorText,
  };
})(typeof window !== "undefined" ? window : global);
