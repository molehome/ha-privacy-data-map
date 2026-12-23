// Sharing from Home Assistant, against a real SQLite database with the real schema.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import worker, { LEADS_TOKEN } from "../worker/index.js";
import { HEALTH, leads, pairHash, summary, weekOf } from "../worker/share.js";

const SITE = "https://privacydatamap.org";
const SCHEMA = readFileSync(new URL("../schema.sql", import.meta.url), "utf8");
const REPORT = { v: 1, pdm: "0.2.0b9", ha: "2026.12", install: "os", dns: "adguard", reading: "ok", learning: "running",
  matched: "21-50", likely: "6-20", unidentified: "1-5", reload_right: "1-5", reload_wrong: "0" };
let db, env, sent;
const tick = () => new Promise((r) => setTimeout(r, 1));
function d1() {
  const bound = (sql, args) => {
    const go = (how) => { assert.ok(!args.includes(undefined)); return db.prepare(sql)[how](...args); };
    return { bind: (...a) => bound(sql, a), sync: () => go("run"),
      first: async () => { await tick(); return go("get") ?? null; },
      all: async () => { await tick(); return { results: go("all") }; },
      run: async () => { await tick(); return { meta: { changes: Number(go("run").changes) } }; } };
  };
  return { prepare: (sql) => bound(sql, []), batch: async (list) => { await tick(); db.exec("BEGIN"); list.forEach((s) => s.sync()); db.exec("COMMIT"); } };
}
beforeEach(() => {
  db = new DatabaseSync(":memory:");
  db.exec(SCHEMA);
  sent = [];
  env = { DB: d1(), SITE_ORIGIN: SITE, PEPPER: "p", FROM_ADDRESS: "r@x", SUMMARY_ADDRESS: "m@x", EMAIL: { send: async (m) => { sent.push(m); } },
    ASSETS: { fetch: async () => new Response(JSON.stringify({ hue: ["Hue", 1, "core"], tibber: ["Tibber", 1, "core"] })) } };
});
async function post(kind, body, ip = "198.51.100.1", headers = {}) {
  const res = await worker.fetch(new Request(`${SITE}/api/share/${kind}`, { method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": ip, ...headers }, body: typeof body === "string" ? body : JSON.stringify(body) }), env, { waitUntil() {} });
  return { status: res.status, body: await res.json() };
}
const net = (i) => `10.${Math.floor(i / 250)}.${i % 250}.7`;
const total = (field, value) => db.prepare("SELECT n FROM share_totals WHERE field = ? AND value = ?").get(field, value)?.n ?? 0;
const all = (table) => db.prepare(`SELECT * FROM ${table}`).all();

test("a health report becomes totals, once a week per home, and no address is stored", async () => {
  for (const ip of ["198.51.100.1", "198.51.100.1", "203.0.113.5"]) assert.equal((await post("health", REPORT, ip)).body.ok, true);
  assert.equal(total("homes", "all"), 2);
  assert.equal(total("dns_reading", "adguard: ok"), 2);
  const everything = JSON.stringify(["share_totals", "share_seen", "share_rate"].map(all));
  assert.ok(!/198\.51|203\.0/.test(everything));
  assert.deepEqual(Object.keys(all("share_seen")[0]).sort(), ["day", "home_hash"]);
});

test("the sender is told exactly what was kept", async () => {
  const first = (await post("health", REPORT)).body.kept;
  const rows = all("share_totals").map((r) => `Added 1 to this week's total for ${r.field} = ${r.value}`);
  assert.deepEqual(first.filter((k) => k.startsWith("Added")).sort(), rows.sort());
  assert.match((await post("health", REPORT)).body.kept[0], /^Nothing/);
  const answer = (await post("answer", { v: 1, hash: "a".repeat(64), how: "reload" })).body.kept;
  assert.equal(answer.length, 3);
  assert.ok([...first, ...answer].every((k) => k.length <= 200) && JSON.stringify(first).length < 3500, "fits what the integration reads");
});

test("the same home reporting at the same moment counts once", async () => {
  await Promise.all(Array.from({ length: 8 }, () => post("health", REPORT)));
  assert.equal(total("homes", "all"), 1);
});

test("a health report holds exactly the agreed fields and values", async () => {
  const bad = [{ ...REPORT, country: "GB" }, { ...REPORT, matched: "33" }, { ...REPORT, ha: "2026.13" }, { ...REPORT, dns: "nas" }, { ...REPORT, v: 2 },
    { ...REPORT, pdm: "my-house" }, { ...REPORT, install: ["os"] }, (({ dns, ...rest }) => rest)(REPORT), [], "nonsense", null];
  for (const body of bad) assert.equal((await post("health", body)).status, 400, JSON.stringify(body));
  assert.equal((await post("health", "x".repeat(5000))).status, 413);
  assert.equal((await post("health", REPORT, "198.51.100.1", { "content-type": "text/plain" })).status, 415);
  assert.equal(all("share_totals").length, 0);
  assert.deepEqual(Object.keys(HEALTH), Object.keys(REPORT).filter((k) => k !== "v"));
});

test("the hash matches the integration's (tests/test_sharing.py has the same value)", async () => {
  assert.equal(await pairHash("example.com", "hue"), "d90682c35384f06c1cd242988540c5787992f12c6b47cd0c2271e11899d5daff");
});

test("names are asked for, and accepted, only once ten networks agree", async () => {
  const hash = await pairHash("example.com", "hue");
  const name = { v: 1, domain: "example.com", integration: "hue" };
  for (let i = 0; i < 9; i += 1) assert.equal((await post("answer", { v: 1, hash, how: "reload" }, net(i))).body.ask, false);
  // The same block again, and a neighbour in it, don't add up to ten.
  assert.equal((await post("answer", { v: 1, hash, how: "reload" }, net(3).replace(/7$/, "99"))).body.ask, false);
  assert.equal((await post("name", name)).status, 409);
  assert.equal(all("share_names").length, 0);
  assert.equal((await post("answer", { v: 1, hash, how: "off" }, net(9))).body.ask, true);
  assert.equal((await post("name", name)).status, 200);
  assert.equal((await post("answer", { v: 1, hash, how: "off" }, net(10))).body.ask, false, "one home is enough");
  assert.equal((await leads(env))[0].status, "lead");
  assert.equal((await post("name", { ...name, integration: "constructor" })).status, 400);
  assert.equal((await post("name", { ...name, domain: "exa mple.com" })).status, 400);
});

test("fifty confirm, and homes that disagree make it disputed", async () => {
  const add = async (domain, integration, from, n) => {
    const hash = await pairHash(domain, integration);
    for (let i = from; i < from + n; i += 1) await post("answer", { v: 1, hash, how: "reload" }, net(i));
    await post("name", { v: 1, domain, integration }, net(from));
  };
  await add("example.com", "hue", 0, 50);
  assert.equal((await leads(env))[0].status, "confirmed");
  await add("example.com", "tibber", 100, 10);
  assert.deepEqual((await leads(env)).map((l) => l.status), ["disputed", "disputed"]);
});

test("two answers from one home can't be linked by what is stored", async () => {
  await post("answer", { v: 1, hash: "a".repeat(64), how: "reload" });
  await post("answer", { v: 1, hash: "b".repeat(64), how: "reload" });
  const rows = all("share_answers");
  assert.equal(rows.length, 2);
  assert.notEqual(rows[0].home_hash, rows[1].home_hash);
  assert.ok(rows.every((r) => /^\d{4}-\d\d-\d\d$/.test(r.day)), "days, not times");
});

test("one network can't flood it", async () => {
  const got = [];
  for (let i = 0; i < 45; i += 1) got.push((await post("answer", { v: 1, hash: i.toString(16).padStart(64, "0"), how: "reload" })).status);
  assert.equal(got.filter((s) => s === 200).length, 40);
  assert.equal(got.at(-1), 429);
});

test("the summary goes out on Mondays, only when somebody reported", async () => {
  const run = async (iso) => { const jobs = []; await worker.scheduled({ scheduledTime: Date.parse(iso) }, env, { waitUntil: (p) => jobs.push(p) }); await Promise.all(jobs); };
  const monday = new Date(Date.parse(weekOf(Date.now())) + 7 * 86400000 + 3 * 3600000).toISOString();
  await run(monday);
  assert.equal(sent.length, 0);
  await post("health", REPORT);
  await run(new Date(Date.parse(monday) + 86400000).toISOString());
  assert.equal(sent.length, 0, "not on a Tuesday");
  await run(monday);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].to, "m@x");
  assert.match(sent[0].text, /1 home reported/);
  assert.match(sent[0].text, /adguard: ok: 1/);
  assert.match(sent[0].text, /Don't publish them/);
});

test("old data is deleted", async () => {
  await post("health", REPORT);
  await post("answer", { v: 1, hash: "a".repeat(64), how: "reload" });
  db.exec("UPDATE share_seen SET day='2020-01-01'; UPDATE share_answers SET day='2020-01-01'; UPDATE share_rate SET day='2020-01-01'; UPDATE share_totals SET week='2020-01-01'");
  const jobs = [];
  await worker.scheduled({ scheduledTime: Date.parse("2026-12-23") }, env, { waitUntil: (p) => jobs.push(p) });
  await Promise.all(jobs);
  for (const t of ["share_seen", "share_answers", "share_rate", "share_totals"]) assert.equal(all(t).length, 0, t);
});

test("leads need the workflow's own token; other methods are refused", async () => {
  assert.equal((await post("leads", {})).status, 401);
  assert.match(LEADS_TOKEN.workflow, /share-leads\.yml@refs\/heads\/main$/);
  const res = await worker.fetch(new Request(`${SITE}/api/share/health`), env, { waitUntil() {} });
  assert.equal(res.status, 405);
  assert.equal(await summary(env), null);
});
