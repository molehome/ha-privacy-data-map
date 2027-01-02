// Every route, as everybody. And what a page elsewhere, or hostile text, could try.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { addPerson, addReview, insert, makeEnv, ORIGIN, uuid } from "./fakes.mjs";
import { call, get, post } from "./client.mjs";
import { ROUTES } from "../worker/index.js";
import { syncReview } from "../worker/queue.js";

let env;
beforeEach(() => { env = makeEnv(); console.warn = () => {}; console.error = () => {}; });

// Written out by hand, not read from the code: a new route fails here until someone decides who may use it.
//                                 nobody helper editor owner
const TABLE = {
  "GET /signin":                  "yes yes yes yes", "GET /join": "yes yes yes yes", "GET /setup": "yes yes yes yes",
  "POST /auth/code/start":       "yes yes yes yes", "POST /auth/code/verify": "yes yes yes yes", "POST /auth/code/again": "no yes yes yes",
  "POST /auth/totp/start":       "yes yes yes yes", "POST /auth/totp/verify": "yes yes yes yes",
  "POST /account/passkey/remove": "no yes yes yes", "POST /account/app/remove": "no yes yes yes", "POST /account/signout-others": "no yes yes yes",
  "POST /auth/signin/options":    "yes yes yes yes", "POST /auth/signin/verify": "yes yes yes yes",
  "POST /auth/register/options":  "yes yes yes yes", "POST /auth/register/verify": "yes yes yes yes",
  "POST /hooks/github":           "machine", "POST /api/publish/claim": "machine", "POST /api/publish/report": "machine",
  "GET /":                        "no yes yes yes", "GET /kb": "no yes yes yes", "GET /reviewers": "no yes yes yes", "GET /requests": "no yes yes yes",
  "GET /health":                  "no yes yes yes", "GET /team": "no yes yes yes", "GET /account": "no yes yes yes", "POST /signout": "no yes yes yes",
  "POST /items/:id/claim":        "no yes yes yes", "POST /items/:id/pass": "no yes yes yes", "POST /items/:id/note": "no yes yes yes",
  "POST /items/:id/recommend":    "no yes yes yes", "POST /items/:id/suggest": "no yes yes yes", "POST /items/:id/policy": "no yes yes yes", "POST /auth/address/start": "no yes yes yes", "POST /auth/address/verify": "no yes yes yes", "POST /account/identity": "no yes yes yes", "POST /account/company": "no yes yes yes",
  "POST /items/:id/decide":       "no no yes yes", "POST /reviewers/trust": "no no yes yes", "POST /reviewers/untrust": "no no yes yes",
  "POST /accepted/:id":           "no no yes yes",
  "POST /decisions/:id/overrule": "no no yes no",
  "POST /team/invite":            "no no no yes", "POST /team/:id/role": "no no no yes", "POST /team/:id/company": "no no no yes", "POST /team/:id/link": "no no no yes",
  "POST /team/:id/remove":        "no no no yes", "POST /settings": "no no no yes",
};

test("the table covers every route, and no other", () => {
  assert.deepEqual(ROUTES.map((r) => `${r.method} ${r.path}`).sort(), Object.keys(TABLE).sort());
});

const ROLES = ["nobody", "helper", "editor", "owner"];
for (const [route, allowed] of Object.entries(TABLE)) {
  test(`who can use ${route}`, async () => {
    const [method, path] = route.split(" ");
    const real = path.replace(":id", uuid());
    if (allowed === "machine") {
      for (const role of ROLES) {
        const who = role === "nobody" ? null : await addPerson(env, role);
        assert.equal((await call(env, real, { method, cookie: who?.cookie, body: "{}" })).status, 401, `${role} without a signature or token`);
      }
      return;
    }
    for (const [i, answer] of allowed.split(" ").entries()) {
      const who = ROLES[i] === "nobody" ? null : await addPerson(env, ROLES[i]);
      const res = await call(env, real, { method, cookie: who?.cookie, ...(path.startsWith("/auth/") ? { json: { x: 1 } } : method === "POST" ? { form: { x: "1" } } : {}) });
      const text = await res.text();
      const denied = res.status === 401 && /Sign in first|You’ve been signed out/.test(text) && ROLES[i] === "nobody" && (!path.startsWith("/auth/") || answer === "no")
        || res.status === 403 && text.includes("Your role doesn’t allow that") || (res.status === 303 && res.headers.get("location") === "/signin" && path !== "/signout");
      assert.equal(denied, answer === "no", `${ROLES[i]}: ${res.status}`);
      assert.notEqual(res.status, 500, `${ROLES[i]}: ${text.slice(0, 200)}`);
    }
  });
}

