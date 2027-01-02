import assert from "assert";
import fs from "fs";
import { handleRequest } from "../worker/portfolio-sync.js";

const workerSrc = fs.readFileSync(new URL("../worker/portfolio-sync.js", import.meta.url), "utf8");
assert.ok(workerSrc.includes("function hashesEqual"), "write hash compare must be constant time");
assert.ok(workerSrc.includes("hashesEqual(hash, rec.writeHash)"), "login/save must use the constant-time compare");
assert.ok(!/hash !== rec\.writeHash/.test(workerSrc), "do not compare write hashes with !=");

function memoryKv() {
  const m = new Map();
  return {
    async get(k) { return m.has(k) ? m.get(k) : null; },
    async put(k, v) { m.set(k, String(v)); },
    _m: m,
  };
}

function req(path, body, ip = "1.1.1.1") {
  return new Request("https://sync.example" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "CF-Connecting-IP": ip, Origin: "http://localhost:8000" },
    body: JSON.stringify(body),
  });
}

async function read(res) {
  return { status: res.status, body: await res.json() };
}

const env = { PORTFOLIO: memoryKv() };
const token = "a".repeat(64);
const other = "b".repeat(64);

let out = await read(await handleRequest(req("/create", {
  username: "ab",
  writeToken: token,
  ciphertext: "c",
  iv: "i",
}), env));
assert.strictEqual(out.status, 400);
assert.strictEqual(out.body.error, "Username is too short. Use 3 to 20 characters.");

out = await read(await handleRequest(req("/create", {
  username: "a".repeat(21),
  writeToken: token,
  ciphertext: "c",
  iv: "i",
}), env));
assert.strictEqual(out.status, 400);
assert.strictEqual(out.body.error, "Username is too long. Use 3 to 20 characters.");

out = await read(await handleRequest(req("/create", {
  username: "bad-name",
  writeToken: token,
  ciphertext: "c",
  iv: "i",
}), env));
assert.strictEqual(out.status, 400);
assert.strictEqual(out.body.error, "Username can only use letters, numbers, and underscore.");

out = await read(await handleRequest(req("/create", {
  username: "DeskUser",
  writeToken: token,
  ciphertext: "cipher-one",
  iv: "iv-one",
}), env));
assert.strictEqual(out.status, 200);
assert.strictEqual(out.body.version, 1);
assert.ok(await env.PORTFOLIO.get("user:deskuser"));
assert.strictEqual(await env.PORTFOLIO.get("user:DeskUser"), null);

out = await read(await handleRequest(req("/create", {
  username: "deskuser",
  writeToken: other,
  ciphertext: "cipher-two",
  iv: "iv-two",
}), env));
assert.strictEqual(out.status, 409);
assert.strictEqual(out.body.error, "That username is taken");

out = await read(await handleRequest(req("/login", { username: "deskuser", writeToken: other }), env));
assert.strictEqual(out.status, 401);
assert.ok(/wrong/i.test(out.body.error));

out = await read(await handleRequest(req("/login", { username: "deskuser", writeToken: token }), env));
assert.strictEqual(out.status, 200);
assert.strictEqual(out.body.ciphertext, "cipher-one");
assert.strictEqual(out.body.version, 1);
assert.ok(!JSON.stringify(out.body).includes(token));

out = await read(await handleRequest(req("/save", {
  username: "deskuser",
  writeToken: token,
  ciphertext: "cipher-new",
  iv: "iv-new",
  expectedVersion: 0,
}), env));
assert.strictEqual(out.status, 409);

out = await read(await handleRequest(req("/save", {
  username: "deskuser",
  writeToken: token,
  ciphertext: "cipher-new",
  iv: "iv-new",
  expectedVersion: 1,
}), env));
assert.strictEqual(out.status, 200);
assert.strictEqual(out.body.version, 2);

const stored = JSON.parse(await env.PORTFOLIO.get("user:deskuser"));
assert.ok(stored.writeHash);
assert.notStrictEqual(stored.writeHash, token);
assert.strictEqual(stored.ciphertext, "cipher-new");
assert.ok(!JSON.stringify(stored).includes("AAPL"));
assert.ok(!JSON.stringify(stored).includes(token));

const limited = { PORTFOLIO: memoryKv() };
for (let i = 0; i < 8; i++) {
  out = await read(await handleRequest(req("/login", { username: "nobody", writeToken: token }, "9.9.9.9"), limited));
  assert.strictEqual(out.status, 401);
}
out = await read(await handleRequest(req("/login", { username: "nobody", writeToken: token }, "9.9.9.9"), limited));
assert.strictEqual(out.status, 429);

const creates = { PORTFOLIO: memoryKv() };
for (let i = 0; i < 5; i++) {
  out = await read(await handleRequest(req("/create", {
    username: "user" + i + "xx",
    writeToken: token,
    ciphertext: "c",
    iv: "i",
  }, "8.8.8.8"), creates));
  assert.strictEqual(out.status, 200, "create " + i);
}
out = await read(await handleRequest(req("/create", {
  username: "userzz",
  writeToken: token,
  ciphertext: "c",
  iv: "i",
}, "8.8.8.8"), creates));
assert.strictEqual(out.status, 429);

const health = await handleRequest(new Request("https://sync.example/health"), env);
assert.strictEqual(health.status, 200);

console.log("portfolio sync tests passed");
