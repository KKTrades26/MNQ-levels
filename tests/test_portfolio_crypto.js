const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { webcrypto } = require("crypto");

const ctx = {
  console,
  crypto: webcrypto,
  TextEncoder,
  TextDecoder,
  Buffer,
  btoa: (s) => Buffer.from(s, "binary").toString("base64"),
  atob: (s) => Buffer.from(s, "base64").toString("binary"),
};
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "docs", "portfolio-crypto.js"), "utf8"), ctx);
const C = ctx.MNQPortfolioCrypto;

assert.strictEqual(C.usernameError("ab"), "Username is too short. Use 3 to 20 characters.");
assert.strictEqual(C.usernameError("a".repeat(21)), "Username is too long. Use 3 to 20 characters.");
assert.strictEqual(C.usernameError("bad-name"), "Username can only use letters, numbers, and underscore.");
assert.strictEqual(C.usernameError("bad name"), "Username can only use letters, numbers, and underscore.");
assert.strictEqual(C.usernameError("Keyaan_1"), "");
assert.strictEqual(C.normalizeUsername(" Keyaan_1 "), "keyaan_1");

assert.strictEqual(C.passcodeError("short"), "Passcode is too short. Use 12 to 128 characters. A short sentence is best.");
assert.strictEqual(C.passcodeError("x".repeat(129)), "Passcode is too long. Use 12 to 128 characters.");
assert.strictEqual(C.passcodeError("twelve chars!"), "");
assert.strictEqual(C.confirmError("same passcode!", "other passcode"), "The two passcodes do not match.");
assert.strictEqual(C.loginInputError("deskuser", "correct horse battery", "nope nope nope", true), "The two passcodes do not match.");
assert.strictEqual(C.loginInputError("deskuser", "correct horse battery", "correct horse battery", true), "");

(async () => {
  await assert.rejects(() => C.deriveFromLogin("ab", "twelve chars!"), /too short/);
  await assert.rejects(() => C.deriveFromLogin("a".repeat(21), "twelve chars!"), /too long/);
  await assert.rejects(() => C.deriveFromLogin("bad-name", "twelve chars!"), /letters, numbers, and underscore/);
  await assert.rejects(() => C.deriveFromLogin("goodname", "short"), /too short/);
  await assert.rejects(() => C.deriveFromLogin("goodname", "x".repeat(129)), /too long/);

  const a = await C.deriveFromLogin("DeskUser", "correct horse battery");
  const b = await C.deriveFromLogin("deskuser", "correct horse battery");
  const other = await C.deriveFromLogin("deskuser", "correct horse batteru");
  assert.strictEqual(a.username, "deskuser");
  assert.strictEqual(a.writeToken, b.writeToken);
  assert.notStrictEqual(a.writeToken, other.writeToken);

  const payload = { holdings: [{ ticker: "AAPL", shares: 2, buyPrice: 10 }], currency: "USD" };
  const pack = await C.encryptJson(a.aesKey, payload);
  assert.ok(pack.ciphertext && pack.iv);
  assert.ok(!JSON.stringify(pack).includes("AAPL"));
  const round = await C.decryptJson(b.aesKey, pack);
  assert.strictEqual(JSON.stringify(round), JSON.stringify(payload));
  await assert.rejects(() => C.decryptJson(other.aesKey, pack));

  const src = fs.readFileSync(path.join(__dirname, "..", "docs", "portfolio-crypto.js"), "utf8");
  assert.ok(src.includes("mnq-portfolio-enc-v1|"));
  assert.ok(!src.includes("localStorage"));

  console.log("portfolio crypto tests passed");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
