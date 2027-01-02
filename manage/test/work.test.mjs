// The queue, deciding, publishing. Everything here is invented.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { addPerson, addReview, DATA, DAY, finger, HASH, insert, makeEnv, uuid } from "./fakes.mjs";
import { get, post } from "./client.mjs";
import { claim, expireLeases, intake, reconcile, syncReview } from "../worker/queue.js";
import { forgetData } from "../worker/util.js";
import { claimApproved, report, STANDARD } from "../worker/publish.js";
import { intake as siteIntake, nightly } from "../worker/index.js";

const NEW = "bbbbbbbbbbbbbbbb";
let env, owner, ed, eve, hal;
beforeEach(async () => {
  env = makeEnv();
  console.warn = () => {};
  owner = await addPerson(env, "owner", "Olive"); ed = await addPerson(env, "editor", "Ed"); eve = await addPerson(env, "editor", "Eve"); hal = await addPerson(env, "helper", "Hal");
});
const rows = (sql, ...a) => env.DB.raw.prepare(sql).all(...a).map((r) => ({ ...r }));
const one = (sql, ...a) => rows(sql, ...a)[0];
const itemOf = (ref, source = "review") => one("SELECT * FROM work_items WHERE ref = ? AND source = ?", ref, source);
const queue = async (more) => { const id = addReview(env, more); await syncReview(env, id); return { review: id, item: itemOf(id) || itemOf(id, "servers") }; };
const written = (review) => one("SELECT written_at AS w FROM dispute_analysis WHERE review_id = ?", review)?.w ?? 0;
const decide = (who, item, action, more = {}) => post(env, who, `/items/${item.id}/decide`, { version: item.version, written: 0, action, reason: "Because the policy says so", ...more });
const WORDING = { "w:recipients:statement": "Its hosting company." };
const text = async (res) => (await res.text()).replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");
const publishReport = (body) => report(new Request("https://x/", { method: "POST", body: JSON.stringify(body) }), env);
const live = (hash) => { env.live = Object.fromEntries(Object.keys(DATA.entries).map((k) => [k, { hash: k === "thing" ? hash : HASH }])); };

test("the same review never makes two items, however often it is announced", async () => {
  const id = addReview(env);
  await Promise.all(Array.from({ length: 8 }, () => siteIntake.fetch(new Request("https://manage.internal/intake", { method: "POST", body: JSON.stringify({ review: id }) }), env, { waitUntil: (p) => p })));
  await new Promise((r) => setTimeout(r, 30));
  await nightly(env);
  await nightly(env);
  assert.equal(rows("SELECT 1 FROM work_items").length, 1);
});

test("what kind of item each review becomes", async () => {
  const yes = JSON.stringify({ recipients: "yes", regions: "yes", "retention.0": "yes" });
  assert.equal((await queue({})).item.kind, "dispute");
  assert.equal((await queue({ answers: yes, status: "held", held_reason: "quick" })).item.kind, "held");
  assert.equal((await queue({ answers: yes, comment: "A thought" })).item.kind, "comment");
  assert.equal((await queue({ answers: yes })).item, undefined);
  const servers = JSON.stringify({ verdict: "doesnt_fit", version: HASH, note: "" });
  assert.equal((await queue({ answers: yes, status: "held", held_reason: "servers", servers })).item.kind, "servers");
  const both = await queue({ servers });
  assert.deepEqual(rows("SELECT kind FROM work_items WHERE ref = ? ORDER BY kind", both.review).map((r) => r.kind), ["dispute", "servers"]);
});

test("an edited review comes back, an old message doesn't, and a withdrawn one leaves", async () => {
  const { review, item } = await queue({});
  assert.equal((await decide(ed, item, "accept", WORDING)).status, 303);
  env.DB.raw.prepare("UPDATE reviews SET confirmed_at = confirmed_at + 1000").run();
  await syncReview(env, review);
  assert.equal(itemOf(review).state, "new");
  assert.equal(one("SELECT accepted_at a FROM dispute_analysis").a, null, "wording accepted for the old one no longer stands");
  assert.equal(await intake(env, { kind: "dispute", source: "review", ref: review, version: 5, domain: "thing" }), false);
  env.DB.raw.exec("DELETE FROM reviews");
  await reconcile(env);
  assert.equal(itemOf(review).state, "done");
});

