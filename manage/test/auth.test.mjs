// Signing in: invitations, passkeys, sessions, the first owner. node --test manage/test
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { Authenticator } from "./authenticator.mjs";
import { Browser, call, get, post } from "./client.mjs";
import { addPerson, DAY, finger, makeEnv, insert, uuid } from "./fakes.mjs";
import { whoIs } from "../worker/auth.js";

let env;
beforeEach(() => { env = makeEnv(); console.warn = () => {}; console.error = () => {}; });
const rows = (sql, ...a) => env.DB.raw.prepare(sql).all(...a);
const setup = async (key = new Authenticator()) => {
  const b = new Browser(env);
  const done = await b.register(key, { setup: env.BOOTSTRAP_TOKEN, name: "Olive Owner" });
  return { b, key, done };
};
const inviteLink = () => new URL(/https:\S+/.exec(env.sent.at(-1).text)[0]).searchParams.get("t");

for (const [name, alg] of [["ES256", -7], ["RS256", -257]]) {
  test(`the first owner is made once, and signs in again (${name})`, async () => {
    const { b, key, done } = await setup(new Authenticator({ alg }));
    assert.equal(done.status, 200);
    assert.deepEqual(rows("SELECT name, role, status FROM people").map((r) => ({ ...r })), [{ name: "Olive Owner", role: "owner", status: "active" }]);
    assert.equal((await get(env, b, "/")).status, 200);
    const again = await new Browser(env).register(new Authenticator(), { setup: env.BOOTSTRAP_TOKEN, name: "Mallory" });
    assert.equal(again.status, 403);
    const other = new Browser(env);
    assert.equal((await other.signin(key)).status, 200);
    assert.equal((await get(env, other, "/team")).status, 200);
  });
}

test("two people using the setup code at the same moment: one owner", async () => {
  const [a, b] = [new Browser(env), new Browser(env)];
  const [ka, kb] = [new Authenticator(), new Authenticator()];
  const oa = await a.send("/auth/register/options", { setup: env.BOOTSTRAP_TOKEN, name: "A" });
  const ob = await b.send("/auth/register/options", { setup: env.BOOTSTRAP_TOKEN, name: "B" });
  const done = await Promise.all([a.send("/auth/register/verify", ka.create(oa.body)), b.send("/auth/register/verify", kb.create(ob.body))]);
  assert.deepEqual(done.map((d) => d.status).sort(), [200, 403]);
  assert.equal(rows("SELECT 1 FROM people").length, 1);
  assert.equal(rows("SELECT 1 FROM passkeys").length, 1);
  assert.equal(rows("SELECT 1 FROM sessions").length, 1);
});

test("the setup code: wrong, short or missing doesn't work", async () => {
  assert.equal((await new Browser(env).register(new Authenticator(), { setup: "x".repeat(43), name: "M" })).status, 403);
  for (const secret of [undefined, "", "short"]) {
    env.BOOTSTRAP_TOKEN = secret;
    assert.equal((await new Browser(env).register(new Authenticator(), { setup: secret ?? "undefined", name: "M" })).status, 403);
  }
});

test("cookies: __Host-, HttpOnly, Secure, SameSite=Strict, and only hashes are stored", async () => {
  const { b, done } = await setup();
  for (const c of done.cookies) for (const part of ["__Host-", "Path=/", "HttpOnly", "Secure", "SameSite=Strict"]) assert.ok(c.includes(part), c);
  const token = b.jar["__Host-pdm"];
  assert.ok(!JSON.stringify(rows("SELECT * FROM sessions")).includes(token));
});

test("a challenge works once, for five minutes, in the browser it was given to", async () => {
  const { key } = await setup();
  const b = new Browser(env);
  const { body } = await b.send("/auth/signin/options", {});
  const answer = key.get(body);
  const thief = new Browser(env);
  await thief.send("/auth/signin/options", {});
  assert.equal((await thief.send("/auth/signin/verify", answer)).status, 400, "another browser");
  assert.equal((await b.send("/auth/signin/verify", answer)).status, 200);
  assert.equal((await b.send("/auth/signin/verify", answer)).status, 400, "used already");
  const late = await b.send("/auth/signin/options", {});
  env.DB.raw.exec("UPDATE challenges SET expires_at = 1");
  assert.equal((await b.send("/auth/signin/verify", key.get(late.body))).status, 400, "too late");
});

