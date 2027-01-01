// What an independent review could do behind the login and beside it on 30 December 2026, before it was fixed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { addPerson, addReview, finger, HASH, insert, makeEnv, QUESTIONS } from "./fakes.mjs";
import { get, post } from "./client.mjs";
import { reconcile, syncReview } from "../worker/queue.js";
import { claimApproved } from "../worker/publish.js";
import { webhook } from "../worker/github.js";
import { pageText, runOne } from "../worker/ai.js";
const one = (env, sql, ...a) => { const r = env.DB.raw.prepare(sql).get(...a); return r && { ...r }; };
const item = (env, ref) => one(env, "SELECT * FROM work_items WHERE ref = ?", ref);
const dec = (env, who, it, action, more = {}) => post(env, who, `/items/${it.id}/decide`, { version: it.version, written: 0, action, reason: "Because the policy says so", ...more });
const W = { "w:recipients:statement": "Its hosting company." };
const setup = async () => { const env = makeEnv(); console.warn = () => {}; return { env, owner: await addPerson(env, "owner", "Olive"), ed: await addPerson(env, "editor", "Ed"), eve: await addPerson(env, "editor", "Eve"), hal: await addPerson(env, "helper", "Hal") }; };
const queue = async (env, more) => { const id = addReview(env, more); await syncReview(env, id); return item(env, id); };
const hook = async (env, body) => {
  const b = JSON.stringify({ repository: { full_name: "molehome/ha-privacy-data-map" }, ...body });
  return webhook(new Request("https://x/", { method: "POST", body: b, headers: { "x-github-event": body.pull_request ? "pull_request" : "issues", "x-hub-signature-256": `sha256=${createHmac("sha256", env.WEBHOOK_SECRET).update(b).digest("hex")}` } }), env);
};
const withFiles = async (files, run) => { const f = globalThis.fetch; globalThis.fetch = async () => (files ? Response.json(files.map((filename) => ({ filename }))) : new Response("", { status: 403 })); try { return await run(); } finally { globalThis.fetch = f; } };
const PR = { number: 7, updated_at: new Date().toISOString(), title: "t", user: { id: 9, login: "bob", type: "User" }, base: { ref: "main" }, head: { sha: "a".repeat(40) } };