test("nightly finds what nobody announced: requests, links, reviews", async () => {
  addReview(env);
  insert(env, "requests", { domain: "gadget", count: 2, first_at: 1, last_at: 2 });
  insert(env, "requests", { domain: "thing", count: 2, first_at: 1, last_at: 2 });
  insert(env, "policy_submissions", { domain: "gizmo", url: "https://gizmo.com/privacy", created_at: 5 });
  await reconcile(env);
  assert.deepEqual(rows("SELECT source, domain FROM work_items ORDER BY source"), [{ source: "link", domain: "gizmo" }, { source: "request", domain: "gadget" }, { source: "review", domain: "thing" }]);
});

test("claiming: one person at a time, for a day, and it can be passed on", async () => {
  const { item } = await queue({});
  const got = await Promise.all([claim(env, ed, item.id), claim(env, eve, item.id)]);
  assert.equal(got.filter(Boolean).length, 1);
  const [has, not] = got[0] ? [ed, eve] : [eve, ed];
  assert.equal((await decide(not, item, "accept", WORDING)).status, 409);
  await post(env, not, `/items/${item.id}/pass`);
  assert.equal(itemOf(item.ref).claimed_by, has.id, "only they can pass it on");
  await post(env, has, `/items/${item.id}/pass`);
  assert.equal((await decide(not, item, "accept", WORDING)).status, 303);
});

test("a claim runs out", async () => {
  const { item } = await queue({});
  await claim(env, ed, item.id, Date.now() - 2 * DAY);
  await expireLeases(env);
  assert.equal(itemOf(item.ref).claimed_by, null);
});

test("accept, publish, count: a dispute from start to finish, without Claude", async () => {
  const { review, item } = await queue({});
  assert.equal((await decide(ed, item, "accept", WORDING)).status, 303);
  assert.equal(itemOf(review).state, "approved");
  const { lease, decisions } = await claimApproved(env);
  assert.deepEqual(decisions, [{ id: item.id, kind: "dispute", action: "accept", key: "thing", reply: "", says: null, wording: { recipients: { statement: "Its hosting company." } }, entry_hash: HASH, evidence: {}, issue: null }]);
  assert.equal((await claimApproved(env)).decisions.length, 0, "handed out once");
  live(HASH);
  assert.equal((await publishReport({ lease, results: [{ id: item.id, ok: true, new_hash: NEW }] }))[item.id], "approved", "not until the live site shows it");
  const again = await claimApproved(env);
  live(NEW);
  assert.equal((await publishReport({ lease, results: [{ id: item.id, ok: true, new_hash: NEW }] }))[item.id], "unknown", "an old run can't report");
  assert.equal((await publishReport({ lease: again.lease, results: [{ id: item.id, ok: true, new_hash: NEW }] }))[item.id], "done");
  assert.deepEqual(one("SELECT entry_hash, status, answers FROM reviews"), { entry_hash: NEW, status: "confirmed", answers: JSON.stringify({ recipients: "fixed", regions: "yes", "retention.0": "yes" }) });
  assert.equal(rows("SELECT 1 FROM dispute_analysis").length, 0);
  await syncReview(env, review);
  assert.equal(itemOf(review).state, "done");
});

test("the analysis scripts/disputes.py expects is what a person's decision leaves", async () => {
  const { review, item } = await queue({});
  await decide(ed, item, "accept", WORDING);
  const a = one("SELECT * FROM dispute_analysis WHERE review_id = ?", review);
  assert.deepEqual(JSON.parse(a.wording), { recipients: { statement: "Its hosting company." } });
  assert.equal(a.entry_hash, HASH);
  assert.equal(a.review_at, item.version);
});

test("nothing is accepted without a change, with an empty box, too long, or with no reason", async () => {
  const { item } = await queue({});
  assert.match(await text(await decide(ed, item, "accept", { "w:recipients:statement": "Nobody else." })), /same as now/);
  assert.match(await text(await decide(ed, item, "accept", { "w:recipients:statement": " " })), /empty/);
  assert.match(await text(await decide(ed, item, "accept", { "w:recipients:statement": "x".repeat(401) })), /longer/);
  assert.match(await text(await decide(ed, item, "accept", { ...WORDING, reason: " " })), /Say why/);
  assert.equal(itemOf(item.ref).state, "new");
  assert.equal(rows("SELECT 1 FROM decisions WHERE action = 'accept'").length, 0);
});

test("the entry on the website has to be the one we have", async () => {
  const { item } = await queue({});
  live(NEW);
  assert.equal((await decide(ed, item, "accept", WORDING)).status, 409);
  env.SITE = { fetch: async () => { throw new Error("down"); } };
  assert.equal((await decide(ed, item, "accept", WORDING)).status, 409);
});

