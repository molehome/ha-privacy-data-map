// Signing in with an authenticator app, for people who'd rather not use a passkey. Two things are needed: a code sent to
// their own address, and the six digits from the app. A number alone would be one thing, and one that can be guessed.
import * as auth from "./auth.js";
import { DAY, esc, fingerprint, logStatement, randomToken, Refused, sameSecret, sha256 } from "./util.js";
import { base32, codesOn, digits, lock, lockShown, mailCode, mailHash, newSecret, picture, readShown, SAVE_SHOWN, setupLink, stepOf, unlock } from "./totp.js";

const CODE_MS = 10 * 60 * 1000;
const TRIES = 5; // for one emailed code, and for one new secret
const MAX_FAILS = 5; // wrong six-digit codes in a row, from someone who did have the emailed one or a session
// Then nothing works for an hour, after five more for four hours, and after that for a day at a time. A right one starts it over.
// Guessing this way takes centuries, even for someone who reads the emails.
const WAIT = "(CASE WHEN fails_all <= 5 THEN 3600000 WHEN fails_all <= 10 THEN 14400000 ELSE 86400000 END)";
const MAX_PROOFS = 10; // codes one person can have sent to addresses they say are theirs, in a day
const MAX_MAILS = 5; // to one person, in ten minutes
const MAX_MAILS_DAY = 20; // so that knowing someone's address isn't enough to fill their inbox. A passkey still works then
const wrong = () => new Refused("One of those codes isn’t right, is too old, or was used already. Check both, or start again. After five wrong ones, codes stop working for an hour or longer.", 403);
const off = () => new Refused("Codes aren’t set up on this site yet. Use a passkey.", 503);

// Takes one try from a flow, before anything is compared: many tries at once can't get more than their share.
async function useTry(request, env, purpose, now) {
  const flow = auth.cookie(request, auth.FLOW);
  const row = flow && (await env.DB.prepare(
    "UPDATE challenges SET tries = tries + 1 WHERE flow_hash = ?1 AND purpose = ?2 AND tries < ?3 AND expires_at > ?4 RETURNING *",
  ).bind(await sha256(flow), purpose, TRIES, now).first());
  // Signing in: the same words as for a wrong code. "Too long" would say that no code was ever sent to that address.
  if (!row) throw purpose === "code" ? wrong() : new Refused("That took too long, or there were too many tries. Start again.", 403);
  return { ...row, flow };
}

// Checks the six digits and uses them up, in one step. Wrong ones are counted for the person, wherever they come from.
export async function checkCode(env, person, code, now) {
  if (!codesOn(env)) throw off();
  const { DB } = env;
  // Counted first, and given back when it was right.
  const row = await DB.prepare(`UPDATE totp SET fails = CASE WHEN fails_from + ${WAIT} > ?2 THEN fails + 1 ELSE 1 END, fails_from = CASE WHEN fails_from + ${WAIT} > ?2 THEN fails_from ELSE ?2 END, fails_all = fails_all + 1
    WHERE person_id = ?1 AND (fails_from + ${WAIT} <= ?2 OR fails < ?3) RETURNING *`).bind(person, now, MAX_FAILS).first();
  if (!row) throw wrong();
  const typed = digits(code, 6);
  const step = typed && (await stepOf(await unlock(env, person, row.secret), typed, now));
  const used = step && (await DB.prepare("UPDATE totp SET last_step = ?2, used_at = ?3, fails = 0, fails_from = 0, fails_all = 0 WHERE person_id = ?1 AND last_step < ?2 AND secret = ?4").bind(person, step, now, row.secret).run());
  if (used && used.meta.changes) return row.secret;
  await DB.prepare("INSERT INTO signins (person_id, at, how) VALUES (?, ?, 'code_refused')").bind(person, now).run();
  throw wrong();
}

async function send(env, to, code, why) {
  await env.EMAIL.send({
    to, from: { email: env.FROM_ADDRESS, name: "Privacy Data Map" }, subject: "Your code for Privacy Data Map management",
    text: `${why}\n\n${code.slice(0, 4)} ${code.slice(4)}\n\nIt works for ten minutes, only in the browser where you asked for it. Nobody from Privacy Data Map will ever ask you for it.\n\nIf you didn't ask for it, someone typed your address. They can't get in with this alone. Don't pass it on.\n`,
    html: `<p>${esc(why)}</p><p style="font-size:24px"><strong>${code.slice(0, 4)} ${code.slice(4)}</strong></p><p>It works for ten minutes, only in the browser where you asked for it. Nobody from Privacy Data Map will ever ask you for it.</p><p>If you didn’t ask for it, someone typed your address. They can’t get in with this alone. Don’t pass it on.</p>`,
  });
}

