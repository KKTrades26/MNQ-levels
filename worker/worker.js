// MNQ helper: a tiny free Cloudflare Worker that fetches Yahoo data for the website.
// No keys or passwords inside. It only reads public stock data.
const ALLOW = ["https://kktrades26.github.io", "http://localhost:8000", "http://127.0.0.1:8000"];
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36";
let crumbCache = null; // { crumb, cookie, t }

function cors(req, extra = {}) {
  const o = req.headers.get("Origin") || "";
  return {
    "Access-Control-Allow-Origin": ALLOW.includes(o) ? o : ALLOW[0],
    "Vary": "Origin",
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "public, max-age=30",
    ...extra,
  };
}

function isCrumbError(status, text) {
  if (status === 401 || status === 403) return true;
  return /invalid crumb/i.test(text || "");
}

async function getCrumb(force) {
  if (!force && crumbCache && Date.now() - crumbCache.t < 30 * 60 * 1000) return crumbCache;
  crumbCache = null;
  const r1 = await fetch("https://fc.yahoo.com/", { headers: { "User-Agent": UA }, redirect: "manual" });
  const raw = r1.headers.get("set-cookie") || "";
  const cookie = raw.split(",").map((s) => s.split(";")[0].trim()).filter((s) => s.includes("=")).join("; ");
  const r2 = await fetch("https://query1.finance.yahoo.com/v1/test/getcrumb", { headers: { "User-Agent": UA, Cookie: cookie } });
  const crumb = (await r2.text()).trim();
  if (!crumb || crumb.length > 80 || /too many|invalid/i.test(crumb)) {
    throw new Error("Yahoo crumb unavailable");
  }
  crumbCache = { crumb, cookie, t: Date.now() };
  return crumbCache;
}

async function yf(url, needCrumb, retried = false) {
  let h = { "User-Agent": UA, Accept: "application/json" };
  let full = url;
  if (needCrumb) {
    const c = await getCrumb(retried);
    h.Cookie = c.cookie;
    full += (full.includes("?") ? "&" : "?") + "crumb=" + encodeURIComponent(c.crumb);
  }
  const r = await fetch(full, { headers: h });
  const text = await r.text();
  if (needCrumb && !retried && (isCrumbError(r.status, text) || r.status === 429)) {
    crumbCache = null;
    return yf(url, true, true);
  }
  if (r.status === 401 || r.status === 429) crumbCache = null;
  return new Response(text, { status: r.status, headers: r.headers });
}

function quoteFromChart(meta) {
  if (!meta) return null;
  const price = meta.regularMarketPrice;
  const prev = meta.previousClose || meta.chartPreviousClose;
  const change = price != null && prev != null ? price - prev : null;
  const changePct = change != null && prev ? (change / prev) * 100 : null;
  return {
    price,
    prev,
    change,
    changePct,
    time: meta.regularMarketTime,
    delayed: true,
  };
}

export default {
  async fetch(req) {
    if (req.method === "OPTIONS") return new Response(null, { headers: cors(req) });
    const u = new URL(req.url);
    const sym = (u.searchParams.get("s") || "").toUpperCase().replace(/[^A-Z0-9.\-^=]/g, "").slice(0, 15);
    try {
      if (u.pathname === "/search") {
        const q = (u.searchParams.get("q") || "").slice(0, 40);
        const r = await yf("https://query2.finance.yahoo.com/v1/finance/search?newsCount=0&quotesCount=8&q=" + encodeURIComponent(q));
        return new Response(await r.text(), { headers: cors(req) });
      }
      if (u.pathname === "/chart" && sym) {
        const range = u.searchParams.get("range") || "6mo";
        const interval = u.searchParams.get("interval") || "1d";
        const r = await yf(`https://query1.finance.yahoo.com/v8/finance/chart/${sym}?range=${range}&interval=${interval}&includePrePost=false`);
        return new Response(await r.text(), { headers: cors(req) });
      }
      if (u.pathname === "/summary" && sym) {
        const mods = "price,summaryDetail,financialData,recommendationTrend,earningsHistory,earningsTrend,calendarEvents,defaultKeyStatistics,assetProfile";
        const r = await yf(`https://query2.finance.yahoo.com/v10/finance/quoteSummary/${sym}?modules=${mods}`, true);
        const text = await r.text();
        if (isCrumbError(r.status, text)) {
          return new Response(JSON.stringify({
            error: "Yahoo summary is temporarily unavailable (Invalid Crumb). Retry in a moment.",
            retry: true,
          }), { status: 503, headers: cors(req) });
        }
        return new Response(text, { status: r.status, headers: cors(req) });
      }
      if (u.pathname === "/news" && sym) {
        const r = await yf(`https://query2.finance.yahoo.com/v1/finance/search?quotesCount=0&newsCount=10&q=${sym}`);
        return new Response(await r.text(), { headers: cors(req) });
      }
      if (u.pathname === "/quote") {
        const syms = (u.searchParams.get("s") || "").split(",").map((x) => x.replace(/[^A-Za-z0-9.\-^=]/g, "").toUpperCase()).filter(Boolean).slice(0, 20);
        const out = {};
        await Promise.all(syms.map(async (s) => {
          try {
            const qr = await yf(`https://query1.finance.yahoo.com/v7/finance/quote?symbols=${encodeURIComponent(s)}`, true);
            const qj = await qr.json();
            const q = qj.quoteResponse && qj.quoteResponse.result && qj.quoteResponse.result[0];
            if (q && q.regularMarketPrice != null) {
              out[s] = {
                price: q.regularMarketPrice,
                prev: q.regularMarketPreviousClose || q.previousClose,
                change: q.regularMarketChange,
                changePct: q.regularMarketChangePercent,
                time: q.regularMarketTime,
                delayed: true,
              };
              return;
            }
          } catch (e) {}
          const r = await yf(`https://query1.finance.yahoo.com/v8/finance/chart/${s}?range=1d&interval=1m`);
          const j = await r.json();
          const m = j.chart && j.chart.result && j.chart.result[0] && j.chart.result[0].meta;
          const mapped = quoteFromChart(m);
          if (mapped) out[s] = mapped;
        }));
        return new Response(JSON.stringify(out), { headers: cors(req) });
      }
      return new Response(JSON.stringify({ ok: true, routes: ["/search?q=", "/chart?s=&range=&interval=", "/summary?s=", "/news?s=", "/quote?s=A,B"] }), { headers: cors(req) });
    } catch (e) {
      return new Response(JSON.stringify({ error: String(e).slice(0, 200), retry: true }), { status: 502, headers: cors(req) });
    }
  },
};