test("an old tab, a second press and two people at once: one decision", async () => {
  const { item } = await queue({});
  assert.equal((await decide(ed, item, "accept", { ...WORDING, version: item.version - 1 })).status, 409);
  const got = await Promise.all([decide(ed, item, "accept", WORDING), decide(eve, item, "reject"), decide(ed, item, "accept", WORDING)]);
  assert.equal(got.filter((r) => r.status === 303).length, 1);
  assert.equal(rows("SELECT 1 FROM decisions WHERE action IN ('accept', 'reject')").length, 1);
});

test("undo works until it is being published", async () => {
  const { review, item } = await queue({});
  await decide(ed, item, "accept", WORDING);
  await decide(eve, item, "undo");
  assert.equal(itemOf(review).state, "needs_decision");
  assert.equal(one("SELECT accepted_at a FROM dispute_analysis").a, null);
  await decide(ed, item, "accept", { ...WORDING, written: written(review) });
  await claimApproved(env);
  assert.equal((await decide(ed, item, "undo")).status, 409);
});

test("release, dismiss and accepting a held review", async () => {
  const yes = JSON.stringify({ recipients: "yes", regions: "yes", "retention.0": "yes" });
  const held = await queue({ status: "held", held_reason: "burst" });
  await decide(ed, held.item, "release");
  assert.equal(one("SELECT status s FROM reviews WHERE id = ?", held.review).s, "confirmed");
  assert.equal(itemOf(held.review).state, "needs_decision", "it still has to be settled");
  const agree = await queue({ answers: yes, status: "held", held_reason: "quick", comment: "But look at this" });
  await decide(ed, agree.item, "accept");
  assert.equal(one("SELECT status s FROM reviews WHERE id = ?", agree.review).s, "confirmed");
  assert.deepEqual([itemOf(agree.review).kind, itemOf(agree.review).state], ["comment", "new"], "its comment is next");
  await decide(ed, itemOf(agree.review), "dismiss");
  await reconcile(env);
  assert.equal(itemOf(agree.review).state, "done");
});

test("reject deletes the review, and closes a GitHub issue", async () => {
  const mail = await queue({});
  await decide(ed, mail.item, "reject");
  assert.equal(rows("SELECT 1 FROM reviews").length, 0);
  assert.equal(itemOf(mail.review).state, "done");
  const gh = await queue({ source: "github", ref: "github:#12" });
  await decide(ed, gh.item, "reject", { reply: "Thank you for looking." });
  assert.equal(one("SELECT by_maintainer b FROM withdrawn WHERE ref = 'github:#12'").b, 1);
  await reconcile(env);
  const { lease, decisions } = await claimApproved(env);
  assert.deepEqual(decisions, [{ id: gh.item.id, kind: "dispute", action: "reject", key: "thing", reply: "Thank you for looking.", says: "reject", issue: 12 }]);
  assert.equal((await publishReport({ lease, results: [{ id: gh.item.id, ok: true }] }))[gh.item.id], "done");
});

test("our own policy: an editor decides, the owner only when there is none", async () => {
  const own = await queue({ domain: "privacy_data_map" });
  const no = await decide(owner, own.item, "reject", { reason: "A long enough reason to publish." });
  assert.equal(no.status, 403);
  assert.match(await text(no), /an editor decides/);
  assert.match(await text(await decide(ed, own.item, "reject", { reason: "Too short" })), /your reason is published/);
  assert.equal((await decide(ed, own.item, "reject", { reason: "The notice does say this, in section 4." })).status, 303);
  assert.deepEqual(one("SELECT statements, reason FROM own_decisions"), { statements: '["recipients"]', reason: "The notice does say this, in section 4." });
});

test("the owner decides about our own policy without an editor, and a later editor can overrule it", async () => {
  env.DB.raw.exec("UPDATE people SET role = 'helper' WHERE role = 'editor'");
  const own = await queue({ domain: "privacy_data_map" });
  await decide(owner, own.item, "reject", { reason: "The notice does say this, in section 4." });
  const { id } = one("SELECT id FROM decisions WHERE action = 'reject'");
  env.DB.raw.prepare("UPDATE people SET role = 'editor' WHERE id = ?").run(ed.id);
  assert.match(await (await get(env, ed, "/team")).text(), /Overrule/);
  assert.equal((await post(env, owner, `/decisions/${id}/overrule`, { reason: "I would rather keep my own decision." })).status, 403);
  assert.equal((await post(env, ed, `/decisions/${id}/overrule`, { reason: "Section 4 is about something else." })).status, 303);
  assert.equal((await post(env, ed, `/decisions/${id}/overrule`, { reason: "Section 4 is about something else." })).status, 409, "once");
  assert.deepEqual(rows("SELECT reason FROM own_decisions ORDER BY id").map((r) => r.reason), ["The notice does say this, in section 4.", "Overruled by an editor: Section 4 is about something else."]);
  const again = one("SELECT * FROM work_items WHERE kind = 'overruled'");
  assert.equal((await decide(owner, again, "reject")).status, 403);
  assert.equal((await decide(ed, again, "accept", WORDING)).status, 303);
  assert.deepEqual((await claimApproved(env)).decisions[0].wording, { recipients: { statement: "Its hosting company." } });
});

