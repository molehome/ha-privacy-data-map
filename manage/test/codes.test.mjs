// Two factors, always: the authenticator app, the emailed code, and every way round them we could think of.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { Authenticator } from "./authenticator.mjs";
import { Browser, call, get, post } from "./client.mjs";
import { addPerson, DAY, finger, insert, makeEnv } from "./fakes.mjs";
import { base32, codeAt, stepOf, unlock } from "../worker/totp.js";
import * as codes from "../worker/codes.js";
import { ROUTES } from "../worker/index.js";
import { nightly } from "../worker/index.js";

let env;
beforeEach(() => { env = makeEnv(); console.warn = () => {}; console.error = () => {}; });
const rows = (sql, ...a) => env.DB.raw.prepare(sql).all(...a);
const run = (sql, ...a) => env.DB.raw.prepare(sql).run(...a);
const STEP = 30000;
const bytes = (key) => { let [bits, v, out] = [0, 0, []]; for (const c of key) { v = ((v << 5) | "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c)) & 0xfff; bits += 5; if (bits >= 8) { bits -= 8; out.push((v >> bits) & 255); } } return new Uint8Array(out); };
const appCode = (key, off = 0) => codeAt(bytes(key), Math.floor(Date.now() / STEP) + off);
const mailed = () => /\n(\d{4} \d{4})\n/.exec(env.sent.at(-1).text)[1];
const reuse = () => run("UPDATE totp SET last_step = 0"); // as if half a minute had passed
const wrongOf = (code) => String((Number(code) + 500000) % 1000000).padStart(6, "0");

async function join(email = "hal@example.com", role = "helper") {
  const owner = await addPerson(env, "owner");
  await post(env, owner, "/team/invite", { name: "Hal", email, role });
  const invite = new URL(/https:\S+/.exec(env.sent.at(-1).text)[0]).searchParams.get("t");
  const b = new Browser(env);
  const { body } = await b.send("/auth/totp/start", { invite });
  return { owner, invite, b, key: body.key, body };
}
async function member(email) {
  const j = await join(email);
  const done = await j.b.send("/auth/totp/verify", { code: await appCode(j.key) });
  assert.equal(done.status, 200, JSON.stringify(done.body));
  reuse();
  return { ...j, id: rows("SELECT id FROM people WHERE name = 'Hal'")[0].id };
}

test("the codes are the standard's own examples (RFC 6238)", async () => {
  const secret = new TextEncoder().encode("12345678901234567890");
  for (const [seconds, code] of [[59, "287082"], [1111111109, "081804"], [1111111111, "050471"], [1234567890, "005924"], [2000000000, "279037"], [20000000000, "353130"]])
    assert.equal(await codeAt(secret, Math.floor(seconds / 30)), code);
  assert.equal(base32(secret), "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ");
  assert.equal(await stepOf(secret, "287082", 59000 + STEP), 1, "half a minute late is fine");
  assert.equal(await stepOf(secret, "287082", 59000 + 2 * STEP), null, "a minute isn't");
});

test("joining with an app, then signing in with both codes", async () => {
  const { b, key } = await member();
  assert.equal((await get(env, b, "/")).status, 200);
  assert.equal(rows("SELECT 1 FROM invitations").length, 0);
  const c = new Browser(env);
  assert.equal((await c.send("/auth/code/start", { email: "Hal@Example.com" })).status, 200);
  assert.equal(env.sent.at(-1).to, "Hal@example.com");
  const done = await c.send("/auth/code/verify", { mail: mailed(), code: await appCode(key) });
  assert.equal(done.status, 200);
  assert.equal((await get(env, c, "/")).status, 200);
  assert.equal(rows("SELECT how FROM signins")[0].how, "code");
});

test("one factor is never enough", async () => {
  const { key } = await member();
  for (const body of [{}, { mail: "x" }, { code: "y" }, { mail: true }, { mail: "00000000" }]) {
    const c = new Browser(env);
    await c.send("/auth/code/start", { email: "hal@example.com" });
    const said = { ...body };
    if (body.mail === true) said.mail = mailed();
    if (body.code === "y" || body.mail === "00000000") said.code = await appCode(key);
    const res = await c.send("/auth/code/verify", said);
    assert.equal(res.status, 403, JSON.stringify(body));
    assert.ok(!c.jar["__Host-pdm"]);
  }
  const answers = new Set();
  for (const said of [{ mail: "right", code: "000000" }, { mail: "11111111", code: "right" }]) {
    const c = new Browser(env);
    run("UPDATE challenges SET expires_at = 1");
    await c.send("/auth/code/start", { email: "hal@example.com" });
    answers.add((await c.send("/auth/code/verify", { mail: said.mail === "right" ? mailed() : said.mail, code: said.code === "right" ? await appCode(key) : wrongOf(await appCode(key)) })).body.error);
  }
  assert.equal(answers.size, 1, "it never says which one was wrong");
});

test("a session without a second factor behind it opens nothing", async () => {
  const who = await addPerson(env, "owner", "Nobody", { way: false });
  assert.equal((await get(env, who, "/")).status, 303);
  assert.equal((await post(env, who, "/team/invite", { name: "M", email: "m@example.com", role: "owner" })).status, 401);
  insert(env, "totp", { person_id: who.id, secret: "x", last_step: 0, created_at: 1 });
  assert.equal((await get(env, who, "/")).status, 200);
});

test("nobody can tell from outside who is on the team", async () => {
  await member();
  const passkeyOnly = await addPerson(env, "editor");
  run("UPDATE people SET login_hash = ? WHERE id = ?", finger("login:key@example.com"), passkeyOnly.id);
  const before = env.sent.length;
  const said = [];
  for (const email of ["nobody@example.com", "key@example.com", "hal@example.com"]) {
    const res = await new Browser(env).send("/auth/code/start", { email });
    said.push(JSON.stringify([res.status, res.body, res.cookies.map((c) => c.replace(/=[\w-]{43}/, ""))]));
  }
  assert.equal(new Set(said).size, 1);
  assert.equal(env.sent.length, before + 1, "only the one who uses an app gets an email");
  env.EMAIL.send = async () => { throw new Error("down"); };
  assert.equal((await new Browser(env).send("/auth/code/start", { email: "hal@example.com" })).status, 200, "not even when the email fails");
});

test("people see the addresses and GitHub names they added, and nobody else does", async () => {
  const { b, id } = await member();
  const page = async (who) => (await (await get(env, who, "/account")).text());
  assert.ok((await page(b)).includes("<li>hal@example.com</li>"), "the one they were invited or enrolled with");
  await b.send("/auth/address/start", { email: "Other+x@example.com" });
  await b.send("/auth/address/verify", { mail: mailed() });
  const before = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ id: 77 });
  try { assert.equal((await post(env, b, "/account/identity", { who: "@Rita" })).status, 303); } finally { globalThis.fetch = before; }
  const mine = await page(b);
  for (const text of ["Other+x@example.com", "Rita"]) assert.ok(mine.includes(`<li>${text}</li>`), text);
  const owner = await addPerson(env, "owner", "Olive");
  for (const path of ["/account", "/team", "/", "/health", "/reviewers"]) assert.ok(!/other\+x|>Rita</i.test(await (await get(env, owner, path)).text()), path);
  const stored = JSON.stringify(rows("SELECT * FROM person_identities")) + JSON.stringify(rows("SELECT * FROM challenges")) + JSON.stringify(rows("SELECT * FROM decisions"));
  assert.ok(!/example\.com|rita/i.test(stored), "encrypted in the database");
  // Moved to someone else's row, it can't be read.
  env.DB.raw.prepare("INSERT INTO person_identities (person_id, hash, kind, shown) SELECT ?, hash, kind, shown FROM person_identities WHERE person_id = ?").run(owner.id, id);
  assert.ok(!/other\+x|>Rita</i.test(await page(owner)));
  // One from before we kept them says so, and adding it again shows it.
  env.DB.raw.exec("UPDATE person_identities SET shown = NULL");
  assert.ok((await page(b)).includes("Add it again to see it here."));
  await b.send("/auth/address/start", { email: "Other+x@example.com" });
  await b.send("/auth/address/verify", { mail: mailed() });
  assert.ok((await page(b)).includes("<li>Other+x@example.com</li>"));
  assert.equal(rows("SELECT 1 FROM person_identities WHERE person_id = ?", id).length, 3, "and doesn't add a second");
});

test("the box for an emailed code is still there after the page is opened again", async () => {
  const { b } = await member();
  const page = async (who) => (await (await get(env, who, "/account")).text());
  assert.match(await page(b), /<form data-code="address" class="stack" hidden>/);
  await b.send("/auth/address/start", { email: "other@example.com" });
  const html = await page(b);
  assert.match(html, /<form data-code="address" class="stack">/);
  assert.ok(html.includes("We emailed a code to <strong>other@example.com</strong>"));
  assert.equal((await b.send("/auth/address/verify", { mail: mailed() })).status, 200);
  assert.match(await page(b), /<form data-code="address" class="stack" hidden>/, "gone once used");
  await b.send("/auth/address/start", { email: "third@example.com" });
  env.DB.raw.exec("UPDATE challenges SET expires_at = 1");
  assert.match(await page(b), /<form data-code="address" class="stack" hidden>/, "and once it has run out");
});

test("an address they only review with never gets sign-in codes", async () => {
  const { b, key, id } = await member();
  assert.equal((await post(env, b, "/account/identity", { who: "other@example.com" })).status, 400, "an address has to be proven");
  await b.send("/auth/address/start", { email: "other@example.com" });
  assert.equal((await b.send("/auth/address/verify", { mail: "00000000" })).status, 403);
  assert.equal((await b.send("/auth/address/verify", { mail: mailed() })).status, 200);
  const before = env.sent.length;
  await new Browser(env).send("/auth/code/start", { email: "other@example.com" });
  assert.equal(env.sent.length, before);
  assert.equal(rows("SELECT 1 FROM person_identities WHERE person_id = ?", id).length, 2);
  assert.equal(rows("SELECT login_hash FROM people WHERE id = ?", id)[0].login_hash, finger("login:hal@example.com"));
  assert.ok(key);
});

test("a code from the app works once, even twice at the same moment", async () => {
  const { key } = await member();
  const code = await appCode(key);
  const two = [new Browser(env), new Browser(env)];
  const mails = [];
  for (const c of two) { await c.send("/auth/code/start", { email: "hal@example.com" }); mails.push(mailed()); }
  const done = await Promise.all(two.map((c, i) => c.send("/auth/code/verify", { mail: mails[i], code })));
  assert.deepEqual(done.map((d) => d.status).sort(), [200, 403]);
  const c = new Browser(env);
  await c.send("/auth/code/start", { email: "hal@example.com" });
  assert.equal((await c.send("/auth/code/verify", { mail: mailed(), code: await appCode(key, -1) })).status, 403, "nor an older one");
});

test("the emailed code: one browser, ten minutes, five tries, one use", async () => {
  const { key } = await member();
  const [c, thief] = [new Browser(env), new Browser(env)];
  await c.send("/auth/code/start", { email: "hal@example.com" });
  const mail = mailed();
  await thief.send("/auth/code/start", { email: "nobody@example.com" });
  assert.equal((await thief.send("/auth/code/verify", { mail, code: await appCode(key) })).status, 403, "another browser");
  run("UPDATE challenges SET expires_at = 1 WHERE purpose = 'code'");
  assert.equal((await c.send("/auth/code/verify", { mail, code: await appCode(key) })).status, 403, "too late");
  await c.send("/auth/code/start", { email: "hal@example.com" });
  const right = mailed();
  const tries = await Promise.all(Array.from({ length: 12 }, () => c.send("/auth/code/verify", { mail: "12345678", code: "123456" })));
  assert.ok(tries.every((t) => t.status === 403));
  assert.equal(rows("SELECT tries FROM challenges WHERE person_id IS NOT NULL AND purpose = 'code'")[0].tries, 5, "at once doesn't get more");
  assert.equal((await c.send("/auth/code/verify", { mail: right, code: await appCode(key) })).status, 403, "the right one is too late now");
  const d = new Browser(env);
  await d.send("/auth/code/start", { email: "hal@example.com" });
  const once = mailed();
  assert.equal((await d.send("/auth/code/verify", { mail: once, code: await appCode(key) })).status, 200);
  reuse();
  assert.equal((await d.send("/auth/code/verify", { mail: once, code: await appCode(key) })).status, 403, "used");
});

test("someone who reads their email gets five guesses an hour, across browsers", async () => {
  const { key, id } = await member();
  for (let i = 0; i < 6; i += 1) {
    const c = new Browser(env);
    await c.send("/auth/code/start", { email: "hal@example.com" });
    const bad = wrongOf(await appCode(key));
    if (i < 5) assert.equal((await c.send("/auth/code/verify", { mail: mailed(), code: bad })).status, 403);
    run("UPDATE challenges SET expires_at = 1"); // so that the limit on emails doesn't answer first
  }
  const c = new Browser(env);
  await c.send("/auth/code/start", { email: "hal@example.com" });
  assert.equal((await c.send("/auth/code/verify", { mail: mailed(), code: await appCode(key) })).status, 403, "even the right one, for now");
  assert.equal(rows("SELECT COUNT(*) AS n FROM signins WHERE how = 'code_refused' AND person_id = ?", id)[0].n, 5, "and they can see it");
  run("UPDATE totp SET fails_from = ?", Date.now() - DAY);
  const d = new Browser(env);
  await d.send("/auth/code/start", { email: "hal@example.com" });
  assert.equal((await d.send("/auth/code/verify", { mail: mailed(), code: await appCode(key) })).status, 200, "an hour later it works");
  assert.equal(rows("SELECT fails FROM totp")[0].fails, 0);
});

test("a stranger who knows the address can't lock them out, or fill their inbox", async () => {
  const { key } = await member();
  for (let i = 0; i < 10; i += 1) {
    const c = new Browser(env);
    await c.send("/auth/code/start", { email: "nobody@example.com" });
    await c.send("/auth/code/verify", { mail: "11111111", code: "111111" });
  }
  assert.equal(rows("SELECT fails FROM totp")[0].fails, 0);
  const before = env.sent.length;
  for (let i = 0; i < 9; i += 1) await new Browser(env).send("/auth/code/start", { email: "hal@example.com" });
  assert.equal(env.sent.length, before + 5, "five in ten minutes");
  for (let i = 0; i < 40; i += 1) { run("UPDATE challenges SET expires_at = 1"); await new Browser(env).send("/auth/code/start", { email: "hal@example.com" }); }
  assert.equal(env.sent.length, before + 20, "twenty in a day");
  assert.ok(key);
});

test("the secret: encrypted, tied to its person, shown once, never in a page or the history", async () => {
  const { b, key, id } = await member();
  const everything = JSON.stringify(["people", "totp", "challenges", "decisions", "invitations", "signins", "sessions"].map((t) => rows(`SELECT * FROM ${t}`)));
  assert.ok(!everything.includes(key));
  const { secret } = rows("SELECT secret FROM totp")[0];
  assert.deepEqual(await unlock(env, id, secret), bytes(key));
  await assert.rejects(unlock(env, "someone-else", secret), "another person's row");
  await assert.rejects(unlock({ TOTP_KEY: "u".repeat(43) }, id, secret), "another key");
  for (const path of ["/account", "/team", "/"]) assert.ok(!(await (await get(env, b, path)).text()).includes(key), path);
});

test("without its key this way in is off, and never falls back to something weaker", async () => {
  const { b, key } = await member();
  for (const bad of [undefined, "", "short"]) {
    env.TOTP_KEY = bad;
    for (const [path, body] of [["/auth/code/start", { email: "hal@example.com" }], ["/auth/code/verify", { mail: "1", code: await appCode(key) }], ["/auth/code/again", { code: await appCode(key) }], ["/auth/totp/start", { email: "x@example.com" }], ["/auth/totp/verify", { code: "123456" }]])
      assert.equal((await b.send(path, body)).status, 503, `${path} ${bad}`);
    assert.doesNotMatch(await (await call(env, "/signin")).text(), /Authenticator app/);
  }
});

test("joining: the app has to prove itself, and the invitation works once, for one way in", async () => {
  const { b, invite, key } = await join();
  assert.equal((await b.send("/auth/totp/verify", { code: wrongOf(await appCode(key)) })).status, 403);
  assert.equal(rows("SELECT status FROM people WHERE name = 'Hal'")[0].status, "invited");
  assert.equal((await new Browser(env).send("/auth/totp/verify", { code: await appCode(key) })).status, 403, "another browser");
  const other = new Browser(env);
  const second = (await other.send("/auth/totp/start", { invite })).body.key;
  const [x, y] = await Promise.all([b.send("/auth/totp/verify", { code: await appCode(key) }), other.send("/auth/totp/verify", { code: await appCode(second) })]);
  assert.deepEqual([x.status, y.status].sort(), [200, 403]);
  assert.equal(rows("SELECT 1 FROM totp").length, 1);
  assert.equal((await new Browser(env).register(new Authenticator(), { invite })).status, 403);
  assert.equal((await new Browser(env).send("/auth/totp/start", { invite })).status, 403);
});

test("a new link takes every old way in away, and moves sign-in codes to the new address", async () => {
  const { owner, b, id } = await member();
  await post(env, owner, `/team/${id}/link`, { email: "new@example.com" });
  assert.equal((await get(env, b, "/")).status, 200, "not until it is used");
  const invite = new URL(/https:\S+/.exec(env.sent.at(-1).text)[0]).searchParams.get("t");
  const c = new Browser(env);
  assert.equal((await c.register(new Authenticator(), { invite })).status, 200);
  assert.equal((await get(env, b, "/")).status, 303);
  assert.equal(rows("SELECT 1 FROM totp").length, 0);
  assert.deepEqual(rows("SELECT login_hash FROM people WHERE id = ?", id).map((r) => r.login_hash), [finger("login:new@example.com")]);
});

test("adding an app later needs a recent check, the emailed code and the app's", async () => {
  const stale = await addPerson(env, "editor", "Stale", { fresh: false });
  assert.equal((await call(env, "/auth/totp/start", { method: "POST", cookie: stale.cookie, json: { email: "e@example.com" } })).status, 403);
  const b = new Browser(env);
  const who = await addPerson(env, "editor", "Eve");
  const elsewhere = `__Host-pdm=${who.token}`;
  const key0 = new Authenticator();
  b.jar["__Host-pdm"] = who.token;
  assert.equal((await b.register(key0, {})).status, 403, "a session alone can't add a way in");
  b.jar["__Host-pdm-change"] = who.change;
  assert.equal((await b.register(key0, {})).status, 200);
  await b.signin(key0);
  assert.equal((await get(env, { cookie: elsewhere }, "/")).status, 303, "signing in again replaced it");
  const { key } = (await b.send("/auth/totp/start", { email: "eve@example.com" })).body;
  assert.equal((await b.send("/auth/totp/verify", { code: await appCode(key) })).status, 403, "without the emailed code");
  assert.equal((await b.send("/auth/totp/verify", { code: await appCode(key), mail: "00000000" })).status, 403);
  assert.equal((await b.send("/auth/totp/verify", { code: await appCode(key), mail: mailed() })).status, 200);
  assert.equal(rows("SELECT login_hash FROM people WHERE id = ?", who.id)[0].login_hash, finger("login:eve@example.com"));
  const other = await addPerson(env, "helper", "Mallory");
  const m = new Browser(env);
  [m.jar["__Host-pdm"], m.jar["__Host-pdm-change"]] = [other.token, other.change];
  const theirs = (await m.send("/auth/totp/start", { email: "eve@example.com" })).body.key;
  assert.equal((await m.send("/auth/totp/verify", { code: await appCode(theirs), mail: mailed() })).status, 409, "someone else's address, even with its code");
});

test("checking again with a code: fresh for a while, with a new cookie", async () => {
  const { b, key, id } = await member();
  run("UPDATE people SET role = 'owner' WHERE id = ?", id);
  run("UPDATE sessions SET change_until = 1 WHERE person_id = ?", id);
  const old = b.cookie;
  assert.equal((await post(env, b, "/settings", {})).headers.get("location"), "/signin?again=/health");
  assert.equal((await b.send("/auth/code/again", { code: wrongOf(await appCode(key)) })).status, 403);
  assert.equal((await b.send("/auth/code/again", { code: await appCode(key) })).status, 200);
  assert.notEqual(b.cookie, old);
  assert.equal((await get(env, { cookie: old }, "/")).status, 303, "a copied cookie stops working");
  assert.equal((await post(env, b, "/team/invite", { name: "New", email: "n@example.com", role: "helper" })).headers.get("location"), "/team?done=invited");
});

test("the last way in can't be removed, and removing one signs out everywhere else", async () => {
  const { b, id } = await member();
  assert.equal((await post(env, b, "/account/app/remove")).status, 409);
  const key = new Authenticator();
  assert.equal((await b.register(key, {})).status, 200);
  const other = new Browser(env);
  await other.signin(key);
  const [x, y] = await Promise.all([post(env, b, "/account/app/remove"), post(env, b, "/account/passkey/remove", { key: rows("SELECT id FROM passkeys WHERE person_id = ?", id)[0].id })]);
  assert.deepEqual([x.status, y.status].sort(), [303, 409], "both at once: one stays");
  assert.equal((await get(env, other, "/")).status, 303);
  assert.equal(rows("SELECT (SELECT COUNT(*) FROM passkeys WHERE person_id = ?1) + (SELECT COUNT(*) FROM totp WHERE person_id = ?1) AS n", id)[0].n, 1);
});

test("nobody can remove someone else's way in", async () => {
  const { id } = await member();
  const mallory = await addPerson(env, "editor", "Mallory");
  insert(env, "passkeys", { id: "second", person_id: mallory.id, public_key: "", counter: 0, created_at: 1 });
  insert(env, "passkeys", { id: "hals", person_id: id, public_key: "", counter: 0, created_at: 1 });
  assert.equal((await post(env, mallory, "/account/passkey/remove", { key: "hals" })).status, 409);
  assert.equal(rows("SELECT 1 FROM passkeys WHERE id = 'hals'").length, 1);
});

test("a removed person's app is gone, and an emailed code they still have is worth nothing", async () => {
  const { owner, key, id } = await member();
  const c = new Browser(env);
  await c.send("/auth/code/start", { email: "hal@example.com" });
  const mail = mailed();
  await post(env, owner, `/team/${id}/remove`);
  assert.equal((await c.send("/auth/code/verify", { mail, code: await appCode(key) })).status, 403);
  for (const t of ["totp", "signins", "sessions", "person_identities", "challenges"]) assert.equal(rows(`SELECT 1 FROM ${t} WHERE person_id = ?`, id).length, 0, t);
});

test("thousands of people starting to sign in don't stop the next one", async () => {
  const add = env.DB.raw.prepare("INSERT INTO challenges (hash, flow_hash, purpose, expires_at) VALUES (?, 'x', 'signin', ?)");
  for (let i = 0; i < 6000; i += 1) add.run(`h${i}`, Date.now() + 60000);
  assert.equal((await new Browser(env).send("/auth/signin/options", {})).status, 200);
});

test("the setup page is only there while there is no owner", async () => {
  assert.equal((await call(env, "/setup")).status, 200);
  const owner = await addPerson(env, "owner");
  assert.equal((await call(env, "/setup")).status, 404);
  await addPerson(env, "editor");
  run("UPDATE people SET status = 'removed' WHERE id = ?", owner.id);
  assert.equal((await call(env, "/setup")).status, 200, "the owner lost everything: other people don't stand in the way");
  insert(env, "settings", { key: "bootstrap_used", value: "1" });
  assert.equal((await call(env, "/setup")).status, 404, "but never by itself");
  env = makeEnv({ BOOTSTRAP_TOKEN: undefined });
  assert.equal((await call(env, "/setup")).status, 404);
});

test("old sign-ins are forgotten after 90 days", async () => {
  const who = await addPerson(env, "owner");
  insert(env, "signins", { person_id: who.id, at: Date.now() - 91 * DAY, how: "passkey" });
  insert(env, "signins", { person_id: who.id, at: Date.now() - DAY, how: "code" });
  await nightly(env);
  assert.equal(rows("SELECT 1 FROM signins").length, 1);
});

test("every public way in is counted for each connection", async () => {
  const open = ROUTES.filter((r) => r.path.startsWith("/auth/"));
  assert.ok(open.length >= 9 && open.every((r) => r.limit === "signin" && r.body === "json"));
  env.SIGNIN_LIMIT = { limit: async () => ({ success: false }) };
  for (const r of open.filter((x) => x.needs === "public")) assert.equal((await new Browser(env).send(r.path, {})).status, 429, r.path);
  assert.equal(typeof codes.checkCode, "function");
});
