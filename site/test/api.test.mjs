// The whole review API against a real SQLite database with the real schema.
// Turnstile, email, DNS and GitHub's keys are stand-ins. node --test site/test
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import worker, { connectionKey } from "../worker/index.js";

const SITE = "https://privacydatamap.org";
const REPO = "molehome/ha-privacy-data-map";
const SCHEMA = readFileSync(new URL("../schema.sql", import.meta.url), "utf8");
const KB = Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`entry${i}`, { name: `Entry ${i}`, hash: `h${i}`, statements: ["stated_data", "regions"], author: "x" }]));
KB.privacy_data_map = { name: "Us", hash: "own", statements: ["stated_data", "regions"], author: "x" };
const FILES = { "/data/kb.json": JSON.stringify(KB), "/data/disposable-domains.txt": "mailinator.com\n",
  "/data/integrations.json": JSON.stringify({ tibber: ["Tibber", 1, "core"] }), "/data/no-policy.json": "[]" };

const tick = () => new Promise((r) => setTimeout(r, 2)); // D1 is a network call: let requests interleave
let db, sent, queries, env, cached, waiting;
let api = worker;
function d1() {
  const bound = (sql, args) => {
    const go = (how) => {
      assert.ok(!args.includes(undefined), "D1 refuses undefined");
      queries += 1;
      return db.prepare(sql)[how](...args);
    };
    return {
      bind: (...a) => bound(sql, a), sync: () => go("run"),
      first: async () => { await tick(); return go("get") ?? null; },
      all: async () => { await tick(); return { results: go("all") }; },
      run: async () => { await tick(); return { meta: { changes: Number(go("run").changes) } }; },
    };
  };
  return {
    prepare: (sql) => bound(sql, []),
    batch: async (list) => {
      await tick();
      db.exec("BEGIN");
      try { list.forEach((s) => s.sync()); db.exec("COMMIT"); } catch (err) { db.exec("ROLLBACK"); throw err; }
    },
  };
}

