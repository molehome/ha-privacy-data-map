// Stand-ins for what Cloudflare gives the Worker, over a real SQLite with both schemas. Also used by dev.mjs. All data is invented.
import { createHash, createHmac, randomBytes } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

export const ORIGIN = "https://manage.privacydatamap.org";
export const PEPPER = "invented-pepper-for-tests";
const read = (path) => readFileSync(new URL(path, import.meta.url));

export function d1() {
  const db = new DatabaseSync(":memory:");
  db.exec(read("../../site/schema.sql").toString());
  // Comes with reviews by pull request. Until that is merged, add it here.
  if (!db.prepare("SELECT 1 FROM pragma_table_info('reviews') WHERE name = 'servers'").get()) db.exec("ALTER TABLE reviews ADD COLUMN servers TEXT NOT NULL DEFAULT ''");
  db.exec(read("../schema.sql").toString());
  const go = (sql, args, how) => {
    if (args.includes(undefined)) throw new Error(`D1 refuses undefined: ${sql}`);
    if (args.some((a) => typeof a === "boolean")) throw new Error("bind a number, not a boolean");
    return db.prepare(sql)[how](...args);
  };
  const tick = () => new Promise((r) => setTimeout(r, 0)); // a network call: let requests interleave
  const bound = (sql, args) => ({
    bind: (...a) => bound(sql, a),
    first: async () => { await tick(); return go(sql, args, "get") ?? null; },
    all: async () => { await tick(); return { results: go(sql, args, "all") }; },
    run: async () => { await tick(); return { meta: { changes: Number(go(sql, args, "run").changes) } }; },
    now: () => ({ meta: { changes: Number(go(sql, args, "run").changes) } }),
  });
  return {
    raw: db,
    prepare: (sql) => bound(sql, []),
    batch: async (list) => {
      await tick();
      db.exec("BEGIN");
      try { const out = list.map((s) => s.now()); db.exec("COMMIT"); return out; } catch (err) { db.exec("ROLLBACK"); throw err; }
    },
  };
}

const standard = ["sold", "advertising", "ai_training", "ai_processing", "ai_companies", "ai_opt_out", "automated_decisions", "access", "correction", "deletion", "object_or_limit", "withdraw_consent", "complain"];
const facts = ["purposes", "requests"];
export const QUESTIONS = [
  ...["controllers", "stated_data", "recipients", "regions", "transfers", "retention"].map((field) => ({ field, kind: "facts", question: `About ${field}?` })),
  ...standard.map((id) => ({ field: `answers.${id}`, kind: "standard", question: `Is it ${id}?` })), ...facts.map((id) => ({ field: `answers.${id}`, kind: "facts", question: `What are the ${id}?` })),
].map((q, i) => ({ n: i + 1, ...q }));
export const HASH = "aaaaaaaaaaaaaaaa";
export const POLICY = "https://thing-privacy.com/policy";
const entry = (domain, name, companies = [`${name} Ltd`], region = "Worldwide") => ({
  domain, name, region, hash: HASH, installs: 1000, status: "draft", asked: false, gaps: [], companies, policies: [{ title: "Policy", url: POLICY }],
  statements: [
    { id: "recipients", label: "Who else receives it", source: POLICY, current: { statement: "Nobody else." } },
    { id: "regions", label: "Where it is kept", source: POLICY, current: { statement: "In the EU." } },
    { id: "retention.0", label: "How long it is kept", source: POLICY, current: { data: "Account", period: "Two years" } },
  ],
});
export const DATA = { entries: { thing: entry("thing", "Thing"), "thing@gb": entry("thing", "Thing", ["Thing Ltd"], "UK"), other: entry("other", "Other"), privacy_data_map: entry("privacy_data_map", "Privacy Data Map", ["Privacy Data Map"]) }, names: { gadget: ["Gadget", 500] }, questions: QUESTIONS };
const types = { css: "text/css", js: "text/javascript", ico: "image/x-icon", woff2: "font/woff2", json: "application/json", md: "text/markdown" };