// ---------------------------------------------------------------- signing in
// The answer goes out before anything is looked up, so neither its words nor its time say whether we know the address.
export async function start(request, env, ctx, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const address = auth.readAddress(body.email);
  const flow = randomToken();
  ctx.waitUntil(sendCode(request, env, address, flow, now).catch((err) => console.error("sign-in code failed", err && (err.code || err.message))));
  return { body: { ok: true }, cookies: [auth.flowCookie(flow, CODE_MS)] };
}

async function sendCode(request, env, address, flow, now) {
  const { DB } = env;
  const found = await DB.prepare(`SELECT p.id, (SELECT COUNT(*) FROM challenges c WHERE c.person_id = p.id AND c.purpose = 'code' AND c.via IS NULL AND c.expires_at > ?2) AS open
    FROM people p JOIN totp t ON t.person_id = p.id WHERE p.login_hash = ?1 AND p.status = 'active'`).bind(await auth.loginHash(env, address), now).first();
  if (!found) return;
  const count = (n) => `mails = CASE WHEN mails_from > ?${n} THEN mails + 1 ELSE 1 END, mails_from = CASE WHEN mails_from > ?${n} THEN mails_from ELSE ?${n + 1} END`;
  const known = auth.cookie(request, auth.KNOWN);
  const mine = known && (await DB.prepare(`UPDATE known_browsers SET ${count(3)} WHERE hash = ?1 AND person_id = ?2 AND created_at > ?6 AND (mails_from <= ?3 OR mails < ?5)`)
    .bind(await sha256(known), found.id, now - DAY, now, MAX_MAILS_DAY, now - auth.KNOWN_MS).run()).meta.changes > 0;
  const may = mine || (found.open < MAX_MAILS && (await DB.prepare(`UPDATE totp SET ${count(2)} WHERE person_id = ?1 AND (mails_from <= ?2 OR mails < ?4)`).bind(found.id, now - DAY, now, MAX_MAILS_DAY).run()).meta.changes > 0);
  if (!may) return;
  const code = mailCode();
  await auth.startFlow(env, { challenge: randomToken(), purpose: "code", person: found.id, via: mine ? "known" : null, flow, mail: await mailHash(env, flow, code), ms: CODE_MS }, now);
  await send(env, address.address, code, "Here is the code you asked for to sign in:");
}

const sameApp = (secret) => ({ sql: "EXISTS (SELECT 1 FROM totp WHERE person_id = ?2 AND secret = ?4)", value: secret });
export async function verify(request, env, user, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const c = await useTry(request, env, "code", now);
  const right = await sameSecret(await mailHash(env, c.flow, digits(body.mail, 8) || ""), c.mail_hash);
  // Someone without the emailed code never reaches the app's code, so they can't lock anyone out by guessing it.
  if (!right || !c.person_id) throw wrong();
  const secret = await checkCode(env, c.person_id, body.code, now);
  const done = await env.DB.prepare("DELETE FROM challenges WHERE hash = ? RETURNING 1 AS ok").bind(c.hash).first();
  if (!done) throw wrong();
  const token = randomToken();
  const opened = await env.DB.batch(await auth.openSession(env, user, c.person_id, token, "code", now, null, sameApp(secret)));
  if (!opened[1].meta.changes) throw wrong();
  return { body: { ok: true, next: "/" }, cookies: [auth.sessionCookie(token), ...(await auth.rememberBrowser(env, request, c.person_id, now))] };
}