test("a failed try uses up the challenge too", async () => {
  const { key } = await setup();
  const b = new Browser(env);
  const { body } = await b.send("/auth/signin/options", {});
  const bad = key.get(body);
  bad.response.signature = Buffer.from("nonsense").toString("base64url");
  assert.equal((await b.send("/auth/signin/verify", bad)).status, 403);
  assert.equal((await b.send("/auth/signin/verify", key.get(body))).status, 400);
});

test("another site, another name, no fingerprint or PIN, a challenge for something else: refused", async () => {
  const { key } = await setup();
  for (const change of [{ origin: "https://manage.privacydatamap.org.evil.example" }, { rpId: "evil.example" }, { verified: false }]) {
    const saved = { origin: key.origin, rpId: key.rpId, verified: key.verified };
    Object.assign(key, change);
    assert.equal((await new Browser(env).signin(key)).status, 403, JSON.stringify(change));
    Object.assign(key, saved);
  }
  env.DB.raw.exec("DELETE FROM people; DELETE FROM settings");
  for (const change of [{ origin: "https://evil.example" }, { rpId: "evil.example" }, { verified: false }])
    assert.equal((await setup(new Authenticator(change))).done.status, 400, JSON.stringify(change));
  const b = new Browser(env);
  const { body } = await b.send("/auth/signin/options", {});
  assert.equal((await b.send("/auth/register/verify", new Authenticator().create({ ...body, user: { id: "eA" } }))).status, 400, "a sign-in challenge can't register");
});

test("a sign count that doesn't go up is refused: the key may have been copied", async () => {
  const { key } = await setup();
  assert.equal((await new Browser(env).signin(key)).status, 200);
  assert.equal((await new Browser(env).signin(key)).status, 200);
  key.counter = 0;
  assert.equal((await new Browser(env).signin(key)).status, 403);
});

test("someone else's key can't be used with your name on it", async () => {
  const { key } = await setup();
  key.user = Buffer.from("somebody-else").toString("base64url");
  assert.equal((await new Browser(env).signin(key)).status, 403);
  assert.equal((await new Browser(env).signin(new Authenticator())).status, 403);
});

test("an invitation: hashed, the address encrypted, works once, expires", async () => {
  const owner = await addPerson(env, "owner");
  const res = await post(env, owner, "/team/invite", { name: "Hal Helper", email: "Hal.Helper+x@gmail.com", role: "helper" });
  assert.equal(res.status, 303);
  assert.equal(env.sent[0].to, "Hal.Helper+x@gmail.com");
  const token = inviteLink();
  const everything = JSON.stringify(["people", "invitations", "person_identities", "decisions"].map((t) => rows(`SELECT * FROM ${t}`))).toLowerCase();
  assert.ok(!everything.includes(token.toLowerCase()) && !everything.includes("gmail"), "no token, and no address that can be read, in the database");
  assert.equal(rows("SELECT hash FROM person_identities")[0].hash, finger("email:halhelper@gmail.com"), "the same fingerprint as the site makes");
  assert.match(await (await call(env, `/join?t=${token}`)).text(), /Hello Hal Helper/);
  assert.equal(rows("SELECT status FROM people WHERE name = 'Hal Helper'")[0].status, "invited", "opening the link changes nothing");
  const b = new Browser(env);
  assert.equal((await b.register(new Authenticator(), { invite: token })).status, 200);
  assert.equal((await get(env, b, "/")).status, 200);
  assert.equal((await new Browser(env).register(new Authenticator(), { invite: token })).status, 403, "used");
  await post(env, owner, "/team/invite", { name: "Late", email: "late@example.com", role: "editor" });
  env.DB.raw.exec("UPDATE invitations SET expires_at = 1");
  assert.equal((await new Browser(env).register(new Authenticator(), { invite: inviteLink() })).status, 403, "expired");
});

test("a new link replaces the lost passkey and ends its sessions", async () => {
  const owner = await addPerson(env, "owner");
  await post(env, owner, "/team/invite", { name: "Ed", email: "ed@example.com", role: "editor" });
  const [old, b] = [new Authenticator(), new Browser(env)];
  await b.register(old, { invite: inviteLink() });
  const { id } = rows("SELECT id FROM people WHERE name = 'Ed'")[0];
  await post(env, owner, `/team/${id}/link`, { email: "ed@example.com" });
  assert.equal((await get(env, b, "/")).status, 200, "nothing ends until it is used");
  assert.equal((await new Browser(env).register(new Authenticator(), { invite: inviteLink() })).status, 200);
  assert.equal((await get(env, b, "/")).status, 303);
  assert.equal((await new Browser(env).signin(old)).status, 403);
});