test("an editor who arrives while the owner is deciding: the database refuses", async () => {
  env.DB.raw.exec("UPDATE people SET role = 'helper' WHERE role = 'editor'");
  const own = await queue({ domain: "privacy_data_map" });
  const batch = env.DB.batch;
  env.DB.batch = async (list) => { env.DB.raw.prepare("UPDATE people SET role = 'editor' WHERE id = ?").run(ed.id); return batch(list); };
  assert.equal((await decide(owner, own.item, "reject", { reason: "The notice does say this, in section 4." })).status, 409);
  assert.equal(rows("SELECT 1 FROM reviews").length, 1);
  assert.equal(rows("SELECT 1 FROM own_decisions").length, 0);
});

for (const [name, setup] of [
  ["your own review, by email", (r) => insert(env, "person_identities", { person_id: ed.id, hash: r.hash, kind: "email" })],
  ["a company you work for, by name", () => insert(env, "person_conflicts", { person_id: ed.id, company: "thing LTD", added_at: 1 })],
  ["a company you work for, by integration", () => insert(env, "person_conflicts", { person_id: ed.id, company: "thing", added_at: 1 })],
]) {
  test(`nobody decides, claims or recommends on ${name}`, async () => {
    const hash = finger("email:ed@example.com");
    const { item } = await queue({ reviewer_hash: hash, domain: "thing@gb" });
    setup({ hash });
    assert.equal((await decide(ed, item, "accept", WORDING)).status, 403);
    assert.equal((await post(env, ed, `/items/${item.id}/recommend`, { recommend: "accept", reason: "Mine", ...WORDING })).status, 403);
    assert.ok(!(await (await get(env, ed, `/?item=${item.id}`)).text()).includes("Claim it"));
    await post(env, ed, `/items/${item.id}/claim`);
    assert.equal(itemOf(item.ref).claimed_by, null, "claiming would keep others away");
    assert.equal((await decide(eve, item, "accept", WORDING)).status, 303);
  });
}

test("working for a company with a similar name isn't a conflict", async () => {
  insert(env, "person_conflicts", { person_id: ed.id, company: "Thin", added_at: 1 });
  const { item } = await queue({});
  assert.equal((await decide(ed, item, "accept", WORDING)).status, 303);
});

test("someone can add a company for themselves, but only the owner takes it off", async () => {
  await post(env, ed, "/account/company", { company: "Thing" });
  await post(env, ed, "/account/company", { company: "Thing", do: "remove" });
  assert.equal(rows("SELECT 1 FROM person_conflicts").length, 1);
  await post(env, owner, `/team/${ed.id}/company`, { company: "Thing", do: "remove" });
  assert.equal(rows("SELECT 1 FROM person_conflicts").length, 0);
});

const servers = { answers: JSON.stringify({ recipients: "yes", regions: "yes", "retention.0": "yes" }), status: "held", held_reason: "servers", servers: JSON.stringify({ verdict: "doesnt_fit", version: HASH, note: "One is elsewhere" }) };
test("“doesn't fit” needs two different people", async () => {
  const { review, item } = await queue(servers);
  await decide(ed, item, "doesnt_fit");
  assert.equal(itemOf(review, "servers").state, "needs_decision");
  assert.equal(one("SELECT status s FROM reviews").s, "confirmed", "the review counts at once");
  await reconcile(env);
  assert.ok(itemOf(review, "servers").first_by === ed.id && itemOf(review, "servers").state === "needs_decision", "and the finding still waits after the nightly check");
  assert.equal((await decide(ed, item, "doesnt_fit")).status, 403, "the same person again");
  assert.equal((await decide(hal, item, "doesnt_fit")).status, 403, "a helper");
  assert.match(await (await get(env, eve, `/?item=${item.id}`)).text(), /<strong>Ed<\/strong> says it doesn’t fit/);
  await decide(eve, item, "doesnt_fit");
  assert.equal(itemOf(review, "servers").state, "done");
  assert.equal(JSON.parse(itemOf(review, "servers").result).verdict, "doesnt_fit");
  assert.equal(one("SELECT status s FROM reviews").s, "confirmed", "the review counts");
});

