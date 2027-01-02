// manage.privacydatamap.org: where the team runs Privacy Data Map. How it works and how it is launched: docs/MANAGE.md.
//
// Every request goes through handle(): one table of routes, one place that checks the origin, the session and the role.
import { connectionKey, readText } from "../../site/worker/index.js";
import { DEFAULT_MODEL, guideOne, MODELS, runOne, suggest } from "./ai.js";
import { handle as handleAccepted } from "./accepted.js";
import * as auth from "./auth.js";
import * as codes from "./codes.js";
import { codesOn, lockShown, SAVE_SHOWN } from "./totp.js";
import { decide, loadItem, overrule, recommend, setPolicy, whyBlocked } from "./decide.js";
import { accountNumber, sortProposals, webhook } from "./github.js";
import * as pages from "./pages.js";
import { claimApproved, fromWorkflow, report, startPublishing } from "./publish.js";
import { takeBack } from "./publish.js";
import { claim, expireLeases, passOn, reconcile, recordOf, syncReview, TRUST_AFTER } from "./queue.js";
import { allows } from "./roles.js";
import { fingerprint, isHttps, line, logStatement, Refused, saveSetting } from "./util.js";

const MAX_FORM = 256 * 1024;
const HEADERS = {
  "cache-control": "no-store",
  "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
  "cross-origin-opener-policy": "same-origin",
  "cross-origin-resource-policy": "same-origin",
  "permissions-policy": "accelerometer=(), camera=(), geolocation=(), microphone=(), payment=(), usb=(), publickey-credentials-get=(self), publickey-credentials-create=(self)",
  // Not no-referrer: browsers then send "Origin: null" with forms, which the origin check refuses.
  "referrer-policy": "same-origin",
  "strict-transport-security": "max-age=31536000; includeSubDomains",
  "x-content-type-options": "nosniff",
  "x-frame-options": "DENY",
  "x-robots-tag": "noindex, nofollow",
};
const html = (body, status = 200) => new Response(body, { status, headers: { ...HEADERS, "content-type": "text/html; charset=utf-8" } });
const json = (body, status = 200, cookies = []) => {
  const res = new Response(JSON.stringify(body), { status, headers: { ...HEADERS, "content-type": "application/json; charset=utf-8" } });
  for (const c of cookies) res.headers.append("set-cookie", c);
  return res;
};
const go = (to, cookies = []) => {
  const res = new Response(null, { status: 303, headers: { ...HEADERS, location: to } });
  for (const c of cookies) res.headers.append("set-cookie", c);
  return res;
};

// What a page says after something was done. By key, so that a link can't put words on the page.
const NOTES = {
  accept: "Accepted. It’s published at the next run.", counted: "Accepted. The review counts now.", release: "Released. It stays here until it’s settled.", reject: "Rejected.", dismiss: "Comment dismissed. The review stays as it was.",
  undo: "Taken back. Nothing was published.", approve: "Approved. It’s merged at the next run.", first: "Noted, and the review counts. “Doesn’t fit” itself needs a second person who agrees.", settled: "Settled.", claimed: "It’s yours for a day.", passed: "Passed on. Anyone can take it.",
  way: "Removed. You were signed out everywhere else.", app: "Your authenticator app is ready.", others: "You’re signed out everywhere else.",
  taken: "Someone else was quicker.", seen: "Marked as seen. The review counts as before.", closing: "It’s closed on GitHub at the next run, within the hour.", noted: "Added.", link: "Link saved.", invited: "Invitation sent.", sent: "New link sent.", role: "Role changed.", removed: "Removed. They were signed out everywhere.", saved: "Saved.", trusted: "Trusted.", untrusted: "No longer trusted.", overruled: "It’s back in the queue, and your reason is published.",
};
const note = (url) => (Object.hasOwn(NOTES, url.searchParams.get("done") || "") ? NOTES[url.searchParams.get("done")] : "");
const page = (title, path, build) => async (c) => html(await pages.shell(c.env, c.user, { title, path, note: note(c.url), body: await build(c) }));
const auth_ = (fn) => async (c) => { const { body, cookies } = await fn(c); return json(body, 200, cookies); };

