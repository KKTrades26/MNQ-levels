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

async function getCrumb() {
  if (crumbCache && Date.now() - crumbCache.t < 30 * 60 * 1000) return crumbCache;
  const r1 = await fetch("https://fc.yahoo.com/", { headers: { "User-Agent": UA }, redirect: "manual" });
  const raw = r1.headers.get("set-cookie") || "";
  const cookie = raw.split(",").map((s) => s.split(";")[0].trim()).filter((s) => s.includes("=")).join("; ");
  const r2 = await fetch("https://query1.finance.yahoo.com/v1/test/getcrumb", { headers: { "User-Agent": UA, Cookie: cookie } });
  const crumb = (await r2.text()).trim();
  crumbCache = { crumb, cookie, t: Date.now() };
  return crumbCache;
}

async function yf(url, needCrumb) {
  let h = { "User-Agent": UA, Accept: "application/json" };
  if (needCrumb) {
    const c = await getCrumb();
    h.Cookie = c.cookie;
    url += (url.includes("?") ? "&" : "?") + "crumb=" + encodeURIComponent(c.crumb);
  }
  const r = await fetch(url, { headers: h });
  if (r.status === 401 || r.status === 429) crumbCache = null;
  return r;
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
        return new Response(await r.text(), { headers: cors(req) });
      }
      if (u.pathname === "/news" && sym) {
        const r = await yf(`https://query2.finance.yahoo.com/v1/finance/search?quotesCount=0&newsCount=10&q=${sym}`);
        return new Response(await r.text(), { headers: cors(req) });
      }
      if (u.pathname === "/quote") {
        const syms = (u.searchParams.get("s") || "").split(",").map((x) => x.replace(/[^A-Za-z0-9.\-^=]/g, "").toUpperCase()).filter(Boolean).slice(0, 20);
        const out = {};
        await Promise.all(syms.map(async (s) => {
          const r = await yf(`https://query1.finance.yahoo.com/v8/finance/chart/${s}?range=1d&interval=1m`);
          const j = await r.json();
          const m = j.chart && j.chart.result && j.chart.result[0] && j.chart.result[0].meta;
          if (m) out[s] = { price: m.regularMarketPrice, prev: m.chartPreviousClose, time: m.regularMarketTime };
        }));
        return new Response(JSON.stringify(out), { headers: cors(req) });
      }
      return new Response(JSON.stringify({ ok: true, routes: ["/search?q=", "/chart?s=&range=&interval=", "/summary?s=", "/news?s=", "/quote?s=A,B"] }), { headers: cors(req) });
    } catch (e) {
      return new Response(JSON.stringify({ error: String(e).slice(0, 200) }), { status: 502, headers: cors(req) });
    }
  },
};