// The maintainer, 2 January 2027: what a form says no to is shown on the page it is on, never on a page of its own.
test("a form sent from our pages always gets an answer that the page can show", async () => {
  for (const r of ROUTES.filter((x) => x.method === "POST" && x.body === "form" && !x.machine)) for (const role of ROLES) {
    const who = role === "nobody" ? null : await addPerson(env, role);
    const res = await call(env, r.path.replace(":id", uuid()), { method: "POST", cookie: who?.cookie, form: { x: "1" }, headers: { "x-in-place": "1" } });
    const out = await res.json();
    assert.ok(res.status === 200 ? out.next?.startsWith("/") : out.error?.length > 5, `${r.path} as ${role}: ${res.status} ${JSON.stringify(out)}`);
  }
  // Signing out still clears the cookie.
  const out = await call(env, "/signout", { method: "POST", cookie: (await addPerson(env, "helper")).cookie, form: {}, headers: { "x-in-place": "1" } });
  assert.match(out.headers.getSetCookie().join(), /Max-Age=0/i);
});

test("a decision without a reason says which box it is about, and changes nothing", async () => {
  const id = addReview(env, { answers: JSON.stringify({ recipients: "no" }) });
  await syncReview(env, id);
  const before = env.DB.raw.prepare("SELECT * FROM work_items").get();
  const editor = await addPerson(env, "editor");
  const send = (form) => call(env, `/items/${before.id}/decide`, { method: "POST", cookie: editor.cookie, form, headers: { "x-in-place": "1" } });
  const res = await send({ action: "accept", version: before.version, written: 0, reason: "" });
  assert.equal(res.status, 400);
  assert.deepEqual(await res.json(), { error: "Nothing was decided yet. Say why first, in a few words.", field: "reason" });
  assert.equal((await (await send({ action: "accept", version: 1, written: 0, reason: "It is right" })).json()).reload, true);
  assert.deepEqual(env.DB.raw.prepare("SELECT * FROM work_items").get(), before);
});

test("a removed or invited person's session opens nothing", async () => {
  const who = await addPerson(env, "owner");
  for (const status of ["removed", "invited"]) {
    env.DB.raw.prepare("UPDATE people SET status = ?").run(status);
    assert.equal((await get(env, who, "/")).status, 303);
  }
});

test("homes sharing is for the owner only", async () => {
  insert(env, "share_totals", { week: "2020-01-06", field: "homes", value: "", n: 4321 });
  for (const role of ["helper", "editor"]) for (const path of ["/", "/health", "/team", "/kb"]) {
    const text = await (await get(env, await addPerson(env, role), path)).text();
    assert.ok(!/homes sharing|DNS lookups|Only you see/i.test(text), `${role} ${path}`);
  }
  assert.match(await (await get(env, await addPerson(env, "owner"), "/health")).text(), /Homes sharing/);
});

test("who works where is for the owner and the person", async () => {
  const [owner, helper, ed] = [await addPerson(env, "owner"), await addPerson(env, "helper"), await addPerson(env, "editor")];
  await post(env, ed, "/account/company", { company: "Secret Employer GmbH" });
  assert.ok(!(await (await get(env, helper, "/team")).text()).includes("Secret Employer"));
  assert.ok((await (await get(env, owner, "/team")).text()).includes("Secret Employer"));
  assert.ok((await (await get(env, ed, "/account")).text()).includes("Secret Employer"));
});

test("a change has to come from our own pages (CSRF)", async () => {
  const owner = await addPerson(env, "owner");
  const form = { name: "M", email: "m@example.com", role: "owner" };
  for (const [origin, headers] of [["https://evil.example", {}], ["null", {}], [null, {}], ["https://privacydatamap.org", {}], ["http://manage.privacydatamap.org", {}], [ORIGIN, { "sec-fetch-site": "cross-site" }], [ORIGIN, { "sec-fetch-site": "same-site" }]]) {
    const res = await call(env, "/team/invite", { method: "POST", cookie: owner.cookie, form, origin, headers });
    assert.equal(res.status, 403, `${origin} ${JSON.stringify(headers)}`);
  }
  assert.equal(env.sent.length, 0);
  assert.equal((await call(env, "/auth/signin/options", { method: "POST", json: {}, origin: "https://evil.example" })).status, 403);
  assert.equal((await call(env, "/team/invite", { method: "POST", cookie: owner.cookie, json: form })).status, 415);
  assert.equal((await call(env, "/signout", { cookie: owner.cookie })).status, 405, "a link can't change anything");
});