// ---------------------------------------------------------------- what the forms do
const people = {
  async role({ env, user, form, id }) {
    const role = String(form.get("role"));
    if (!["helper", "editor", "owner"].includes(role)) throw new Refused("Choose a role.");
    // There is always an owner left.
    const [done] = await env.DB.batch([env.DB.prepare(`UPDATE people SET role = ?2 WHERE id = ?1 AND status <> 'removed' AND role <> ?2
      AND (role <> 'owner' OR EXISTS (SELECT 1 FROM people WHERE role = 'owner' AND status = 'active' AND id <> ?1))`).bind(id, role),
      // A helper can't decide: what they approved and isn't published goes back, and so does half of a two-person decision.
      ...takeBack(env, id, "EXISTS (SELECT 1 FROM people WHERE id = ?1 AND role = 'helper')")]);
    if (!done.meta.changes) throw new Refused("Nothing changed. There has to be an owner.", 409);
    await logStatement(env, { person: user.id, kind: "team", action: "role", detail: { who: id, role } }).run();
    return go("/team?done=role");
  },
  async remove({ env, user, id }) {
    if (id === user.id) throw new Refused("Someone else has to remove you.");
    const { DB } = env;
    // All at once: from here on their cookie finds nothing, and what they had claimed is free again.
    const gone = "EXISTS (SELECT 1 FROM people WHERE id = ?1 AND status = 'removed')";
    const [first] = await DB.batch([
      DB.prepare(`UPDATE people SET status = 'removed', login_hash = NULL WHERE id = ?1 AND status <> 'removed' AND (role <> 'owner' OR EXISTS (SELECT 1 FROM people WHERE role = 'owner' AND status = 'active' AND id <> ?1))`).bind(id),
      ...["sessions", "passkeys", "totp", "known_browsers", "signins", "invitations", "challenges", "person_identities", "person_conflicts"].map((t) => DB.prepare(`DELETE FROM ${t} WHERE person_id = ?1 AND ${gone}`).bind(id)),
      DB.prepare(`UPDATE work_items SET claimed_by = NULL, lease_until = NULL WHERE claimed_by = ?1 AND ${gone}`).bind(id),
      ...takeBack(env, id, gone),
    ]);
    if (!first.meta.changes) throw new Refused("Nobody was removed. There has to be an owner.", 409);
    await logStatement(env, { person: user.id, kind: "team", action: "removed", detail: { who: id } }).run();
    return go("/team?done=removed");
  },
  async company({ env, user, form, id }) {
    const company = line(form.get("company"), 100);
    if (company.length < 2) throw new Refused("Give the company’s name.", 400, { field: "company" });
    if (!(await env.DB.prepare("SELECT 1 FROM people WHERE id = ? AND status <> 'removed'").bind(id).first())) throw new Refused("That person isn’t on the team.", 404);
    const remove = form.get("do") === "remove" && user.role === "owner";
    await env.DB.batch([
      remove ? env.DB.prepare("DELETE FROM person_conflicts WHERE person_id = ? AND company = ?").bind(id, company)
        : env.DB.prepare("INSERT INTO person_conflicts (person_id, company, added_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING").bind(id, company, Date.now()),
      logStatement(env, { person: user.id, kind: "team", action: remove ? "company_removed" : "company_added", detail: { who: id } }),
    ]);
  },
};

