// Free Cloudflare Worker cron: if news is stale, trigger GitHub's Update live workflow.
// Needs secret GITHUB_TOKEN (Actions: write). No paid services.
const LIVE_JSON = "https://kktrades26.github.io/MNQ-levels/data/live.json";
const REPO = "KKTrades26/MNQ-levels";
const WORKFLOW = "live.yml";
const STALE_MIN = 8;

function parseEt(stamp) {
  const m = String(stamp || "").match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
  if (!m) return null;
  let utc = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], 0);
  for (let i = 0; i < 4; i++) {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(utc));
    const got = {};
    for (const p of parts) got[p.type] = p.value;
    const asUtc = Date.UTC(+got.year, +got.month - 1, +got.day, +got.hour, +got.minute, 0);
    const want = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], 0);
    const diff = want - asUtc;
    if (!diff) break;
    utc += diff;
  }
  return utc;
}

async function liveAgeMin() {
  const r = await fetch(LIVE_JSON + "?t=" + Date.now(), { headers: { "Cache-Control": "no-cache" } });
  if (!r.ok) throw new Error("live.json HTTP " + r.status);
  const j = await r.json();
  const ts = parseEt(j.updated_et);
  if (ts == null) throw new Error("live.json missing updated_et");
  return { ageMin: (Date.now() - ts) / 60000, updated_et: j.updated_et };
}

async function dispatchLive(env) {
  const token = env.GITHUB_TOKEN;
  if (!token) throw new Error("GITHUB_TOKEN secret is not set");
  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: "Bearer " + token,
      Accept: "application/vnd.github+json",
      "User-Agent": "mnq-live-cron",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({ ref: "main" }),
  });
  if (r.status !== 204) {
    const text = await r.text();
    throw new Error("workflow_dispatch HTTP " + r.status + " " + text.slice(0, 180));
  }
}

async function maybeDispatch(env) {
  const info = await liveAgeMin();
  if (info.ageMin <= STALE_MIN) {
    return { dispatched: false, reason: "fresh", ...info };
  }
  await dispatchLive(env);
  return { dispatched: true, reason: "stale", ...info };
}

export default {
  async scheduled(_controller, env, ctx) {
    ctx.waitUntil(
      maybeDispatch(env).then(
        (r) => console.log(JSON.stringify(r)),
        (e) => console.log(JSON.stringify({ error: String(e) })),
      ),
    );
  },
  async fetch(req, env) {
    const url = new URL(req.url);
    try {
      if (url.pathname === "/run") {
        const result = await maybeDispatch(env);
        return Response.json(result);
      }
      const info = await liveAgeMin();
      return Response.json({ ok: true, staleMin: STALE_MIN, ...info });
    } catch (e) {
      return Response.json({ ok: false, error: String(e).slice(0, 200) }, { status: 502 });
    }
  },
};
