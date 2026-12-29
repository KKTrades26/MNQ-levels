const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "docs", "livebar.js"), "utf8");
const ctx = { console, Intl, Date };
ctx.global = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const P = ctx.MNQLivePrice;

assert.ok(P && typeof P.newsStatus === "function", "livebar exports newsStatus");

const stamp = "2026-12-28 19:36";
const ts = P.parseUpdatedEt(stamp);
assert.ok(ts, "parses ET updated_et");
const fresh = P.newsStatus(stamp, ts + 5 * 60000, 15);
assert.strictEqual(fresh.stale, false);
assert.ok(fresh.text.includes("News last updated"));

const stale = P.newsStatus(stamp, ts + 96 * 60000, 15);
assert.strictEqual(stale.stale, true);
assert.ok(stale.text.includes("News is stale"));
assert.ok(stale.text.includes("Last updated"));

const bias = fs.readFileSync(path.join(__dirname, "..", "docs", "bias.html"), "utf8");
assert.ok(bias.includes("No market-moving Trump posts right now."));
assert.ok(bias.includes("Important"));
assert.ok(bias.includes("Truth Social"));
assert.ok(!bias.includes("unofficial copy"));
assert.ok(!bias.includes("<h2>Trump posts"));
const cron = fs.readFileSync(path.join(__dirname, "..", "worker", "live-cron.js"), "utf8");
assert.ok(!cron.includes('pathname === "/run"'), "public /run dispatch route must stay removed");
assert.ok(cron.includes("scheduled"), "cron trigger still dispatches Update live");

console.log("news status tests passed");