async function addIdentity({ env, user, form }) {
  const who = line(form.get("who"), 254);
  // Email addresses are proven with a code instead (codes.js). A GitHub name isn't: reviews from GitHub show it to everyone anyway.
  const login = who.replace(/^@/, "");
  if (!/^[A-Za-z0-9-]{1,39}$/.test(login)) throw new Refused("That doesn’t look like a GitHub user name.", 400, { field: "who" });
  // Fingerprints are of the account's number, which stays the same when the name changes.
  const number = await accountNumber(login);
  const hash = await fingerprint(env, `github:${number}`);
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO person_identities (person_id, hash, kind, shown) VALUES (?, ?, 'github', ?) ${SAVE_SHOWN}`).bind(user.id, hash, await lockShown(env, user.id, hash, login)),
    logStatement(env, { person: user.id, kind: "team", action: "identity_added" }),
  ]);
  return go("/account?done=saved");
}

async function trust({ env, user, form }, on) {
  const [hash, login, reason] = [String(form.get("hash")), String(form.get("login")), line(form.get("reason"), 600)];
  if (!/^[0-9a-f]{64}$/.test(hash) || !/^[A-Za-z0-9-]{1,39}$/.test(login)) throw new Refused("That reviewer isn’t known.");
  if (reason.length < 3) throw new Refused("Say why first, in a few words.", 400, { field: "reason" });
  if (await env.DB.prepare("SELECT 1 FROM person_identities WHERE person_id = ? AND hash = ?").bind(user.id, hash).first()) throw new Refused("That’s you, so someone else decides.", 403);
  // The name has to be the one that this account's own review files carry.
  const theirs = on && (await env.DB.prepare("SELECT 1 FROM reviews WHERE reviewer_hash = ? AND ref LIKE ?").bind(hash, `github:reviews/%/${login.toLowerCase()}.yaml`).first());
  if (on && !theirs) throw new Refused("That reviewer isn’t known.");
  if (on && !(await recordOf(env, hash)).enough) throw new Refused(`Someone can be trusted after ${TRUST_AFTER} accepted reviews, with none turned down.`, 409);
  await env.DB.batch([
    on ? env.DB.prepare("INSERT INTO trusted_reviewers (hash, login, trusted_by, at) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING").bind(hash, login, user.id, Date.now())
      : env.DB.prepare("DELETE FROM trusted_reviewers WHERE hash = ?").bind(hash),
    logStatement(env, { person: user.id, kind: "reviewer", action: on ? "trusted" : "untrusted", reason, detail: { login } }),
  ]);
  return go(`/reviewers?done=${on ? "trusted" : "untrusted"}`);
}

async function settings({ env, user, form }) {
  const provider = String(form.get("ai_provider"));
  const model = String(form.get("ai_model") || DEFAULT_MODEL);
  const limit = Number(form.get("ai_monthly_limit"));
  const ahead = String(form.get("trusted_go_ahead"));
  if (!["none", "claude"].includes(provider) || !Object.hasOwn(MODELS, model) || !Number.isInteger(limit) || limit < 0 || limit > 1000 || !["on", "off"].includes(ahead)) throw new Refused("One of those settings isn’t possible.");
  await env.DB.batch([
    saveSetting(env, "ai_provider", provider), saveSetting(env, "ai_model", model), saveSetting(env, "ai_monthly_limit", limit), saveSetting(env, "trusted_go_ahead", ahead),
    logStatement(env, { person: user.id, kind: "settings", action: "settings", detail: { what: `Claude ${provider === "none" ? "off" : "on"}, ${model}, $${limit} a month, trusted reviewers ${ahead}` } }),
  ]);
  return go("/health?done=saved");
}

const at = (id, done) => go(`/?item=${id}&done=${done}#item`);
async function decided(c) {
  const out = await decide(c.env, c.user, c.id, c.form);
  if (out.state === "approved") c.ctx.waitUntil(startPublishing(c.env));
  if (out.first) return go("/?done=first");
  if (["undo", "release"].includes(out.action)) return at(c.id, out.action);
  return go(`/?done=${out.action === "accept" && out.state === "done" ? "counted" : out.action.startsWith("approve") ? "approve" : ["accept", "reject", "dismiss"].includes(out.action) ? out.action : "settled"}`);
}

// ---------------------------------------------------------------- the routes
// needs: public, helper, editor, owner, or editor-only. change: the passkey or
// app was used again for this, in this browser, in the last ten minutes (auth.js, newChange).
// body: how a POST is read. A POST with `machine` comes from another service, which proves itself in its handler.
const R = (method, path, needs, run, more = {}) => ({ method, path, needs, run, body: "form", ...more });
export const ROUTES = [
  R("GET", "/signin", "public", async ({ env, url, user }) => {
    const again = ["/account", "/team", "/health"].includes(url.searchParams.get("again")) ? url.searchParams.get("again") : "";
    if (user && !again) return go("/");
    return html(pages.signinPage({ again: user ? again : "", codes: codesOn(env), has: user ? await pages.waysOf(env, user.id) : null }));
  }),
  R("GET", "/join", "public", async ({ env, url }) => { const t = url.searchParams.get("t") || ""; return html(pages.joinPage(await auth.invitation(env, t, Date.now()), t, codesOn(env))); }),
  R("GET", "/setup", "public", async ({ env }) => ((await auth.setupOpen(env)) ? html(pages.setupPage()) : html(pages.messagePage("Not here", "That page doesn’t exist."), 404))),
  R("POST", "/auth/signin/options", "public", auth_((c) => auth.signinOptions(c.request, c.env)), { body: "json", limit: "signin" }),
  R("POST", "/auth/signin/verify", "public", auth_((c) => auth.signinVerify(c.request, c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/register/options", "public", auth_((c) => auth.registerOptions(c.request, c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/register/verify", "public", auth_((c) => auth.registerVerify(c.request, c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/code/start", "public", auth_((c) => codes.start(c.request, c.env, c.ctx, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/code/verify", "public", auth_((c) => codes.verify(c.request, c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/code/again", "helper", auth_((c) => codes.again(c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/address/start", "helper", auth_((c) => codes.addressStart(c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/address/verify", "helper", auth_((c) => codes.addressVerify(c.request, c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/totp/start", "public", auth_((c) => codes.enrolStart(c.request, c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/auth/totp/verify", "public", auth_((c) => codes.enrolVerify(c.request, c.env, c.user, c.json)), { body: "json", limit: "signin" }),
  R("POST", "/hooks/github", "public", async (c) => {
    const res = await webhook(c.request, c.env);
    if (res.ok) await saveSetting(c.env, "ran_webhook", Date.now()).run();
    return res;
  }, { machine: true }),
  R("POST", "/api/publish/claim", "public", async (c) => {
    if (!(await fromWorkflow(c.request, c.env))) return json({ error: "Not allowed." }, 401);
    await saveSetting(c.env, "ran_publish", Date.now()).run();
    return json(await claimApproved(c.env));
  }, { machine: true }),
  R("POST", "/api/publish/report", "public", async (c) => {
    if (!(await fromWorkflow(c.request, c.env))) return json({ error: "Not allowed." }, 401);
    const out = await report(c.request, c.env);
    return out ? json({ results: out }) : json({ error: "That couldn’t be read." }, 400);
  }, { machine: true }),

  R("GET", "/", "helper", page("Needs you", "/", (c) => pages.needsYou(c.env, c.user, c.url))),
  R("GET", "/kb", "helper", page("Knowledge base", "/kb", (c) => pages.knowledge(c.env, c.user, c.url))),
  R("GET", "/reviewers", "helper", page("Reviewers", "/reviewers", (c) => pages.reviewers(c.env, c.user))),
  R("GET", "/requests", "helper", page("Requests", "/requests", (c) => pages.requests(c.env))),
  R("GET", "/health", "helper", page("Health", "/health", (c) => pages.health(c.env, c.user))),
  R("GET", "/team", "helper", page("Team", "/team", (c) => pages.team(c.env, c.user))),
  R("GET", "/account", "helper", page("You", "/account", async (c) => pages.account(c.env, c.user, codesOn(c.env), await codes.waiting(c.request, c.env, c.user)))),
  R("POST", "/signout", "helper", async (c) => { await auth.signOut(c.env, c.user); return go("/signin", [auth.clearCookie]); }),

  R("POST", "/items/:id/claim", "helper", async (c) => {
    // Holding on to something you can't decide would only keep others away from it.
    const d = await loadItem(c.env, c.id);
    const no = d && (await whyBlocked(c.env, c.user, d));
    if (no) throw new Refused(no, 403);
    return at(c.id, (await claim(c.env, c.user, c.id)) ? "claimed" : "taken");
  }),
  R("POST", "/items/:id/pass", "helper", async (c) => at(c.id, (await passOn(c.env, c.user, c.id, "")) ? "passed" : "taken")),
  R("POST", "/items/:id/note", "helper", async (c) => { c.form.delete("recommend"); await recommend(c.env, c.user, c.id, c.form); return at(c.id, "noted"); }),
  // Text for a box on the page. Nothing is decided or saved until the person presses the button under it.
  R("POST", "/items/:id/suggest", "helper", async (c) => {
    const { text, action, kind } = await suggest(c.env, c.user, c.id, c.json.what, { reason: c.json.reason });
    return json({ text, for: action && pages.sayAction(action, kind) });
  }, { body: "json" }),
  R("POST", "/items/:id/recommend", "helper", async (c) => { await recommend(c.env, c.user, c.id, c.form); return at(c.id, "noted"); }),
  R("POST", "/items/:id/policy", "helper", async (c) => {
    const url = String(c.form.get("url") || "").trim().slice(0, 300);
    if (!isHttps(url)) throw new Refused("Enter the full https:// link to the policy.", 400, { field: "url" });
    await setPolicy(c.env, c.user, c.id, url);
    return at(c.id, "link");
  }),
  R("POST", "/items/:id/decide", "editor", decided),
  R("POST", "/accepted/:id", "editor", async (c) => {
    const what = String(c.form.get("do"));
    await handleAccepted(c.env, c.user, c.id, what);
    if (what === "close") c.ctx.waitUntil(startPublishing(c.env));
    return go(`/?done=${what === "close" ? "closing" : "seen"}`);
  }),
  R("POST", "/decisions/:id/overrule", "editor-only", async (c) => at(await overrule(c.env, c.user, c.id, c.form.get("reason")), "overruled")),
  R("POST", "/reviewers/trust", "editor", (c) => trust(c, true)),
  R("POST", "/reviewers/untrust", "editor", (c) => trust(c, false)),
  R("POST", "/account/identity", "helper", addIdentity),
  R("POST", "/account/passkey/remove", "helper", async (c) => { await auth.removeWay(c.env, c.user, { passkey: String(c.form.get("key") || "none") }); return go("/account?done=way"); }, { change: "/account" }),
  R("POST", "/account/app/remove", "helper", async (c) => { await auth.removeWay(c.env, c.user, {}); return go("/account?done=way"); }, { change: "/account" }),
  R("POST", "/account/signout-others", "helper", async (c) => { await auth.signOutElsewhere(c.env, c.user); return go("/account?done=others"); }),
  R("POST", "/account/company", "helper", async (c) => { c.form.delete("do"); await people.company({ ...c, id: c.user.id }); return go("/account?done=saved"); }),

  R("POST", "/team/invite", "owner", async (c) => {
    await auth.invite(c.env, c.user, { name: c.form.get("name"), email: c.form.get("email"), role: String(c.form.get("role")) });
    return go("/team?done=invited");
  }, { change: "/team" }),
  R("POST", "/team/:id/role", "owner", people.role, { change: "/team" }),
  R("POST", "/team/:id/company", "owner", async (c) => { await people.company(c); return go("/team?done=saved"); }, { change: "/team" }),
  R("POST", "/team/:id/link", "owner", async (c) => { await auth.invite(c.env, c.user, { email: c.form.get("email"), person: c.id }); return go("/team?done=sent"); }, { change: "/team" }),
  R("POST", "/team/:id/remove", "owner", people.remove, { change: "/team" }),
  R("POST", "/settings", "owner", settings, { change: "/health" }),
];
const UUID = "([0-9a-f-]{36})";
const MATCH = ROUTES.map((r) => ({ ...r, re: new RegExp(`^${r.path.replace(":id", UUID)}$`) }));

// The only files anyone can fetch. They hold nothing private.
const FILE = /^\/(manage\.(css|js)|favicon\.ico|fonts\/[a-z0-9-]+\.woff2)$/;

async function readBody(route, request) {
  const raw = await readText(request, MAX_FORM);
  if (raw === null) throw new Refused("That’s too long.", 413);
  if (route.body === "json") {
    if (!(request.headers.get("content-type") || "").startsWith("application/json")) throw new Refused("Send JSON.", 415);
    let value = null;
    try { value = JSON.parse(raw); } catch { /* answered below */ }
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Refused("That couldn’t be read.");
    return { json: value };
  }
  if (!(request.headers.get("content-type") || "").startsWith("application/x-www-form-urlencoded")) throw new Refused("Send a form.", 415);
  return { form: new URLSearchParams(raw) };
}

export async function handle(request, env, ctx) {
  const url = new URL(request.url);
  if (url.origin !== env.ORIGIN) return new Response("Not found.", { status: 404, headers: HEADERS });
  if (FILE.test(url.pathname) && (request.method === "GET" || request.method === "HEAD")) {
    const res = await env.ASSETS.fetch(new Request(`${env.ORIGIN}${url.pathname}`));
    const out = new Response(res.body, res);
    for (const [k, v] of Object.entries(HEADERS)) if (k !== "cache-control") out.headers.set(k, v);
    out.headers.set("cache-control", url.pathname.startsWith("/fonts/") ? "public, max-age=31536000, immutable" : "no-cache");
    return out;
  }
  const here = MATCH.filter((r) => r.re.test(url.pathname));
  const route = here.find((r) => r.method === (request.method === "HEAD" ? "GET" : request.method));
  if (!route) return here.length ? new Response("Not that way.", { status: 405, headers: { ...HEADERS, allow: here.map((r) => r.method).join(", ") } }) : html(pages.messagePage("Not here", "That page doesn’t exist."), 404);
  // Our pages send their forms with this header (manage.js) and show the answer where the person is. Without the script, a
  // form still works, and a refusal is a page of its own.
  const inPlace = route.method === "POST" && request.headers.get("x-in-place") === "1";
  const wantsJson = inPlace || route.body === "json" || route.path.startsWith("/api/");
  const answer = (res) => (inPlace && res.status === 303 ? json({ next: res.headers.get("location") }, 200, res.headers.getSetCookie()) : res);
  const refuse = (text, status, more = {}) => (wantsJson ? json({ error: text, ...more }, status) : html(pages.messagePage(status === 403 ? "You can’t do that" : "That didn’t work", text), status));

  if (route.machine) return route.run({ request, env, ctx, url });
  // Every change has to come from our own pages. The cookie is SameSite=Strict as well.
  if (route.method === "POST") {
    const site = request.headers.get("sec-fetch-site");
    if (request.headers.get("origin") !== env.ORIGIN || (site && site !== "same-origin")) return refuse("That didn’t come from this site.", 403);
  }
  const user = await auth.whoIs(request, env);
  if (!allows(user, route.needs)) {
    if (user) return refuse("Your role doesn’t allow that.", 403);
    return route.method === "GET" ? go("/signin") : refuse(route.body === "form" ? "You’ve been signed out, so nothing was saved. Sign in again in another tab, then press the button again." : "Sign in first.", 401);
  }
  if (route.method === "POST") {
    // Fails closed: without the counters, nobody signs in or changes anything.
    const [limiter, key] = route.limit === "signin" ? [env.SIGNIN_LIMIT, connectionKey(request.headers.get("cf-connecting-ip")) || "unknown"] : [env.WRITE_LIMIT, user.id];
    if (!limiter || !(await limiter.limit({ key })).success) return refuse("Too many tries. Wait a minute.", 429);
    if (route.change && !user.change) return answer(go(`/signin?again=${route.change}`));
  }
  try {
    const id = route.re.exec(url.pathname)[1];
    return answer(await route.run({ request, env, ctx, url, user, id, ...(route.method === "POST" ? await readBody(route, request) : {}) }));
  } catch (err) {
    if (err instanceof Refused) return refuse(err.message, err.status, err.more);
    throw err;
  }
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await handle(request, env, ctx);
    } catch (err) {
      console.error("request failed", new URL(request.url).pathname, err && err.message);
      return new Response("Something went wrong on our side. Try again in a minute.", { status: 500, headers: HEADERS });
    }
  },
  async scheduled(event, env, ctx) {
    const now = event.scheduledTime;
    if (event.cron === "23 2 * * *") ctx.waitUntil(nightly(env, now));
    else ctx.waitUntil(tick(env, now));
  },
};

export async function tick(env, now = Date.now()) {
  await expireLeases(env, now);
  await sortProposals(env);
  await saveSetting(env, "ran_tick", now).run();
  const out = await runOne(env, undefined, now);
  // Then guidance for whatever has none, a few at a time: a run may last a quarter of an hour.
  const start = Date.now();
  for (let i = 0; i < 6 && Date.now() - start < 5 * 60 * 1000; i += 1) if (["off", "nothing", "limit"].includes(await guideOne(env))) break;
  return out;
}
export async function nightly(env, now = Date.now()) {
  await reconcile(env, now);
  await saveSetting(env, "ran_nightly", now).run();
}

// For the site's Worker only, through a service binding: no address on the internet leads here. It says which review
// changed; what the review says is read from the database.
export const intake = {
  async fetch(request, env, ctx) {
    const { review } = await request.json();
    if (typeof review !== "string" || !/^[0-9a-f-]{36}$/.test(review)) return new Response(null, { status: 400 });
    ctx.waitUntil(syncReview(env, review).catch((err) => console.error("intake failed", err && err.message)));
    return new Response(null, { status: 202 });
  },
};