// Already signed in, and about to change people, keys or settings: the six digits again.
export async function again(env, user, body, now = Date.now()) {
  const secret = await checkCode(env, user.id, body.code, now);
  const token = randomToken();
  const change = await auth.newChange(now);
  // A new session, so that a cookie copied earlier doesn't become a fresh one.
  const [opened] = await env.DB.batch([
    env.DB.prepare(`INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at, change_hash, change_until) SELECT ?1, person_id, created_at, ?3, ?3, ?5, ?6 FROM sessions s
      WHERE hash = ?2 AND EXISTS (SELECT 1 FROM totp t WHERE t.person_id = s.person_id AND t.secret = ?4)`).bind(await sha256(token), user.session, now, secret, change.hash, change.until),
    env.DB.prepare("DELETE FROM sessions WHERE hash = ?").bind(user.session),
  ]);
  if (!opened.meta.changes) throw wrong();
  return { body: { ok: true, next: "/" }, cookies: [auth.sessionCookie(token), change.cookie] };
}

// ---------------------------------------------------------------- proving that an address is yours
// The allowance is used up before anything is sent, in one step: twenty requests at once send no more than ten one by one.
async function sendProof(env, user, address, flow, why, now) {
  const may = await env.DB.prepare(`UPDATE people SET mails = CASE WHEN mails_from > ?2 THEN mails + 1 ELSE 1 END, mails_from = CASE WHEN mails_from > ?2 THEN mails_from ELSE ?3 END
    WHERE id = ?1 AND status = 'active' AND (mails_from <= ?2 OR mails < ?4)`).bind(user.id, now - DAY, now, MAX_PROOFS).run();
  if (!may.meta.changes) throw new Refused("That’s enough emails for today. Try again tomorrow.", 429);
  const code = mailCode();
  try {
    await send(env, address.address, code, why);
  } catch {
    throw new Refused("The email couldn’t be sent. Check the address and try again.", 502);
  }
  return mailHash(env, flow, code);
}