test("headers: nothing cached, no inline script or style, not framed, on every kind of answer", async () => {
  const who = await addPerson(env, "owner");
  for (const path of ["/", "/kb", "/health", "/team", "/account", "/signin", "/join?t=x", "/setup", "/nothing"]) {
    const res = await get(env, who, path);
    const csp = res.headers.get("content-security-policy");
    assert.match(csp, /default-src 'none'; script-src 'self'; style-src 'self';/);
    assert.ok(!csp.includes("unsafe") && csp.includes("frame-ancestors 'none'") && csp.includes("base-uri 'none'"));
    if (!(res.status === 303)) assert.equal(res.headers.get("cache-control"), "no-store", path);
    const html = await res.text();
    assert.ok(!/<script(?![^>]*src="\/manage\.js")|\son\w+=|\sstyle=|javascript:/i.test(html), path);
  }
});

test("another host name, and files that aren't ours to give, are not found", async () => {
  assert.equal((await (await import("../worker/index.js")).handle(new Request("https://evil.example/"), env, {})).status, 404);
  for (const path of ["/data.json", "/prompts/analysis.md", "/fonts/../data.json", "/%2e%2e/data.json"]) assert.equal((await call(env, path)).status, 404, path);
  assert.equal((await call(env, "/manage.css")).status, 200);
});

test("hostile text in a review stays text, on every page it reaches", async () => {
  const bad = `</textarea></blockquote><script>alert(1)</script><img src=x onerror=alert(2)>" onfocus="alert(3)' {{7*7}}`;
  const id = addReview(env, { comment: bad, quotes: JSON.stringify({ recipients: bad }), answers: JSON.stringify({ recipients: "no", [bad]: "no" }), source: "github", ref: `github:reviews/thing/main/x.yaml"><script>` });
  await syncReview(env, id);
  insert(env, "dispute_analysis", { review_id: id, review_at: env.DB.raw.prepare("SELECT confirmed_at c FROM reviews").get().c, entry_hash: env.data.entries.thing.hash, written_at: 1, analysis: JSON.stringify({ summary: bad, statements: [
    { id: "recipients", label: bad, reviewer: bad, quote_found: "page", policy: bad, policy_url: `javascript:alert(1)`, view: "partly", sure: "high", reason: bad, against: bad, current: { statement: bad }, proposed: { statement: bad } }] }) });
  insert(env, "work_items", { id: uuid(), kind: "first_pr", source: "pull", ref: "7", version: 1, domain: "", state: "new", created_at: 1, updated_at: 1, payload: JSON.stringify({ pr: 7, title: bad, login: bad, head: "x", files: [bad] }) });
  insert(env, "work_items", { id: uuid(), kind: "new_entry", source: "link", ref: "l", version: 1, domain: "gadget", state: "new", created_at: 1, updated_at: 1, payload: JSON.stringify({ url: `https://x.com/"><script>alert(1)</script>` }), result: JSON.stringify({ draft: { vendor: bad, controllers: [{ name: bad }] }, second: { recipients: { statement: bad } }, agreement: { agree: 1, of: 2, differ: ["recipients"] }, problems: [bad] }) });
  insert(env, "policy_submissions", { domain: "gadget", url: "javascript:alert(1)", created_at: 1 });
  insert(env, "policy_submissions", { domain: "gadget", url: `https://x.com/"onmouseover="alert(1)`, created_at: 1 });
  const editor = await addPerson(env, "editor", bad);
  const items = env.DB.raw.prepare("SELECT id FROM work_items").all();
  await post(env, editor, `/items/${items[0].id}/note`, { text: bad });
  await post(env, editor, `/items/${items[0].id}/claim`);
  for (const path of [...items.map((i) => `/?item=${i.id}`), `/?item=${encodeURIComponent(bad)}&done=${encodeURIComponent(bad)}`, "/kb?q=" + encodeURIComponent(bad), "/reviewers", "/requests", "/team", "/account", `/join?t=${encodeURIComponent(bad)}`, `/signin?again=${encodeURIComponent(bad)}`]) {
    const res = await get(env, editor, path);
    const html = await res.text();
    assert.ok([200, 303].includes(res.status), `${path}: ${res.status} ${html.slice(0, 200)}`);
    assert.ok(!html.includes("<script>") && !html.includes("<img") && !/href="javascript/i.test(html) && !/<[^>]*\son(focus|error|mouseover)=/i.test(html.replace(/"[^"]*"/g, '""')), path);
  }
});