test("“doesn't fit” from one person in two tabs at once is still one person", async () => {
  const { review, item } = await queue(servers);
  await Promise.all([decide(ed, item, "doesnt_fit"), decide(ed, item, "doesnt_fit"), decide(ed, item, "doesnt_fit")]);
  assert.equal(itemOf(review, "servers").state, "needs_decision");
  assert.equal(one("SELECT COUNT(*) n FROM decisions WHERE action = 'doesnt_fit_first'").n, 1);
});

test("the second person can disagree, alone", async () => {
  const { review, item } = await queue(servers);
  await decide(ed, item, "doesnt_fit");
  await decide(eve, item, "cant_tell");
  assert.equal(JSON.parse(itemOf(review, "servers").result).verdict, "cant_tell");
});

test("a helper recommends, with wording, and an editor sees it in the boxes", async () => {
  const { item } = await queue({});
  assert.equal((await post(env, hal, `/items/${item.id}/recommend`, { recommend: "accept", reason: "Section 3 says hosting", ...WORDING })).status, 303);
  assert.equal((await post(env, hal, `/items/${item.id}/recommend`, { recommend: "explode", reason: "x y z" })).status, 400);
  assert.equal(itemOf(item.ref).state, "new", "nothing decided");
  const html = await (await get(env, ed, `/?item=${item.id}`)).text();
  assert.match(html, />Its hosting company\.<\/textarea>/);
  assert.match(html, /recommends <strong>Accept/);
});

test("the history can't be changed", async () => {
  const { item } = await queue({});
  await decide(ed, item, "accept", WORDING);
  assert.throws(() => env.DB.raw.exec("UPDATE decisions SET reason = 'x'"), /append-only/);
  assert.throws(() => env.DB.raw.exec("DELETE FROM decisions"), /append-only/);
  const d = one("SELECT person_id, reason, at FROM decisions WHERE action = 'accept'");
  assert.ok(d.person_id === ed.id && d.reason && d.at);
});

test("publishing that stops half-way: again, three times, then a person", async () => {
  const { review, item } = await queue({});
  await decide(ed, item, "accept", WORDING);
  for (let i = 1; i <= 3; i += 1) {
    assert.equal((await claimApproved(env)).decisions.length, 1, `try ${i}`);
    await expireLeases(env, Date.now() + DAY);
  }
  assert.equal(itemOf(review).state, "failed");
  assert.match(itemOf(review).problem, /three tries/);
  assert.equal((await claimApproved(env)).decisions.length, 0);
  assert.equal((await decide(eve, itemOf(review), "accept", { ...WORDING, written: written(review) })).status, 303, "a person can start it again");
});

test("a problem that trying again won't fix goes back, with nothing accepted", async () => {
  const { review, item } = await queue({});
  await decide(ed, item, "accept", WORDING);
  const { lease } = await claimApproved(env);
  await publishReport({ lease, results: [{ id: item.id, ok: false, problem: "<b>Two reviews word this differently</b>" }] });
  assert.equal(itemOf(review).state, "needs_decision");
  assert.equal(one("SELECT accepted_at a FROM dispute_analysis").a, null);
  assert.match(await (await get(env, ed, `/?item=${item.id}`)).text(), /&lt;b&gt;Two reviews/);
});

test("changed after it was accepted: not published", async () => {
  const { review, item } = await queue({});
  await decide(ed, item, "accept", WORDING);
  env.DB.raw.exec("UPDATE reviews SET confirmed_at = confirmed_at + 5");
  assert.equal((await claimApproved(env)).decisions.length, 0);
  assert.equal(itemOf(review).state, "needs_decision");
});

test("the same person already reviewed the new version: the older review goes", async () => {
  const hash = finger("email:twice@example.com");
  const { review, item } = await queue({ reviewer_hash: hash });
  addReview(env, { reviewer_hash: hash, entry_hash: NEW, answers: '{"recipients":"yes"}' });
  await decide(ed, item, "accept", WORDING);
  const { lease } = await claimApproved(env);
  live(NEW);
  await publishReport({ lease, results: [{ id: item.id, ok: true, new_hash: NEW }] });
  assert.equal(rows("SELECT 1 FROM reviews WHERE id = ?", review).length, 0);
  assert.equal(rows("SELECT 1 FROM reviews").length, 1);
  assert.equal(itemOf(review).state, "done");
});