for (const how of ["remove", "role"]) test(`what someone approved isn't published after they are gone: ${how}`, async () => {
  const { env, owner, ed, eve } = await setup();
  const [it, other] = [await queue(env), await queue(env, { domain: "thing", reviewer_hash: finger("email:b@example.com") })];
  assert.equal((await dec(env, ed, it, "accept", W)).status, 303);
  assert.equal((await dec(env, eve, other, "accept", W)).status, 303);
  await post(env, owner, `/team/${ed.id}/${how}`, how === "role" ? { role: "helper" } : {});
  assert.deepEqual((await claimApproved(env)).decisions.map((d) => d.id), [other.id], "only the other editor's");
  const now = item(env, it.ref);
  assert.equal(now.state, "needs_decision");
  assert.match(now.problem, /can't decide any more/);
  assert.equal(one(env, "SELECT accepted_at FROM dispute_analysis WHERE review_id = ?", it.ref).accepted_at, null);
  assert.equal((await dec(env, eve, now, "accept", { ...W, written: one(env, "SELECT written_at FROM dispute_analysis WHERE review_id = ?", it.ref).written_at })).status, 303, "someone else can decide");
});
test("becoming the owner takes nothing back", async () => {
  const { env, owner, ed } = await setup(); const it = await queue(env);
  await dec(env, ed, it, "accept", W);
  await post(env, owner, `/team/${ed.id}/role`, { role: "owner" });
  assert.equal((await claimApproved(env)).decisions.length, 1);
});
test("nobody can find out who wrote a review by claiming an address", async () => {
  const { env, hal } = await setup(); const it = await queue(env, { reviewer_hash: finger("email:victim@example.com") });
  assert.equal((await post(env, hal, "/account/identity", { who: "victim@example.com" })).status, 400);
  assert.ok(!(await (await get(env, hal, `/?item=${it.id}`)).text()).includes("You sent this yourself"));
});
test("an editor can't bring back their own dispute about our own policy", async () => {
  const env = makeEnv(); const owner = await addPerson(env, "owner", "O"); const h = finger("email:ed@example.com");
  const it = await queue(env, { domain: "privacy_data_map", reviewer_hash: h });
  assert.equal((await dec(env, owner, it, "reject")).status, 303);
  const [ed, eve] = [await addPerson(env, "editor", "Ed"), await addPerson(env, "editor", "Eve")];
  insert(env, "person_identities", { person_id: ed.id, hash: h, kind: "email" });
  const d = one(env, "SELECT id FROM decisions WHERE action = 'reject'"); const reason = "I think that this dispute was right";
  assert.equal((await post(env, ed, `/decisions/${d.id}/overrule`, { reason })).status, 403);
  assert.equal((await post(env, eve, `/decisions/${d.id}/overrule`, { reason })).status, 303);
  const back = one(env, "SELECT * FROM work_items WHERE source = 'overrule'");
  assert.equal((await dec(env, ed, back, "accept", W)).status, 403, "nor decide it once someone else did");
});
test("a pull request counts for every entry it is about", async () => {
  const { env, owner, ed } = await setup();
  await withFiles(["reviews/other/main/bob.yaml", "reviews/privacy_data_map/main/bob.yaml"], () => hook(env, { action: "opened", pull_request: PR }));
  const it = item(env, "7");
  assert.equal(it.domain, "privacy_data_map");
  assert.equal((await dec(env, owner, it, "approve")).status, 403);
  insert(env, "person_conflicts", { person_id: ed.id, company: "other", added_at: 1 });
  assert.equal((await dec(env, ed, it, "approve")).status, 403, "works for the other one");
});
test("a pull request with unknown files can only be closed", async () => {
  const { env, ed } = await setup();
  await withFiles(null, () => hook(env, { action: "opened", pull_request: PR }));
  assert.equal((await dec(env, ed, item(env, "7"), "approve")).status, 409);
  assert.equal((await dec(env, ed, item(env, "7"), "reject", { reply: "We can't see what it changes." })).status, 303);
});
test("nobody is trusted on a first impression, and trust ends with a bad review", async () => {
  const { env, ed } = await setup(); const hash = finger("github:9");
  const sent = (n) => addReview(env, { source: "github", reviewer_hash: hash, ref: `github:reviews/e${n}/main/bob.yaml`, domain: `e${n}`, answers: JSON.stringify({ recipients: "yes" }) });
  const trust = () => post(env, ed, "/reviewers/trust", { hash, login: "bob", reason: "Careful work" });
  sent(1); sent(2);
  addReview(env, { source: "github", reviewer_hash: hash, ref: "github:reviews/e3/main/bob.yaml", domain: "e3" }); // still disputed
  assert.equal((await trust()).status, 409);
  assert.ok(!(await (await get(env, ed, "/reviewers")).text()).includes("Trust them"));
  sent(4);
  assert.ok((await (await get(env, ed, "/reviewers")).text()).includes("Trust them"));
  assert.equal((await trust()).status, 303);
  insert(env, "settings", { key: "trusted_go_ahead", value: "on" });
  const open = (number) => withFiles(["reviews/thing/main/bob.yaml"], () => hook(env, { action: "opened", pull_request: { ...PR, number } }));
  await open(7);
  assert.equal(item(env, "7").state, "approved");
  await open(8); env.DB.raw.prepare("UPDATE work_items SET state = 'needs_decision' WHERE ref = '8'").run();
  assert.equal((await dec(env, ed, item(env, "8"), "approve_trust")).status, 400, "that button is gone");
  assert.equal((await dec(env, ed, item(env, "8"), "reject", { reply: "The answers don't match the policy." })).status, 303);
  await open(10);
  assert.equal(item(env, "10").state, "new", "we look again");
});
test("a helper can't keep work away from those who decide", async () => {
  const { env, ed, hal } = await setup(); const its = [];
  for (let i = 0; i < 7; i += 1) { its.push(await queue(env, { reviewer_hash: finger(`email:x${i}@example.com`) })); await post(env, hal, `/items/${its[i].id}/claim`); }
  assert.equal(one(env, "SELECT COUNT(*) AS n FROM work_items WHERE claimed_by = ?", hal.id).n, 5);
  const until = item(env, its[0].ref).lease_until;
  await post(env, hal, `/items/${its[0].id}/claim`);
  assert.equal(item(env, its[0].ref).lease_until, until, "a claim can't be made longer");
  assert.equal((await dec(env, ed, its[0], "accept", W)).status, 303);
  await post(env, ed, `/items/${its[1].id}/claim`);
  assert.equal(item(env, its[1].ref).claimed_by, ed.id);
  await post(env, hal, `/items/${its[1].id}/claim`);
  assert.equal(item(env, its[1].ref).claimed_by, ed.id, "not the other way round");
});
test("half of a two-person decision doesn't outlive the role", async () => {
  const { env, owner, ed, eve } = await setup();
  const id = addReview(env, { answers: JSON.stringify({ recipients: "yes" }), servers: JSON.stringify({ verdict: "doesnt_fit", version: HASH, note: "" }) });
  await syncReview(env, id); const it = item(env, id);
  await dec(env, ed, it, "doesnt_fit"); await post(env, owner, `/team/${ed.id}/role`, { role: "helper" });
  await dec(env, eve, it, "doesnt_fit");
  assert.equal(item(env, id).state, "needs_decision");
});
test("editing a closed issue doesn't bring it back", async () => {
  const { env } = await setup();
  const iss = (t, action, state) => ({ action, issue: { number: 5, state, updated_at: new Date(Date.now() + t).toISOString(), title: "x", labels: [{ name: "knowledge-base" }], user: { id: 3, type: "User" }, body: "### Integration domain\n\ngadget" } });
  await hook(env, iss(0, "opened", "open")); await hook(env, iss(2000, "closed", "closed")); await hook(env, iss(4000, "edited", "closed"));
  assert.equal(item(env, "5").state, "done");
});
test("a link for an entry we have costs nothing", async () => {
  const { env } = await setup(); insert(env, "policy_submissions", { domain: "thing", url: "https://evil.com/p", created_at: 5 }); await reconcile(env);
  for (const [k, v] of [["ai_provider", "fake"], ["ai_monthly_limit", "50"]]) insert(env, "settings", { key: k, value: v });
  let n = 0; env.FAKE_AI = async () => { n += 1; return { usage: { in: 10, out: 10 }, text: "{}" }; };
  await runOne(env, async () => "x".repeat(2000));
  assert.equal(n, 0);
});
test("one decision can't be too big to hand over, and many wait for their turn", async () => {
  const { env, ed } = await setup(); insert(env, "requests", { domain: "gadget", count: 1, first_at: 1, last_at: 1 }); await reconcile(env); const it = item(env, "gadget");
  const [long, w8] = ["\u6f22".repeat(400), "\u6f22".repeat(190)];
  const form = { "d:policy.url": "https://a.com/p", "d:policy.title": "t", "d:policy.version": "1", "d:vendor": "v", "d:about": "a", "d:about_source": "https://a.com", "d:scope": "global" };
  for (let i = 0; i < 4; i += 1) for (const p of ["name", "country", "role", "from", "to"]) form[`d:controllers.${i}.${p}`] = w8;
  for (const x of QUESTIONS) { if (["controllers", "retention"].includes(x.field)) continue; form[`d:${x.field}`] = long; form[`d:${x.field}.from`] = w8; form[`d:${x.field}.to`] = w8; if (x.kind === "standard") form[`d:${x.field}.answer`] = "yes"; }
  for (let i = 0; i < 8; i += 1) for (const p of ["data", "period", "from", "to"]) form[`d:retention.${i}.${p}`] = w8;
  assert.equal((await dec(env, ed, it, "accept", form)).status, 400);
  assert.equal(item(env, "gadget").state, "new");
  for (let i = 0; i < 4; i += 1) insert(env, "work_items", { id: `big${i}`, kind: "changed_answer", source: "reread", ref: `r${i}`, version: 1, domain: "thing", state: "approved", created_at: i, updated_at: i, result: JSON.stringify({ action: "accept", wording: { recipients: { statement: "\u6f22".repeat(6000) } }, entry_hash: HASH }) });
  const seen = [];
  for (let run = 0; run < 4; run += 1) {
    const work = await claimApproved(env);
    assert.ok(JSON.stringify(work).replace(/[^\x00-\x7f]/g, "\\u0000").length < 120000);
    seen.push(...work.decisions.map((d) => d.id));
    env.DB.raw.prepare("UPDATE work_items SET state = 'done' WHERE state = 'publishing'").run();
  }
  assert.deepEqual(seen, ["big0", "big1", "big2", "big3"]);
});
test("a hostile page is read in no time, and an ordinary one as before", () => {
  for (const s of ["<!--", "<script ", "<", "<div ", "</script", "<svg><", "<!--<script "]) {
    const at = performance.now();
    pageText(s.repeat((2 * 1024 * 1024) / s.length));
    assert.ok(performance.now() - at < 1500, s);
  }
  assert.equal(pageText('<head><title>x</title></head><h1>Our &amp; policy</h1><!-- <p>no</p> --><p class="a">We   keep<br>data</p><SCRIPT>if (a < b) alert("x")</SCRIPT ><b>5 &lt; 6</b> &#x41;'), "Our & policy\nWe keep\ndata 5 < 6 A");
  assert.equal(pageText("<header>Top</header><p>1 < 2"), "Top\n1 < 2");
  assert.equal(pageText("<script>never closed <p>shown"), "never closed\nshown");
});