test("an email that can't be sent, or a website that doesn't answer, leaves nothing behind", async () => {
  const owner = await addPerson(env, "owner");
  env.EMAIL.send = async () => { throw new Error("no"); };
  assert.equal((await post(env, owner, "/team/invite", { name: "X", email: "x@example.com", role: "helper" })).status, 502);
  env.FINGERPRINT = { fetch: async () => new Response(null, { status: 503 }) };
  assert.equal((await post(env, owner, "/team/invite", { name: "X", email: "x@example.com", role: "helper" })).status, 503);
  assert.equal(rows("SELECT 1 FROM people").length, 1);
  assert.equal(rows("SELECT 1 FROM invitations").length, 0);
});

test("removing someone ends every session at once, and frees what they had", async () => {
  const [owner, ed] = [await addPerson(env, "owner"), await addPerson(env, "editor", "Ed")];
  insert(env, "sessions", { hash: "second", person_id: ed.id, created_at: Date.now(), seen_at: Date.now(), auth_at: Date.now() });
  insert(env, "person_conflicts", { person_id: ed.id, company: "Thing", added_at: 1 });
  insert(env, "work_items", { id: uuid(), kind: "servers", source: "servers", ref: "r", version: 1, domain: "thing", state: "new", created_at: 1, updated_at: 1, claimed_by: ed.id, first_by: ed.id });
  assert.equal((await get(env, ed, "/")).status, 200);
  assert.equal((await post(env, owner, `/team/${ed.id}/remove`)).status, 303);
  assert.equal((await get(env, ed, "/")).status, 303);
  assert.equal((await post(env, ed, "/account/company", { company: "Thing" })).status, 401);
  for (const t of ["sessions", "person_conflicts", "person_identities", "passkeys"]) assert.equal(rows(`SELECT 1 FROM ${t} WHERE person_id = ?`, ed.id).length, 0, t);
  assert.deepEqual({ ...rows("SELECT claimed_by, first_by FROM work_items")[0] }, { claimed_by: null, first_by: null });
});

test("a changed role counts at the next click, and there is always an owner", async () => {
  const [owner, ed] = [await addPerson(env, "owner"), await addPerson(env, "editor", "Ed")];
  await post(env, owner, `/team/${ed.id}/role`, { role: "helper" });
  assert.equal((await post(env, ed, "/reviewers/trust", {})).status, 403);
  assert.equal((await post(env, owner, `/team/${owner.id}/role`, { role: "helper" })).status, 409);
  assert.equal((await post(env, owner, `/team/${owner.id}/remove`)).status, 400);
  await post(env, owner, `/team/${ed.id}/role`, { role: "owner" });
  assert.equal((await post(env, owner, `/team/${owner.id}/role`, { role: "helper" })).status, 303);
});

test("sessions end after an hour unused and after twelve hours whatever happens", async () => {
  const who = await addPerson(env, "helper");
  const req = new Request("https://manage.privacydatamap.org/", { headers: { cookie: who.cookie } });
  const start = Date.now();
  assert.ok(await whoIs(req, env, start + 59 * 60000));
  assert.ok(await whoIs(req, env, start + 110 * 60000), "used 51 minutes ago");
  assert.equal(await whoIs(req, env, start + 175 * 60000), null);
  env.DB.raw.exec(`UPDATE sessions SET seen_at = ${start + DAY / 2}`);
  assert.equal(await whoIs(req, env, start + DAY / 2 + 1), null);
});

test("managing people needs a recent passkey", async () => {
  const stale = await addPerson(env, "owner", "Stale", { fresh: false });
  const res = await post(env, stale, "/team/invite", { name: "X", email: "x@example.com", role: "owner" });
  assert.equal(res.headers.get("location"), "/signin?again=/team");
  assert.equal(env.sent.length, 0);
  assert.equal((await call(env, "/auth/register/options", { method: "POST", json: {}, cookie: stale.cookie })).status, 403);
});

test("signing out ends the session", async () => {
  const who = await addPerson(env, "helper");
  await post(env, who, "/signout");
  assert.equal((await get(env, who, "/")).headers.get("location"), "/signin");
});

test("too many tries: refused, and without the counter too", async () => {
  env.SIGNIN_LIMIT = { limit: async () => ({ success: false }) };
  assert.equal((await call(env, "/auth/signin/options", { method: "POST", json: {} })).status, 429);
  delete env.SIGNIN_LIMIT;
  assert.equal((await call(env, "/auth/signin/options", { method: "POST", json: {} })).status, 429);
});
