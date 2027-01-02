// Optional portfolio sync. Stores only username, hashed write token, and AES-GCM ciphertext.
// The passcode never arrives here. No tokens or secrets belong in this file.
const ALLOW = ["https://kktrades26.github.io", "http://localhost:8000", "http://127.0.0.1:8000"];
const USER_RE = /^[a-z0-9_]{3,20}$/;
const MAX_CIPHER = 120000;
const LOGIN_WINDOW_MS = 15 * 60 * 1000;
const LOGIN_MAX_FAIL = 8;
const CREATE_WINDOW_MS = 15 * 60 * 1000;
const CREATE_MAX = 5;

function cors(req, extra = {}) {
  const o = req.headers.get("Origin") || "";
  return {
    "Access-Control-Allow-Origin": ALLOW.includes(o) ? o : ALLOW[0],
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Vary": "Origin",
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    ...extra,
  };
}

function json(req, body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: cors(req) });
}

function clientIp(req) {
  return req.headers.get("CF-Connecting-IP") || req.headers.get("X-Forwarded-For") || "local";
}

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(text)));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function hashesEqual(a, b) {
  const left = String(a || "");
  const right = String(b || "");
  const len = Math.max(left.length, right.length);
  let diff = left.length === right.length ? 0 : 1;
  for (let i = 0; i < len; i++) {
    diff |= (left.charCodeAt(i) || 0) ^ (right.charCodeAt(i) || 0);
  }
  return diff === 0;
}

async function readJson(req) {
  try {
    return await req.json();
  } catch (e) {
    return null;
  }
}

async function bumpLimit(kv, key, windowMs, max, now) {
  let rec = null;
  try {
    rec = JSON.parse((await kv.get(key)) || "null");
  } catch (e) {
    rec = null;
  }
  if (!rec || now - rec.t > windowMs) rec = { t: now, n: 0 };
  rec.n += 1;
  await kv.put(key, JSON.stringify(rec), { expirationTtl: Math.ceil(windowMs / 1000) + 60 });
  return rec.n > max;
}

async function peekLimit(kv, key, windowMs, max, now) {
  let rec = null;
  try {
    rec = JSON.parse((await kv.get(key)) || "null");
  } catch (e) {
    rec = null;
  }
  if (!rec || now - rec.t > windowMs) return false;
  return rec.n >= max;
}

function cleanUser(username) {
  return String(username || "").trim().toLowerCase();
}

function usernameError(username) {
  const user = cleanUser(username);
  if (!user) return "Please type a username.";
  if (user.length < 3) return "Username is too short. Use 3 to 20 characters.";
  if (user.length > 20) return "Username is too long. Use 3 to 20 characters.";
  if (!USER_RE.test(user)) return "Username can only use letters, numbers, and underscore.";
  return "";
}

export async function handleRequest(req, env, now = Date.now()) {
  if (req.method === "OPTIONS") return new Response(null, { headers: cors(req) });
  const kv = env && env.PORTFOLIO;
  if (!kv) return json(req, { error: "Sync storage is not bound." }, 500);
  const u = new URL(req.url);
  const ip = clientIp(req);

  if (req.method === "GET" && (u.pathname === "/" || u.pathname === "/health")) {
    return json(req, { ok: true, service: "mnq-portfolio-sync" });
  }

  if (req.method !== "POST") return json(req, { error: "Use POST." }, 405);
  const body = await readJson(req);
  if (!body || typeof body !== "object") return json(req, { error: "Send JSON." }, 400);

  const username = cleanUser(body.username);
  const badUser = usernameError(username);
  if (badUser) return json(req, { error: badUser }, 400);
  // Passcode never arrives here. Length is checked in the browser before a write token is made.

  if (u.pathname === "/create") {
    if (await peekLimit(kv, "rl:create:" + ip, CREATE_WINDOW_MS, CREATE_MAX, now)) {
      return json(req, { error: "Too many new logins from this network. Wait 15 minutes." }, 429);
    }
    await bumpLimit(kv, "rl:create:" + ip, CREATE_WINDOW_MS, CREATE_MAX + 20, now);
    const writeToken = String(body.writeToken || "");
    const ciphertext = String(body.ciphertext || "");
    const iv = String(body.iv || "");
    if (writeToken.length < 32 || !ciphertext || !iv) return json(req, { error: "Missing login data." }, 400);
    if (ciphertext.length > MAX_CIPHER) return json(req, { error: "Portfolio is too large to sync." }, 413);
    const existing = await kv.get("user:" + username);
    if (existing) return json(req, { error: "That username is taken" }, 409);
    const rec = {
      writeHash: await sha256Hex(writeToken),
      ciphertext,
      iv,
      version: 1,
      updatedAt: now,
    };
    await kv.put("user:" + username, JSON.stringify(rec));
    return json(req, { ok: true, version: 1 });
  }

  if (u.pathname === "/login" || u.pathname === "/save") {
    const failKey = "rl:login:" + ip + ":" + username;
    if (await peekLimit(kv, failKey, LOGIN_WINDOW_MS, LOGIN_MAX_FAIL, now)) {
      return json(req, { error: "Too many tries. Wait 15 minutes." }, 429);
    }
    const writeToken = String(body.writeToken || "");
    const raw = await kv.get("user:" + username);
    if (!raw || writeToken.length < 32) {
      await bumpLimit(kv, failKey, LOGIN_WINDOW_MS, LOGIN_MAX_FAIL, now);
      return json(req, { error: "Username or passcode is wrong." }, 401);
    }
    let rec;
    try {
      rec = JSON.parse(raw);
    } catch (e) {
      return json(req, { error: "Saved sync data is unreadable." }, 500);
    }
    const hash = await sha256Hex(writeToken);
    if (!hashesEqual(hash, rec.writeHash)) {
      await bumpLimit(kv, failKey, LOGIN_WINDOW_MS, LOGIN_MAX_FAIL, now);
      return json(req, { error: "Username or passcode is wrong." }, 401);
    }

    if (u.pathname === "/login") {
      return json(req, {
        ok: true,
        ciphertext: rec.ciphertext,
        iv: rec.iv,
        version: rec.version || 1,
      });
    }

    const expected = Number(body.expectedVersion);
    const current = Number(rec.version || 1);
    if (!Number.isFinite(expected) || expected !== current) {
      return json(req, { error: "A newer copy is already saved. Load it first so this device does not overwrite it.", version: current, conflict: true }, 409);
    }
    const ciphertext = String(body.ciphertext || "");
    const iv = String(body.iv || "");
    if (!ciphertext || !iv) return json(req, { error: "Missing encrypted portfolio." }, 400);
    if (ciphertext.length > MAX_CIPHER) return json(req, { error: "Portfolio is too large to sync." }, 413);
    rec.ciphertext = ciphertext;
    rec.iv = iv;
    rec.version = current + 1;
    rec.updatedAt = now;
    await kv.put("user:" + username, JSON.stringify(rec));
    return json(req, { ok: true, version: rec.version });
  }

  return json(req, { error: "Unknown path." }, 404);
}

export default {
  fetch(req, env) {
    return handleRequest(req, env);
  },
};