export function makeEnv(more = {}) {
  const DB = d1();
  const sent = [];
  const env = {
    DB, ORIGIN, SITE_ORIGIN: "https://privacydatamap.org", FROM_ADDRESS: "review@privacydatamap.org", sent,
    BOOTSTRAP_TOKEN: "b".repeat(43), TOTP_KEY: "t".repeat(43), WEBHOOK_SECRET: "w".repeat(40), data: DATA,
    EMAIL: { send: async (m) => { sent.push(m); } },
    SIGNIN_LIMIT: { limit: async () => ({ success: true }) }, WRITE_LIMIT: { limit: async () => ({ success: true }) },
    FINGERPRINT: { fetch: async (_, { body }) => new Response(finger(body)) },
    live: null,
    SITE: { fetch: async (url) => {
      const path = new URL(url).pathname;
      if (path === "/data/kb.json") return Response.json(env.live || Object.fromEntries(Object.entries(env.data.entries).map(([k, e]) => [k, { name: e.name, hash: e.hash }])));
      if (path === "/api/medals") return Response.json({ entries: env.medals || {} });
      return new Response("", { status: 404 });
    } },
    ASSETS: { fetch: async (req) => {
      const path = new URL(req.url).pathname;
      if (path === "/data.json" && !env.realFiles) return Response.json(env.data);
      const file = new URL(`../dist${path}`, import.meta.url);
      const source = path.startsWith("/prompts/") && !existsSync(file) ? new URL(path.endsWith("reading-policies.md") ? "../../docs/READING-POLICIES.md" : `..${path}`, import.meta.url) : existsSync(file) ? file : new URL(`../src${path}`, import.meta.url);
      return existsSync(source) ? new Response(readFileSync(source), { headers: { "content-type": types[path.split(".").pop()] || "text/plain" } }) : new Response("", { status: 404 });
    } },
    ...more,
  };
  return env;
}
export const finger = (text) => createHmac("sha256", PEPPER).update(text).digest("hex");

export const DAY = 86400000;
let count = 0;
export const uuid = () => `00000000-0000-4000-8000-${String((count += 1)).padStart(12, "0")}`;
const insert = (env, table, row) => env.DB.raw.prepare(`INSERT INTO ${table} (${Object.keys(row).join(", ")}) VALUES (${Object.keys(row).map(() => "?").join(", ")})`).run(...Object.values(row));
export { insert };

export function addReview(env, more = {}) {
  const id = uuid();
  insert(env, "reviews", {
    id, domain: "thing", entry_hash: HASH, source: "email", reviewer_hash: finger(`email:reviewer${id}@example.com`), answers: JSON.stringify({ recipients: "no", regions: "yes", "retention.0": "yes" }),
    comment: "", status: "confirmed", created_at: Date.now() - 5000, confirmed_at: Date.now() - 4000, quotes: "", ...more,
  });
  return id;
}

export async function addPerson(env, role, name = role, { fresh = true, way = true } = {}) {
  const id = uuid();
  const token = randomBytes(32).toString("base64url");
  const now = Date.now();
  insert(env, "people", { id, name, role, status: "active", created_at: now, last_at: now });
  const hash = Buffer.from(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token))).toString("hex");
  if (way) insert(env, "passkeys", { id: `key-${id}`, person_id: id, public_key: "", counter: 0, created_at: now });
  const change = randomBytes(32).toString("base64url");
  insert(env, "sessions", { hash, person_id: id, created_at: now, seen_at: now, auth_at: fresh ? now : now - DAY / 24, change_hash: createHash("sha256").update(change).digest("hex"), change_until: fresh ? now + 600000 : 0 });
  return { id, name, role, token, change, cookie: `__Host-pdm=${token}; __Host-pdm-change=${change}` };
}