// An address they review with. Proven, because the answer "this review is yours" would otherwise tell anyone on the team who wrote it.
export async function addressStart(env, user, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const address = auth.readAddress(body.email);
  const flow = randomToken();
  const email = await fingerprint(env, `email:${address.normalised}`);
  const mail = await sendProof(env, user, address, flow, "Here is the code to add this address to your account:", now);
  return { body: { ok: true }, cookies: [await auth.startFlow(env, { challenge: randomToken(), purpose: "address", person: user.id, via: "signed-in", flow, mail, email, shown: await lockShown(env, user.id, email, address.address), ms: CODE_MS }, now)] };
}
// A code that is still on its way, so that the box for it is there again when the page was opened anew.
export async function waiting(request, env, user, now = Date.now()) {
  const flow = auth.cookie(request, auth.FLOW);
  const row = flow && (await env.DB.prepare("SELECT email_hash AS hash, shown, expires_at FROM challenges WHERE flow_hash = ? AND purpose = 'address' AND person_id = ? AND tries < ? AND expires_at > ?")
    .bind(await sha256(flow), user.id, TRIES, now).first());
  return row ? { to: await readShown(env, user.id, row), until: row.expires_at } : null;
}
export async function addressVerify(request, env, user, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const c = await useTry(request, env, "address", now);
  if (c.person_id !== user.id || !(await sameSecret(await mailHash(env, c.flow, digits(body.mail, 8) || ""), c.mail_hash))) throw new Refused("That code isn’t right. Check it and try again.", 403);
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO person_identities (person_id, hash, kind, shown) SELECT ?1, ?2, 'email', ?3 WHERE EXISTS (SELECT 1 FROM people WHERE id = ?1 AND status = 'active') ${SAVE_SHOWN}`).bind(user.id, c.email_hash, c.shown),
    env.DB.prepare("DELETE FROM challenges WHERE hash = ?").bind(c.hash),
    logStatement(env, { person: user.id, kind: "team", action: "identity_added", at: now }),
  ]);
  return { body: { ok: true, next: "/account?done=noted" }, cookies: [] };
}

// ---------------------------------------------------------------- adding the app
export async function enrolStart(request, env, user, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  let who;
  let mail = null;
  const flow = randomToken();
  if (body.invite !== undefined) {
    const found = await auth.invitation(env, body.invite, now);
    if (!found) throw new Refused("This invitation has expired or was used already. Ask for a new one.", 403);
    who = { id: found.person_id, name: found.name, via: found.token_hash, email: null, login: null };
  } else if (user) {
    if (!user.change) throw new Refused("Check it’s you again first.", 403);
    const address = auth.readAddress(body.email);
    const email = await fingerprint(env, `email:${address.normalised}`);
    who = { id: user.id, name: user.name, via: "signed-in", email, shown: await lockShown(env, user.id, email, address.address), login: await auth.loginHash(env, address) };
    mail = await sendProof(env, user, address, flow, "Here is the code to finish adding your authenticator app:", now);
  } else throw new Refused("Sign in first.", 401);
  const secret = newSecret();
  const link = setupLink(secret, who.name);
  const set = await auth.startFlow(env, { challenge: randomToken(), purpose: "totp", person: who.id, via: who.via, flow, secret: await lock(env, who.id, secret), mail, email: who.email, shown: who.shown, login: who.login, ms: CODE_MS }, now);
  return { body: { key: base32(secret), picture: picture(link) }, cookies: [set] };
}

export async function enrolVerify(request, env, user, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const c = await useTry(request, env, "totp", now);
  const signedIn = c.via === "signed-in";
  if (signedIn && (!user || user.id !== c.person_id || !user.change)) throw new Refused("Check it’s you again first.", 403);
  if (signedIn && !(await sameSecret(await mailHash(env, c.flow, digits(body.mail, 8) || ""), c.mail_hash))) throw wrong();
  // Someone who was invited there, and hasn't joined yet, comes first.
  if (signedIn && (await env.DB.prepare("SELECT 1 FROM invitations WHERE login_hash = ? AND person_id <> ? AND expires_at > ?").bind(c.login_hash, c.person_id, now).first())) throw new Refused("Someone else on the team has that address.", 409);
  const typed = digits(body.code, 6);
  const step = typed && (await stepOf(await unlock(env, c.person_id, c.secret), typed, now));
  if (!step) throw wrong();
  const { DB } = env;
  const steps = signedIn ? [
    DB.prepare(`INSERT INTO person_identities (person_id, hash, kind, shown) VALUES (?, ?, 'email', ?) ${SAVE_SHOWN}`).bind(c.person_id, c.email_hash, c.shown),
    DB.prepare("UPDATE people SET login_hash = ?2 WHERE id = ?1 AND status = 'active'").bind(c.person_id, c.login_hash),
  ] : await auth.joinSteps(env, c, now);
  const token = randomToken();
  // Saved only if this flow, and the invitation, are still there: both are used up here.
  const holds = `EXISTS (SELECT 1 FROM challenges WHERE hash = ?5)${signedIn ? "" : " AND EXISTS (SELECT 1 FROM invitations WHERE token_hash = ?6)"}`;
  const change = await auth.newChange(now);
  const out = await auth.saveWay(env, [
    ...steps,
    DB.prepare(`INSERT INTO totp (person_id, secret, last_step, created_at) SELECT p.id, ?2, ?3, ?4 FROM people p WHERE p.id = ?1 AND p.status = 'active' AND ${holds}
      ON CONFLICT(person_id) DO UPDATE SET secret = excluded.secret, last_step = excluded.last_step, created_at = excluded.created_at, used_at = NULL, fails = 0, fails_from = 0, fails_all = 0, mails = 0`)
      .bind(c.person_id, c.secret, step, now, c.hash, ...(signedIn ? [] : [c.via])),
    ...(signedIn ? [
      // A new app replaces the old one: whoever is signed in elsewhere has to do it again.
      DB.prepare("DELETE FROM sessions WHERE person_id = ? AND hash <> ?").bind(c.person_id, user.session),
    ] : [
      DB.prepare(`INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at, change_hash, change_until) SELECT ?1, person_id, ?3, ?3, ?3, ?5, ?6 FROM totp WHERE person_id = ?2 AND created_at = ?3 AND secret = ?4`)
        .bind(await sha256(token), c.person_id, now, c.secret, change.hash, change.until),
      DB.prepare("DELETE FROM invitations WHERE person_id = ?").bind(c.person_id),
    ]),
    DB.prepare("DELETE FROM challenges WHERE hash = ?").bind(c.hash),
  ]);
  if (!out[steps.length].meta.changes) throw new Refused("That was used already. Start again.", 403);
  await logStatement(env, { person: c.person_id, kind: "team", action: signedIn ? "totp_added" : "joined", at: now }).run();
  return { body: { ok: true, next: signedIn ? "/account?done=app" : "/" }, cookies: signedIn ? [] : [auth.sessionCookie(token), change.cookie, ...(await auth.rememberBrowser(env, request, c.person_id, now))] };
}