test("a new entry, filled in by a person", async () => {
  await intake(env, { kind: "new_entry", source: "request", ref: "gadget", version: 1, domain: "gadget" });
  const item = itemOf("gadget", "request");
  assert.equal((await post(env, hal, `/items/${item.id}/policy`, { url: "http://gadget.com" })).status, 400);
  assert.equal((await post(env, hal, `/items/${item.id}/policy`, { url: "https://gadget.com/privacy" })).status, 303);
  const silent = "Not stated in the policy.";
  const form = { "d:policy.url": "https://gadget.com/privacy", "d:policy.title": "Privacy", "d:policy.version": "2026", "d:vendor": "Gadget Ltd", "d:about": "Lights.", "d:about_source": "https://gadget.com/docs", "d:scope": "global",
    "d:controllers.0.name": "Gadget Ltd", "d:controllers.0.country": "GB", "d:controllers.0.role": "controller", "d:controllers.0.from": "We are Gadget", "d:retention.0.data": "Account", "d:retention.0.period": silent };
  for (const f of ["stated_data", "recipients", "regions", "transfers", "answers.purposes", "answers.requests"]) form[`d:${f}`] = silent;
  for (const q of DATA.questions.filter((x) => x.kind === "standard")) { form[`d:${q.field}`] = silent; form[`d:${q.field}.answer`] = "not_stated"; }
  const bad = await decide(ed, item, "accept", { ...form, "d:answers.sold.answer": "no" });
  assert.match(await text(bad), /answers\.sold/);
  assert.equal((await decide(ed, item, "accept", form)).status, 303);
  const { decisions } = await claimApproved(env);
  assert.equal(decisions[0].draft.controllers[0].name, "Gadget Ltd");
  assert.deepEqual(decisions[0].draft.evidence, { "controllers.0": { from: "We are Gadget" } });
});

test("no email address or reviewer's words are copied into our tables", async () => {
  const { item } = await queue({ comment: "My private remark", quotes: '{"recipients":"Pasted words"}' });
  await decide(ed, item, "accept", WORDING);
  const all = JSON.stringify(["work_items", "decisions", "recommendations", "people", "settings"].map((t) => rows(`SELECT * FROM ${t}`)));
  assert.ok(!all.includes("My private remark") && !all.includes("Pasted words") && !all.includes("@"));
});

test("the schema only adds: no table or column of the site's is touched", () => {
  const sql = readFileSync(new URL("../schema.sql", import.meta.url), "utf8").replace(/--.*$/gm, "");
  const site = [...readFileSync(new URL("../../site/schema.sql", import.meta.url), "utf8").matchAll(/CREATE TABLE IF NOT EXISTS (\w+)/g)].map((m) => m[1]);
  const ours = [...sql.matchAll(/CREATE TABLE IF NOT EXISTS (\w+)/g)].map((m) => m[1]);
  assert.deepEqual(ours.filter((t) => site.includes(t)), []);
  assert.ok(!/\b(DROP|ALTER)\b/i.test(sql));
  env.DB.raw.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8")); // can be run again
});

// ---------------------------------------------------------------- a link for an entry that exists
const LINK = "https://thing-privacy.com/new-policy";
const sendLink = async (url = LINK, domain = "thing") => { insert(env, "policy_submissions", { domain, url, created_at: 5 }); await reconcile(env); return one("SELECT * FROM work_items WHERE source = 'link'"); };
const CHANGE = { policy: "thing", policy_version: HASH, from_url: LINK, from_title: "New policy", "w:recipients:statement": "Its hosting company.", "w:regions:statement": "In the EU.", "w:retention.0:data": "Account", "w:retention.0:period": "Two years", "e:recipients:from": "We share data with" };

