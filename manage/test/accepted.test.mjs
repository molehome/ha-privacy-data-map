// Reviews from GitHub that count: shown until seen or closed, and closed without ever withdrawing one.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { addPerson, addReview, insert, makeEnv } from "./fakes.mjs";
import { call, get, post } from "./client.mjs";
import { claimApproved, report } from "../worker/publish.js";
import { syncReview } from "../worker/queue.js";

let env, ed;
beforeEach(async () => { env = makeEnv({ medals: { thing: { medal: "silver" } } }); ed = await addPerson(env, "editor", "Ed"); console.warn = () => {}; });
const YES = JSON.stringify({ recipients: "yes", regions: "yes", "retention.0": "yes" });
const fromGithub = (more) => addReview(env, { source: "github", ref: "github:#19", answers: YES, ...more });
const home = async (who = ed) => (await (await get(env, who, "/")).text());
const publishing = () => insert(env, "settings", { key: "ran_publish", value: String(Date.now()) });
const actions = () => env.DB.raw.prepare("SELECT action FROM decisions WHERE kind = 'accepted' ORDER BY at, rowid").all().map((r) => r.action);
const hook = (issue, action = "closed") => {
  const body = JSON.stringify({ action, repository: { full_name: "molehome/ha-privacy-data-map" }, issue: { number: 19, title: "Review", state: "closed", state_reason: "completed", updated_at: new Date().toISOString(), labels: [{ name: "kb-review" }], user: { id: 7, login: "rita", type: "User" }, ...issue } });
  return call(env, "/hooks/github", { method: "POST", origin: null, body, headers: { "x-github-event": "issues", "x-hub-signature-256": `sha256=${createHmac("sha256", env.WEBHOOK_SECRET).update(body).digest("hex")}` } });
};
const reported = (body) => report(new Request("https://x/", { method: "POST", body: JSON.stringify(body) }), env);

test("one that counts is shown with its medal and a link, and isn't work to decide", async () => {
  fromGithub();
  const html = await home();
  assert.match(html, /1 review accepted on GitHub/);
  assert.match(html, /2 points\. The entry is Silver now/);
  assert.match(html, /issues\/19"/);
  assert.match(html, /Nothing needs a decision/);
  assert.ok(!html.includes('value="close"'), "no button while nothing would answer it");
  assert.match(html, /Close as completed/);
});

test("disputes, held ones and reviews by email aren't in it", async () => {
  addReview(env, { answers: YES });
  fromGithub({ ref: "github:#20", answers: JSON.stringify({ recipients: "no" }) });
  fromGithub({ ref: "github:#21", status: "held", held_reason: "burst" });
  await syncReview(env, fromGithub({ ref: "github:#22", comment: "Look at section 3" }));
  assert.ok(!(await home()).includes("accepted on GitHub</h2>"));
});

test("seen: it goes, and comes back if the review changes", async () => {
  const id = fromGithub();
  assert.equal((await post(env, ed, `/accepted/${id}`, { do: "seen" })).status, 303);
  assert.ok(!(await home()).includes("accepted on GitHub</h2>"));
  assert.equal((await post(env, ed, `/accepted/${id}`, { do: "seen" })).status, 409);
  env.DB.raw.prepare("UPDATE reviews SET confirmed_at = ? WHERE id = ?").run(Date.now() + 1000, id);
  assert.match(await home(), /1 review accepted on GitHub/);
});

test("a helper sees it without buttons", async () => {
  fromGithub();
  const html = await home(await addPerson(env, "helper", "Hal"));
  assert.match(html, /1 review accepted on GitHub/);
  assert.ok(!html.includes('action="/accepted/'));
});

test("closed on GitHub: it goes by itself", async () => {
  fromGithub();
  assert.equal((await hook({ number: 18 })).status, 202);
  assert.match(await home(), /accepted on GitHub<\/h2>/, "another issue");
  await hook({});
  assert.ok(!(await home()).includes("accepted on GitHub</h2>"));
  assert.deepEqual(actions(), ["closed"]);
});

test("closed from here: asked once, handed over, and gone when GitHub says so", async () => {
  const id = fromGithub();
  assert.equal((await post(env, ed, `/accepted/${id}`, { do: "close" })).status, 409, "not before publishing runs");
  publishing();
  assert.match(await home(), /value="close"/);
  assert.equal((await post(env, ed, `/accepted/${id}`, { do: "close" })).status, 303);
  assert.equal((await post(env, ed, `/accepted/${id}`, { do: "close" })).status, 409, "once");
  assert.match(await home(), /Closes at the next run/);
  const work = await claimApproved(env);
  assert.deepEqual(work.decisions, [{ id, kind: "accepted", action: "close", key: "thing", reply: "", issue: 19 }]);
  assert.deepEqual(await reported({ lease: work.lease, results: [{ id, ok: false, retry: true }] }), { [id]: "approved" });
  assert.equal((await claimApproved(env)).decisions.length, 1, "asked again");
  assert.deepEqual(await reported({ lease: work.lease, results: [{ id, ok: true }] }), { [id]: "done" });
  assert.ok(!(await home()).includes("accepted on GitHub</h2>"));
  assert.equal((await claimApproved(env)).decisions.length, 0);
  assert.equal(env.DB.raw.prepare("SELECT status s FROM reviews").get().s, "confirmed", "and it still counts");
});

test("GitHub says no: it says so, and the button is back", async () => {
  const id = fromGithub();
  publishing();
  await post(env, ed, `/accepted/${id}`, { do: "close" });
  const work = await claimApproved(env);
  await reported({ lease: work.lease, results: [{ id, ok: false, problem: "That issue isn't about the knowledge base" }] });
  const html = await home();
  assert.ok(html.includes("GitHub couldn’t close it") && html.includes('value="close"'));
});

test("a review file has no issue to close", async () => {
  const id = fromGithub({ ref: "github:reviews/thing/main/rita.yaml" });
  publishing();
  const html = await home();
  assert.match(html, /review file by rita/);
  assert.ok(!html.includes('value="close"'));
  assert.equal((await post(env, ed, `/accepted/${id}`, { do: "close" })).status, 409);
});
