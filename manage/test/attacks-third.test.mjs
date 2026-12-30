// The third review, which tried to get round the fixes for the first two. Each test is one of its attacks.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { Browser, call, get, post } from "./client.mjs";
import { addPerson, addReview, finger, HASH, insert, makeEnv, DATA } from "./fakes.mjs";
import { codeAt } from "../worker/totp.js";
import { syncReview, expireLeases } from "../worker/queue.js";
import { claimApproved, report } from "../worker/publish.js";
import { pageText } from "../worker/ai.js";
let env;
beforeEach(() => { env = makeEnv(); console.warn = () => {}; console.error = () => {}; });
const rows = (s, ...a) => env.DB.raw.prepare(s).all(...a);
const run = (s, ...a) => env.DB.raw.prepare(s).run(...a);
const bytes = (key) => { let [bits, v, out] = [0, 0, []]; for (const c of key) { v = ((v << 5) | "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c)) & 0xfff; bits += 5; if (bits >= 8) { bits -= 8; out.push((v >> bits) & 255); } } return new Uint8Array(out); };
const appCode = (k) => codeAt(bytes(k), Math.floor(Date.now() / 30000));
const link = () => new URL(/https:\S+/.exec(env.sent.at(-1).text)[0]).searchParams.get("t");
const mailed = () => /\n(\d{4} \d{4})\n/.exec(env.sent.at(-1).text)[1];
const join = async (invite) => { const b = new Browser(env); const { key } = (await b.send("/auth/totp/start", { invite })).body; const r = await b.send("/auth/totp/verify", { code: await appCode(key) }); run("UPDATE totp SET last_step = 0"); return { b, key, r }; };
async function member(email = "hal@example.com") { const owner = await addPerson(env, "owner", "Own"); await post(env, owner, "/team/invite", { name: "Hal", email, role: "helper" }); return { owner, ...(await join(link())) }; }

test("1 the owner's session cookie alone can't make the thief a way in", async () => {
  const owner = await addPerson(env, "owner", "Own");
  const thief = { cookie: `__Host-pdm=${owner.token}` };
  const r = await post(env, thief, `/team/${owner.id}/link`, { email: "thief@evil.example" });
  const mails = env.sent.length;
  let took = "no";
  if (mails) { const t = await join(link()); took = JSON.stringify([t.r.status, (await get(env, t.b, "/team")).status, rows("SELECT id FROM passkeys").length]); }
  assert.equal(mails, 0, `link ${r.headers.get("location")}; thief joined, owner page, owner's passkeys left: ${took}`);
});
test("1b nor invite a second owner", async () => {
  const owner = await addPerson(env, "owner", "Own");
  await post(env, { cookie: `__Host-pdm=${owner.token}` }, "/team/invite", { name: "T", email: "thief@evil.example", role: "owner" });
  assert.equal(env.sent.length, 0);
});
test("2 a stranger can't tell from a wrong code whether an address is on the team", async () => {
  await member(); const said = [];
  for (const email of ["hal@example.com", "nobody@example.com"]) { const b = new Browser(env); await b.send("/auth/code/start", { email }); const r = await b.send("/auth/code/verify", { mail: "00000000", code: "000000" }); said.push([r.status, r.body.error]); }
  assert.deepEqual(said[0], said[1]);
});
const setup = async () => { const [owner, ed, eve] = [await addPerson(env, "owner", "O"), await addPerson(env, "editor", "Ed"), await addPerson(env, "editor", "Eve")]; const id = addReview(env); await syncReview(env, id); const it = rows("SELECT * FROM work_items WHERE ref=?", id)[0];
  assert.equal((await post(env, ed, `/items/${it.id}/decide`, { version: it.version, written: 0, action: "accept", reason: "Because it says so", "w:recipients:statement": "Its host." })).status, 303); return { owner, ed, eve, it }; };
for (const how of ["retry", "lease"]) test(`3 approved by someone removed during a failed run isn't published by the next: ${how}`, async () => {
  const { owner, ed } = await setup();
  const w = await claimApproved(env); assert.equal(w.decisions.length, 1);
  await post(env, owner, `/team/${ed.id}/remove`);
  if (how === "retry") await report(new Request("https://x/", { method: "POST", body: JSON.stringify({ lease: w.lease, results: [{ id: w.decisions[0].id, ok: false, retry: true, problem: "checks" }] }) }), env);
  else await expireLeases(env, Date.now() + 3 * 3600000);
  assert.equal((await claimApproved(env, Date.now() + 4 * 3600000)).decisions.length, 0);
});
test("4 a dispute's wording has a largest size too", async () => {
  const ed = await addPerson(env, "editor", "Ed"); const env0 = env.data;
  const big = structuredClone(DATA.entries.thing); big.domain = "thing";
  const n = Number(process.env.FIELDS || 60);
  big.statements = Array.from({ length: n }, (_, i) => ({ id: `s${i}`, label: `S${i}`, source: "https://a.com", current: { statement: "x" } }));
  env.data = { ...env0, entries: { ...env0.entries, thing: big } };
  const { forgetData } = await import("../worker/util.js"); forgetData();
  const id = addReview(env, { answers: JSON.stringify(Object.fromEntries(big.statements.map((s) => [s.id, "no"]))) }); await syncReview(env, id); const it = rows("SELECT * FROM work_items WHERE ref=?", id)[0];
  const form = { version: it.version, written: 0, action: "accept", reason: "Because it says so" }; for (const s of big.statements) form[`w:${s.id}:statement`] = "\u6f22".repeat(400);
  const r = await post(env, ed, `/items/${it.id}/decide`, form); 
  const out = await claimApproved(env); forgetData();
  const size = JSON.stringify(out).replace(/[^\x00-\x7f]/g, "\\u0000").length;
  assert.ok(size < 131072, `${r.status}: ${size} bytes in one variable`);
});
test("8 withoutTags is fast and right", () => {
  for (const s of ["<!-->", "<!---->", "<svg></svg>", "<a", "<svg", "</", "<script></script", "&#", "&#1", "<p>\n ", "\n \u00a0", "<head><title", "</script                    "]) { const at = performance.now(); pageText(s.repeat(2 ** 21 / s.length)); const ms = performance.now() - at; assert.ok(ms < 1500, s); }
  assert.match(pageText("<!-->We sell data.<p>More.<!-- x -->End"), /sell data/);
  assert.match(pageText("<svg-icon></svg-icon>We sell data<svg></svg>"), /sell data/);
  assert.match(pageText("<template-x>We sell data</template-x>"), /sell data/);
});
test("10 custom elements don't hide text", () => { assert.match(pageText("<svg-icon></svg-icon>We sell data<svg></svg>"), /sell data/); });
test("12 control: with a ten-minute-old sign-in the same cookie can't change ways in directly", async () => {
  const o = await addPerson(env, "owner"); const t = { cookie: `__Host-pdm=${o.token}` };
  assert.equal((await call(env, "/auth/totp/start", { method: "POST", json: { email: "thief@evil.example" }, ...t })).status, 403);
});
test("13 the same with our real entry for renault", async () => {
  const { existsSync, readFileSync } = await import("node:fs"); const { forgetData } = await import("../worker/util.js");
  const file = new URL("../dist/data.json", import.meta.url); if (!existsSync(file)) return; // made by build_data.py
  env.data = JSON.parse(readFileSync(file)); forgetData();
  const e = env.data.entries.renault, ed = await addPerson(env, "editor", "Ed");
  const id = addReview(env, { domain: "renault", entry_hash: e.hash, answers: JSON.stringify(Object.fromEntries(e.statements.map((s) => [s.id, "no"]))) }); await syncReview(env, id); const it = rows("SELECT * FROM work_items WHERE ref=?", id)[0];
  const form = { version: it.version, written: 0, action: "accept", reason: "Because it says so", reply: "\u6f22".repeat(1000) };
  for (const s of e.statements) for (const [p, v] of Object.entries(s.current)) form[`w:${s.id}:${p}`] = p === "answer" ? (v === "not_stated" ? "yes" : v) : "\u6f22".repeat(400);
  const r = await post(env, ed, `/items/${it.id}/decide`, form); const out = await claimApproved(env); forgetData();
  const size = JSON.stringify(out).replace(/[^\x00-\x7f]/g, "\\u0000").length;
  assert.ok(size < 131072, `${r.status}: ${size} bytes`);
});
test("an address someone was invited with is kept for them", async () => {
  const { owner, b } = await member();
  await post(env, owner, "/team/invite", { name: "Two", email: "shared@example.com", role: "helper" }); const inv = link();
  const { key } = (await b.send("/auth/totp/start", { email: "shared@example.com" })).body;
  assert.equal((await b.send("/auth/totp/verify", { mail: mailed(), code: await appCode(key) })).status, 409);
  assert.equal((await join(inv)).r.status, 200);
});
test("the Team page offers changes only after checking again", async () => {
  const owner = await addPerson(env, "owner", "Own");
  const page = async (cookie) => (await get(env, { cookie }, "/team")).text();
  assert.ok((await page(owner.cookie)).includes('action="/team/invite"'));
  const plain = await page(`__Host-pdm=${owner.token}`);
  assert.ok(!plain.includes('action="/team/') && plain.includes("/signin?again=/team"));
});