const keys = await crypto.subtle.generateKey(
  { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
const jwk = { ...(await crypto.subtle.exportKey("jwk", keys.publicKey)), kid: "k" };
const b64 = (x) => Buffer.from(x).toString("base64url");
const unsigned = `${b64(JSON.stringify({ alg: "RS256", kid: "k" }))}.${b64(JSON.stringify({
  iss: "https://token.actions.githubusercontent.com", aud: SITE, exp: Math.floor(Date.now() / 1000) + 600, repository: REPO,
  ref: "refs/heads/main", event_name: "issues", job_workflow_ref: `${REPO}/.github/workflows/kb-review.yml@refs/heads/main` }))}`;
const oidc = `${unsigned}.${b64(await crypto.subtle.sign("RSASSA-PKCS1-v1_5", keys.privateKey, new TextEncoder().encode(unsigned)))}`;

globalThis.fetch = async (url) => {
  const host = new URL(url).hostname;
  if (host === "challenges.cloudflare.com") return Response.json({ success: true, hostname: "privacydatamap.org" });
  if (host === "cloudflare-dns.com") return Response.json({ Answer: [{ type: 15, data: "10 mx.example." }] });
  if (host === "token.actions.githubusercontent.com") return Response.json({ keys: [jwk] });
  throw new Error(`unexpected request to ${host}`);
};
globalThis.caches = { default: {
  match: async (r) => cached.get(r.url)?.clone(),
  put: async (r, res) => { cached.set(r.url, res); },
} };

beforeEach(() => {
  db = new DatabaseSync(":memory:");
  db.exec(SCHEMA);
  [sent, queries, cached, waiting] = [[], 0, new Map(), []];
  env = { DB: d1(), SITE_ORIGIN: SITE, TURNSTILE_SECRET: "t", TURNSTILE_HOSTNAME: "privacydatamap.org", PEPPER: "p", FROM_ADDRESS: "r@x",
    EMAIL: { send: async (m) => { sent.push(m); } }, ASSETS: { fetch: async (r) => new Response(FILES[new URL(r.url).pathname]) } };
});

async function call(path, body, headers = {}) {
  const res = await api.fetch(new Request(SITE + path, {
    method: body === undefined ? "GET" : "POST", headers: { origin: SITE, "content-type": "application/json", ...headers },
    body: body === undefined || typeof body === "string" ? body : JSON.stringify(body),
  }), env, { waitUntil: (p) => waiting.push(p) });
  await Promise.all(waiting);
  return { status: res.status, body: await res.json().catch(() => null) };
}
const review = (email, ip, domain = "entry0", answer = "yes") => call("/api/reviews", {
  domain, hash: KB[domain].hash, answers: { stated_data: "yes", regions: answer }, email, turnstile: "t", elapsed_ms: 90000, opened: 2, not_author: true,
}, { "cf-connecting-ip": ip });
const confirm = (mail) => call("/api/confirm", `t=${mail.text.match(/t=([\w-]+)/)[1]}`, { "content-type": "application/x-www-form-urlencoded" });
const github = (issue, user, domain, ok, extra = {}) => call("/api/github-review", {
  action: "upsert", issue, user_id: user, login: `u${user}`, account_created_at: "2020-01-01", domain, all_match: ok, checked_all: true, not_author: true, ...extra,
}, { authorization: `Bearer ${oidc}` }).then((r) => r.body.status);
const withdraw = (issue, user, byMaintainer) => github(issue, user, "", false, { action: "withdraw", by_maintainer: byMaintainer });
const medal = async (domain) => { cached.clear(); return (await call("/api/medals")).body.entries[domain].medal; };
const rows = (where) => db.prepare(`SELECT COUNT(*) AS n FROM reviews WHERE ${where}`).get().n;

test("a body over the limit is refused without being read to its end", async () => {
  for (const [path, limit] of [["/api/reviews", 131072], ["/api/requests", 4096], ["/api/policy-submissions", 4096], ["/api/share/answer", 2048]]) {
    let pulled = 0;
    const body = new ReadableStream({ pull(c) { pulled += 1024; c.enqueue(new Uint8Array(1024).fill(97)); if (pulled > 5e6) c.close(); } });
    const res = await worker.fetch(new Request(SITE + path, { method: "POST", body, duplex: "half", headers: { origin: SITE, "content-type": "application/json" } }), env, { waitUntil() {} });
    assert.equal(res.status, 413, path);
    assert.ok(pulled < limit + 8192, `${path} read ${pulled} bytes`);
  }
});

test("an email review counts once confirmed, and stores no address", async () => {
  assert.equal((await review("a@example.com", "198.51.100.1")).status, 202);
  assert.equal(await medal("entry0"), "none");
  await confirm(sent[0]);
  assert.equal(await medal("entry0"), "bronze");
  assert.ok(!JSON.stringify(db.prepare("SELECT * FROM reviews").all()).includes("example.com"));
  await confirm(sent[0]);
  assert.equal(rows("status = 'confirmed'"), 1, "a link works once");
});

test("text pasted under a disputed statement is kept, and only there", async () => {
  await call("/api/reviews", { domain: "entry0", hash: "h0", answers: { stated_data: "yes", regions: "no" }, email: "q@example.com", not_author: true, turnstile: "t", elapsed_ms: 90000, opened: 1,
    quotes: { regions: "  Stored in Ohio.  ", stated_data: "agrees, so not kept", nonsense: "x" } }, { "cf-connecting-ip": "198.51.100.9" });
  assert.deepEqual(JSON.parse(db.prepare("SELECT quotes FROM reviews").get().quotes), { regions: "Stored in Ohio." });
  await review("r@example.com", "203.0.113.9");
  assert.equal(rows("quotes = ''"), 1, "nothing pasted");
  assert.equal((await review("s@example.com", "203.0.113.8", "entry1", "fixed")).status, 400, "nobody can send 'fixed'");
});

test("a review whose dispute was fixed counts, and its notes go with it", async () => {
  await review("a@example.com", "198.51.100.1", "entry0", "no");
  await confirm(sent[0]);
  assert.equal(await medal("entry0"), "disputed");
  db.exec("UPDATE reviews SET answers = replace(answers, '\"no\"', '\"fixed\"')");
  assert.equal(await medal("entry0"), "bronze");
  db.exec("INSERT INTO dispute_analysis (review_id, review_at, entry_hash, analysis, written_at) VALUES ('gone', 1, 'h0', '{}', 1)");
  await worker.scheduled({ scheduledTime: Date.now() }, env, { waitUntil: (p) => waiting.push(p) });
  await Promise.all(waiting);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM dispute_analysis").get().n, 0);
});

test("a connection is an IPv4 address or an IPv6 /64", () => {
  assert.equal(connectionKey("203.0.113.7"), "203.0.113.7");
  assert.equal(connectionKey("2001:db8:1:2::1"), connectionKey("2001:db8:1:2:ffff:1:2:3"));
  assert.notEqual(connectionKey("2001:db8:1:2::1"), connectionKey("2001:db8:1:3::1"));
  assert.equal(connectionKey(""), null);
});

test("changing IPv6 address within a home network doesn't avoid the hourly limit", async () => {
  const got = [];
  for (let i = 1; i <= 12; i += 1) got.push((await review(`a${i}@example.com`, `2001:db8:1:1::${i.toString(16)}`)).status);
  assert.deepEqual(got, [...Array(10).fill(202), 429, 429]);
});

test("one network can't use up the day's emails", async () => {
  for (let i = 1; i <= 40; i += 1) await review(`a${i}@example.com`, `2001:db8:1:${i.toString(16)}::1`);
  assert.equal(sent.length, 20);
  assert.equal((await review("real@example.org", "203.0.113.9")).status, 202);
});

test("limits hold for requests sent at the same moment", async () => {
  await Promise.all(Array.from({ length: 30 }, (_, i) => review(`a${i}@example.com`, "198.51.100.7")));
  assert.equal(sent.length, 10);
});

test("one person confirming two links at the same moment counts once", async () => {
  await review("bob@example.com", "198.51.100.1");
  await review("bob@example.com", "203.0.113.1");
  await Promise.all(sent.map(confirm));
  assert.equal(rows("status = 'confirmed'"), 1);
  assert.equal(await medal("entry0"), "bronze");
});

test("two people on one network at the same moment: one counts, one is held", async () => {
  await review("a@example.com", "198.51.100.1");
  await review("b@example.com", "198.51.100.2");
  await Promise.all(sent.map(confirm));
  assert.equal(rows("status = 'confirmed'"), 1);
  assert.equal(rows("held_reason = 'network'"), 1);
});

test("a withdrawn review doesn't come back when its issue is edited, only when it is reopened", async () => {
  assert.equal(await github(1, 7, "entry0", false), "disputed");
  assert.equal(await withdraw(1, 7, false), "withdrawn");
  assert.equal(await github(1, 7, "entry0", false), "withdrawn");
  assert.equal(await medal("entry0"), "none");
  assert.equal(await github(1, 7, "entry0", true, { reopened: true }), "counted");
  assert.equal(await medal("entry0"), "silver");
});

test("a new issue doesn't get round a maintainer's withdrawal, but does the author's own", async () => {
  await github(1, 7, "entry0", false);
  await withdraw(1, 7, true);
  assert.equal(await github(2, 7, "entry0", false), "rejected");
  assert.equal(await medal("entry0"), "none");
  assert.equal(await github(3, 8, "entry0", true), "counted", "someone else still can");
  await github(4, 9, "entry1", false);
  await withdraw(4, 9, false);
  assert.equal(await github(5, 9, "entry1", true), "counted");
});

test("one GitHub account can dispute five entries a day; the rest are held", async () => {
  const got = await Promise.all(Object.keys(KB).filter((d) => d !== "privacy_data_map").map((d, i) => github(100 + i, 9, d, false)));
  assert.equal(got.filter((s) => s === "disputed").length, 5);
  assert.equal(got.filter((s) => s === "held").length, 7);
  cached.clear();
  const { entries } = (await call("/api/medals")).body;
  assert.equal(Object.values(entries).filter((e) => e.medal === "disputed").length, 5);
  assert.equal(await github(200, 10, "entry11", false), "disputed", "another account isn't affected");
});

test("the dispute limit leaves other reviews alone, and editing an issue doesn't avoid it", async () => {
  for (let i = 0; i < 5; i += 1) await github(100 + i, 9, `entry${i}`, false);
  assert.equal(await github(106, 9, "entry6", true), "counted");
  assert.equal(await github(106, 9, "entry6", false), "held");
  assert.equal(await github(100, 9, "entry0", false), "disputed", "an existing dispute can be edited");
  assert.equal(await github(106, 9, "entry6", true), "counted");
});

test("email disputes have the same limit, by reviewer and by network", async () => {
  for (let i = 0; i < 7; i += 1) {
    await review(`a${i}@example.com`, `198.51.100.${i}`, `entry${i}`, "missing");
    await confirm(sent.at(-1));
  }
  assert.equal(rows("status = 'confirmed'"), 5);
  assert.equal(rows("held_reason = 'disputes'"), 2);
});

test("public lists ask the database once, not on every request", async () => {
  await call("/api/medals");
  await call("/api/requests");
  const before = queries;
  for (let i = 0; i < 20; i += 1) await Promise.all([call(`/api/medals?x=${i}`), call("/api/requests")]);
  assert.equal(queries, before);
});

test("malformed input is refused, not an error", async () => {
  for (const path of ["/api/reviews", "/api/requests", "/api/policy-submissions"]) {
    for (const raw of ["null", "[]", "1", "{", ""]) assert.equal((await call(path, raw)).status, 400, `${path} ${raw}`);
  }
  for (const domain of ["constructor", "__proto__", "toString", 5, null]) {
    assert.equal((await call("/api/reviews", { domain, answers: {} })).status, 404, String(domain));
  }
  assert.equal((await call("/api/requests", { domain: "constructor", turnstile: "t" })).status, 404);
  assert.equal(await github(1, 7, "constructor", false), "rejected");
});

test("nobody reviews their own work", async () => {
  const send = (not_author) => call("/api/reviews", { domain: "entry0", hash: "h0", answers: { stated_data: "yes", regions: "yes" }, email: "a@example.com",
    turnstile: "t", elapsed_ms: 90000, opened: 1, not_author }, { "cf-connecting-ip": "198.51.100.1" });
  for (const no of [undefined, false, "true"]) assert.equal((await send(no)).status, 400, String(no));
  assert.equal(sent.length, 0);
  assert.equal((await send(true)).status, 202);
  assert.equal(await github(1, 7, "privacy_data_map", true, { login: "MoleHome" }), "rejected", "the maintainer, on our own entry");
  assert.equal(await github(2, 7, "entry0", true, { login: "molehome" }), "counted", "but not on others");
  assert.equal(await github(3, 8, "privacy_data_map", true), "counted", "anyone else can review ours");
});

test("disputes about our own entry that were turned down are public, newest first", async () => {
  assert.deepEqual((await call("/api/own-decisions")).body, { decisions: [] });
  db.exec(`INSERT INTO own_decisions (day, statements, reason) VALUES ('2027-01-02', '["retention.1"]', 'It says 8 days.'), ('2027-01-03', '["github"]', 'Spam.')`);
  cached.clear();
  assert.deepEqual((await call("/api/own-decisions")).body.decisions, [
    { day: "2027-01-03", statements: ["github"], reason: "Spam." }, { day: "2027-01-02", statements: ["retention.1"], reason: "It says 8 days." }]);
  assert.equal((await call("/api/own-decisions", {})).status, 405);
});

test("the daily clean-up runs against the schema", async () => {
  await github(1, 7, "entry0", true);
  await worker.scheduled({}, env, { waitUntil: (p) => waiting.push(p) });
  await Promise.all(waiting);
  assert.equal(rows("1"), 1);
});

// What scripts/carry_reviews.py prints for one entry, run here against the real schema.
const carry = (key, oldHash, newHash) => {
  const sql = execFileSync("python3", [fileURLToPath(new URL("../../scripts/carry_reviews.py", import.meta.url)), "-"],
    { input: JSON.stringify([{ key, old_hash: oldHash, new_hash: newHash }]), encoding: "utf8" });
  db.exec(sql);
};
const OLD = "0123456789abcdef";
const NEW = "fedcba9876543210";
const publish = (hash) => { KB.entry0.hash = hash; FILES["/data/kb.json"] = JSON.stringify(KB); };
const entry0 = async () => { cached.clear(); return (await call("/api/medals")).body.entries.entry0; };
// A worker with its own copy of the knowledge base: it reads the file once.
const again = async () => { api = (await import(`../worker/index.js?v=${(copies += 1)}`)).default; };
let copies = 0;

async function afterCarrying(before) {
  publish(OLD);
  await again();
  await before();
  publish(NEW);
  await again();
  assert.equal((await entry0()).medal, "none", "a new version starts again");
  carry("entry0", OLD, NEW);
}

test("a carried review counts as before, and says so", async () => {
  await afterCarrying(async () => {
    await review("a@example.com", "198.51.100.1");
    await confirm(sent[0]);
    await review("b@example.com", "203.0.113.1", "entry0", "no");
    await confirm(sent[1]);
  });
  const got = await entry0();
  assert.deepEqual([got.medal, got.points, got.carried], ["bronze", 1, true], "the dispute stays behind");
  carry("entry0", NEW, OLD);
  assert.equal(rows(`entry_hash = '${NEW}'`), 1, "once only");
  await review("c@example.com", "192.0.2.1");
  await confirm(sent.at(-1));
  const now = await entry0();
  assert.deepEqual([now.medal, now.points, now.carried], ["silver", 2, undefined]);
});

test("the same person's new review replaces the carried one, by email", async () => {
  await afterCarrying(async () => {
    await review("a@example.com", "198.51.100.1");
    await confirm(sent[0]);
  });
  assert.equal((await review("a@example.com", "198.51.100.1")).status, 202);
  assert.equal((await entry0()).points, 1, "still the carried one until the link is clicked");
  assert.equal((await review("a@example.com", "198.51.100.1")).status, 202);
  await Promise.all(sent.slice(1).map(confirm));
  const got = await entry0();
  assert.deepEqual([got.medal, got.points, got.reviewers, got.carried], ["bronze", 1, 1, undefined]);
  assert.equal(rows("held_reason IS NOT NULL"), 0, "not held because of their own older review");
  assert.equal((await review("a@example.com", "198.51.100.1")).status, 409, "and only once");
});

test("the same account's new review replaces the carried one, on GitHub", async () => {
  await afterCarrying(() => github(1, 7, "entry0", true));
  assert.equal((await entry0()).carried, true);
  assert.equal(await github(2, 7, "entry0", true), "counted", "from a new issue");
  assert.deepEqual([(await entry0()).points, (await entry0()).carried], [2, undefined]);
  assert.equal(await github(3, 7, "entry0", true), "rejected");
  assert.equal(rows("1"), 1);
});

test("editing the old issue reviews the new version", async () => {
  await afterCarrying(() => github(1, 7, "entry0", true));
  assert.equal(await github(1, 7, "entry0", false), "disputed");
  const got = await entry0();
  assert.deepEqual([got.medal, got.carried, rows("1")], ["disputed", undefined, 1]);
});
