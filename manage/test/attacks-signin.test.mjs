// What an independent review could do to signing in on 30 December 2026, before it was fixed. Each test is one of its attacks.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { Authenticator } from "./authenticator.mjs";
import { Browser, call, get, post } from "./client.mjs";
import { addPerson, makeEnv } from "./fakes.mjs";
import worker from "../worker/index.js";
import { codeAt, mailHash } from "../worker/totp.js";
let env;
beforeEach(() => { env = makeEnv(); console.warn = () => {}; console.error = () => {}; });
const rows = (s, ...a) => env.DB.raw.prepare(s).all(...a);
const run = (s, ...a) => env.DB.raw.prepare(s).run(...a);
const bytes = (key) => { let [bits, v, out] = [0, 0, []]; for (const c of key) { v = ((v << 5) | "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c)) & 0xfff; bits += 5; if (bits >= 8) { bits -= 8; out.push((v >> bits) & 255); } } return new Uint8Array(out); };
const appCode = (k) => codeAt(bytes(k), Math.floor(Date.now() / 30000));
const mailed = () => /\n(\d{4} \d{4})\n/.exec(env.sent.at(-1).text)[1];
const reuse = () => run("UPDATE totp SET last_step = 0");
const link = () => new URL(/https:\S+/.exec(env.sent.at(-1).text)[0]).searchParams.get("t");
let owner;
async function member(email = "hal@example.com", name = "Hal") {
  owner ??= null; owner = await addPerson(env, "owner", "Own" + name);
  await post(env, owner, "/team/invite", { name, email, role: "helper" });
  const b = new Browser(env), invite = link();
  const { key } = (await b.send("/auth/totp/start", { invite })).body;
  assert.equal((await b.send("/auth/totp/verify", { code: await appCode(key) })).status, 200);
  reuse();
  return { b, key, id: rows("SELECT id FROM people WHERE name = ?", name)[0].id };
}
test("A stranger can't lock an app-only member out for the day", async () => {
  const { b, key } = await member();
  for (let i = 0; i < 20; i++) { run("UPDATE challenges SET expires_at=1"); await new Browser(env).send("/auth/code/start", { email: "hal@example.com" }); }
  run("UPDATE challenges SET expires_at=1");
  const n = env.sent.length, c = new Browser(env);
  c.jar["__Host-pdm-known"] = b.jar["__Host-pdm-known"];
  await c.send("/auth/code/start", { email: "hal@example.com" });
  assert.equal(env.sent.length, n + 1, "the member asks for a code and none is sent"); assert.ok(key);
});
test("B one IPv6 /64 is one connection for the limiter", async () => {
  const seen = new Set(); env.SIGNIN_LIMIT = { limit: async ({ key }) => { seen.add(key); return { success: true }; } };
  for (let i = 1; i <= 50; i++) await call(env, "/auth/signin/options", { method: "POST", json: {}, headers: { "cf-connecting-ip": `2001:db8:1:1::${i.toString(16)}` } });
  assert.equal(seen.size, 1, `${seen.size} budgets`);
});
test("B2 a full challenge table doesn't stop everybody", async () => {
  run("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<60000) INSERT INTO challenges (hash,flow_hash,purpose,expires_at) SELECT 'h'||i,'x','code',? FROM n", Date.now() + 600000);
  assert.equal((await new Browser(env).send("/auth/signin/options", {})).status, 200);
});
test("C a helper can't send more than ten emails a day to anyone", async () => {
  const h = await addPerson(env, "helper");
  await Promise.all(Array.from({ length: 20 }, () => call(env, "/auth/totp/start", { method: "POST", cookie: h.cookie, json: { email: "victim@elsewhere.example" } })));
  await Promise.all(Array.from({ length: 20 }, () => call(env, "/auth/address/start", { method: "POST", cookie: h.cookie, json: { email: "victim@elsewhere.example" } })));
  assert.equal(env.sent.length, 10);
});
test("D a stolen fresh cookie isn't enough to replace every way in", async () => {
  const { b, id } = await member();
  const thief = new Browser(env); thief.jar["__Host-pdm"] = b.jar["__Host-pdm"];
  const before = env.sent.length;
  assert.equal((await thief.send("/auth/totp/start", { email: "thief@evil.example" })).status, 403);
  assert.equal((await thief.send("/auth/register/options", {})).status, 403);
  assert.equal((await post(env, { cookie: `__Host-pdm=${thief.jar["__Host-pdm"]}` }, "/account/app/remove")).headers.get("location"), "/signin?again=/account");
  assert.equal(env.sent.length, before);
  assert.ok(id);
});
test("E someone who reads the database can't work out the emailed code", async () => {
  await member();
  const a = new Browser(env); await a.send("/auth/code/start", { email: "hal@example.com" });
  const real = mailed().replace(" ", ""), flow = a.jar["__Host-pdm-flow"];
  const { mail_hash } = rows("SELECT mail_hash FROM challenges WHERE purpose='code' AND person_id IS NOT NULL")[0];
  assert.equal(await mailHash(env, flow, real), mail_hash);
  assert.notEqual(await mailHash({ TOTP_KEY: "another key, as they don't have ours" }, flow, real), mail_hash);
  assert.notEqual(createHash("sha256").update(`mail:${flow}:${real}`).digest("hex"), mail_hash);
});
test("F sign-in codes only go to the address that was proven", async () => {
  await member("hal@example.com"); const n = env.sent.length;
  await new Browser(env).send("/auth/code/start", { email: "hal+attacker@example.com" });
  assert.equal(env.sent.length, n, `sent to ${env.sent.at(-1).to}`);
});
test("F2 nor to a look-alike that lowercases to it", async () => {
  await member("mike@example.com"); const n = env.sent.length;
  await new Browser(env).send("/auth/code/start", { email: "mi\u212Ae@example.com" });
  assert.equal(env.sent.length, n, `sent to ${JSON.stringify(env.sent.at(-1).to)} non-ascii=${/[^\x00-\x7f]/.test(env.sent.at(-1).to)}`);
});
test("G the answer doesn't wait for anything that depends on the address", async () => {
  await member();
  const [prepare, print] = [env.DB.prepare, env.FINGERPRINT.fetch];
  for (const email of ["nobody@example.com", "hal@example.com"]) {
    env.DB.prepare = () => { throw new Error("asked the database first"); };
    env.FINGERPRINT.fetch = () => new Promise(() => {}); // never answers
    const res = await worker.fetch(new Request("https://manage.privacydatamap.org/auth/code/start", { method: "POST", body: JSON.stringify({ email }), headers: { origin: "https://manage.privacydatamap.org", "content-type": "application/json" } }), env, { waitUntil: () => {} });
    assert.equal(res.status, 200);
    [env.DB.prepare, env.FINGERPRINT.fetch] = [prepare, print];
  }
});
for (const how of ["passkey", "code"]) test(`H removing a ${how} beats a sign-in with it that is half-way`, async () => {
  const { b, key, id } = await member(); const pk = new Authenticator();
  assert.equal((await b.register(pk, {})).status, 200);
  const thief = new Browser(env); const orig = env.DB.batch; let armed = false;
  if (how === "code") await thief.send("/auth/code/start", { email: "hal@example.com" });
  const opts = how === "passkey" ? (await thief.send("/auth/signin/options", {})).body : null;
  armed = true;
  env.DB.batch = async (l) => { if (armed && l.length > 2) { armed = false; const r = await post(env, b, how === "passkey" ? "/account/passkey/remove" : "/account/app/remove", how === "passkey" ? { key: rows("SELECT id FROM passkeys WHERE person_id = ?", id)[0].id } : {}); assert.equal(r.headers.get("location"), "/account?done=way"); } return orig(l); };
  if (how === "passkey") await thief.send("/auth/signin/verify", pk.get(opts)); else await thief.send("/auth/code/verify", { mail: mailed(), code: await appCode(key) });
  env.DB.batch = orig;
  assert.equal((await get(env, thief, "/")).status, 303, "the removed way in still has a session"); assert.ok(id);
});
test("I two people never share one sign-in address", async () => {
  await member("hal@example.com", "Hal");
  await member("hal+two@example.com", "Two"); // another mailbox, perhaps, so another person can have it
  assert.equal(new Set(rows("SELECT login_hash FROM people WHERE login_hash IS NOT NULL").map((r) => r.login_hash)).size, 2);
  assert.equal((await post(env, owner, "/team/invite", { name: "Three", email: "HAL@example.com", role: "helper" })).status, 409);
  assert.equal(rows("SELECT 1 FROM people WHERE name = 'Three'").length, 0);
});
test("J a cookie name with a Unicode space in front isn't ours", async () => {
  const h = await addPerson(env, "helper");
  assert.equal((await call(env, "/", { headers: { cookie: `\u00a0__Host-pdm=${h.token}` } })).status, 303);
});
test("K guessing the app's code with the mailbox slows down over days", async () => {
  await member(); let tried = 0; const real = Date.now; let t = real();
  try { for (let h = 0; h < 48; h++) { t += 3600001; Date.now = () => t; const c = new Browser(env); await c.send("/auth/code/start", { email: "hal@example.com" });
    if (!/code/.test(env.sent.at(-1).subject)) continue; const m = mailed(); const before = rows("SELECT COUNT(*) n FROM signins WHERE how='code_refused'")[0].n;
    for (let i = 0; i < 5; i++) await c.send("/auth/code/verify", { mail: m, code: "000000" });
    tried += rows("SELECT COUNT(*) n FROM signins WHERE how='code_refused'")[0].n - before; } } finally { Date.now = real; }
  assert.ok(tried < 50, `${tried} guesses in 48 hours`);
});