test("a link that an entry was made from isn't work, in any region, and leaves the queue if it is there", async () => {
  const url = DATA.entries.thing.policies[0].url;
  assert.equal(await sendLink(`${url}/`), undefined);
  insert(env, "work_items", { id: uuid(), kind: "new_entry", source: "link", ref: `thing|${Buffer.from(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${url}/`))).toString("hex").slice(0, 16)}`, version: 5, domain: "thing", state: "new", created_at: 1, updated_at: 1, payload: JSON.stringify({ url }) });
  await reconcile(env);
  assert.equal(one("SELECT state FROM work_items").state, "done");
  env.DB.raw.exec("DELETE FROM work_items");
  assert.equal((await sendLink()).state, "new", "another page is work");
});

test("single statements are changed from a link, and only what differs is published", async () => {
  const item = await sendLink();
  const page = await text(await get(env, ed, `/?item=${item.id}`));
  assert.match(page, /Link for an entry we have/);
  assert.match(page, /Publish the changes/);
  for (const [change, problem] of [[{ "w:recipients:statement": "Nobody else." }, /same as now/], [{ "e:recipients:from": "" }, /first words of the passage for: Who else/], [{ "e:recipients:from": "one two three four five six seven eight nine" }, /eight words/],
    [{ from_title: "" }, /title of the new policy/], [{ from_url: "https://evil.example/" }, /which page/], [{ policy: "other" }, /which policy/], [{ policy_version: NEW }, /changed since/]]) assert.match(await text(await decide(ed, item, "accept", { ...CHANGE, ...change })), problem);
  assert.equal((await decide(hal, item, "accept", CHANGE)).status, 403);
  assert.equal((await decide(ed, item, "accept", CHANGE)).status, 303);
  const { lease, decisions } = await claimApproved(env);
  assert.deepEqual(decisions[0], { id: item.id, kind: "new_entry", action: "accept", key: "thing", reply: "", says: null, wording: { recipients: { statement: "Its hosting company." } }, entry_hash: HASH, source: { url: LINK, title: "New policy", version: "No date given" }, evidence: { recipients: { from: "We share data with" } }, issue: null });
  live(NEW);
  await publishReport({ lease, results: [{ id: item.id, ok: true, new_hash: NEW }] });
  assert.equal(one("SELECT state FROM work_items").state, "done");
});

test("the link can be about another region than the one it was sent for", async () => {
  const item = await sendLink();
  assert.match(await text(await get(env, ed, `/?item=${item.id}&policy=thing@gb`)), /Change our entry/);
  assert.equal((await decide(ed, item, "accept", { ...CHANGE, policy: "thing@gb" })).status, 303);
  const { lease, decisions } = await claimApproved(env);
  assert.equal(decisions[0].key, "thing@gb");
  env.live = Object.fromEntries(Object.keys(DATA.entries).map((k) => [k, { hash: k === "thing@gb" ? NEW : HASH }]));
  await publishReport({ lease, results: [{ id: item.id, ok: true, new_hash: NEW }] });
  assert.equal(one("SELECT state FROM work_items").state, "done");
});

test("a helper's changes are in the boxes for an editor", async () => {
  const item = await sendLink();
  assert.equal((await post(env, hal, `/items/${item.id}/recommend`, { ...CHANGE, recommend: "accept", reason: "Read it" })).status, 303);
  const html = await (await get(env, ed, `/?item=${item.id}`)).text();
  assert.match(html, /Its hosting company\./);
  assert.match(html, /value="We share data with"/);
});

// ---------------------------------------------------------------- what someone on GitHub is told
test("the page says the same words that are posted", () => {
  const script = readFileSync(new URL("../../.github/scripts/publish_decisions.py", import.meta.url), "utf8");
  const block = /^STANDARD = \{\n([\s\S]*?)^\}/m.exec(script)[1];
  assert.deepEqual(Object.fromEntries([...block.matchAll(/"(\w+)":\s*("(?:[^"\\]|\\.)*")/g)].map((m) => [m[1], JSON.parse(m[2])])), STANDARD);
  for (const [key, words] of Object.entries(STANDARD)) {
    assert.ok(words.startsWith("Thank you for "), key);
    assert.equal(words.includes("Here is why: {why}"), key.startsWith("reject"), key);
  }
});

const YES = JSON.stringify({ recipients: "yes", regions: "yes", "retention.0": "yes" });
test("for each button: what the sender gets on GitHub, or nothing", async () => {
  const lines = async (item) => { const html = await (await get(env, ed, `/?item=${item.id}`)).text(); return Object.fromEntries([...(/<div class="told">([\s\S]*?)<\/div>/.exec(html)?.[1] || "").matchAll(/<li><strong>([^<]*):<\/strong> ([\s\S]*?)<\/li>/g)].map((m) => [m[1], m[2].replace(/<[^>]*>/g, "").replaceAll("&#39;", "'")])); };
  const gets = (key, then) => `${then}, and they get:${STANDARD[key].replace("{why}", "(what you write above)")}`;
  const [shut, done] = ["The issue is closed as not planned", "The issue is closed as completed"];
  assert.deepEqual(await lines((await queue({ source: "github", ref: "github:#5", status: "held", held_reason: "quick" })).item), { Accept: gets("accept", done), Release: "nothing is posted.", Reject: gets("reject", shut) });
  assert.deepEqual(await lines((await queue({ source: "github", ref: "github:#6", status: "held", held_reason: "quick", answers: YES })).item), { Accept: "nothing is posted.", Reject: gets("reject_held", shut) });
  assert.deepEqual(await lines((await queue({})).item), {}, "sent by email: GitHub has no part in it");
  await intake(env, { kind: "new_entry", source: "issue", ref: "7", version: 1, domain: "gadget", payload: { issue: 7, title: "x" } });
  assert.deepEqual(await lines(itemOf("7", "issue")), { "Publish this entry": gets("new_entry", done), "No entry": gets("reject_entry", shut) });
  await intake(env, { kind: "new_entry", source: "issue", ref: "9", version: 1, domain: "thing", payload: { issue: 9, title: "x", url: "https://x.com/p" } });
  assert.equal((await lines(itemOf("9", "issue")))["Nothing to change"], gets("reject_link", shut));
  await intake(env, { kind: "first_pr", source: "pull", ref: "8", version: 1, domain: "thing", payload: { pr: 8, title: "x", login: "rita", head: "c".repeat(40), files: [] } });
  assert.deepEqual(await lines(itemOf("8", "pull")), { Approve: gets("approve_pull", "It’s ready to merge"), "Close it": gets("reject_pull", "The pull request is closed") });
});

test("nobody on GitHub gets a no without a reason", async () => {
  const { item } = await queue({ source: "github", ref: "github:#5" });
  assert.match(await text(await decide(ed, item, "reject")), /Nobody gets a no without a reason/);
  assert.equal(rows("SELECT 1 FROM reviews").length, 1, "nothing was deleted");
  assert.equal((await decide(ed, item, "reject", { reply: "The policy means its website here." })).status, 303);
  const [d] = (await claimApproved(env)).decisions;
  assert.deepEqual([d.says, d.reply, d.issue], ["reject", "The policy means its website here.", 5]);
  const mail = await queue({});
  assert.equal((await decide(ed, mail.item, "reject")).status, 303, "we can't write to someone who reviewed by email");
});

// ---------------------------------------------------------------- where on the page a correction is
test("a dispute can say where on the page it is, and has to when we said nothing until now", async () => {
  env.data = structuredClone(DATA);
  env.data.entries.thing.statements[1].current = { statement: "Not stated in the policy." };
  forgetData();
  try {
    const { item } = await queue({ answers: JSON.stringify({ recipients: "no", regions: "no", "retention.0": "yes" }) });
    const now = { "w:recipients:statement": "Its hosting company.", "w:regions:statement": "In Canada." };
    assert.match(await text(await decide(ed, item, "accept", now)), /first words of the passage for: Where it is kept\./);
    assert.match(await text(await decide(ed, item, "accept", { ...now, "e:regions:from": "a b c d e f g h i" })), /eight words/);
    const placed = { ...now, "e:regions:from": "We store data in", "e:regions:section": "Storage" };
    assert.equal((await post(env, hal, `/items/${item.id}/recommend`, { ...placed, recommend: "accept", reason: "Read it" })).status, 303);
    assert.match(await (await get(env, ed, `/?item=${item.id}`)).text(), /value="We store data in"/);
    assert.equal((await decide(ed, item, "accept", placed)).status, 303);
    assert.deepEqual((await claimApproved(env)).decisions[0].evidence, { regions: { section: "Storage", from: "We store data in" } }, "the place we have for the other one stays");
  } finally { env.data = DATA; forgetData(); }
});

test("the place is filled in from the analysis, if its words are on the page we cite", async () => {
  const { review, item } = await queue({});
  const s = { id: "recipients", label: "Who", reviewer: "x", quote_found: "none", policy: "we share your data with our hosting company and with nobody else at all", policy_url: DATA.entries.thing.policies[0].url, view: "reviewer_right", sure: "high", reason: "x", against: "x", current: { statement: "Nobody else." }, proposed: { statement: "Its hosting company." } };
  const save = (statement) => env.DB.raw.prepare("INSERT OR REPLACE INTO dispute_analysis (review_id, review_at, entry_hash, analysis, written_at) VALUES (?, ?, ?, ?, 1)").run(review, item.version, HASH, JSON.stringify({ summary: "x", statements: [statement] }));
  const page = async () => (await get(env, ed, `/?item=${item.id}`)).text();
  save(s);
  assert.match(await page(), /value="we share your data with our"[\s\S]*value="and with nobody else at all"/);
  save({ ...s, policy_url: "https://thing-privacy.com/another" });
  assert.ok(!(await page()).includes('value="we share'));
});
