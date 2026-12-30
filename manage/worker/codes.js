// Signing in with an authenticator app, for people who'd rather not use a passkey. Two things are needed: a code sent to
// their own address, and the six digits from the app. A number alone would be one thing, and one that can be guessed.
import * as auth from "./auth.js";
import { normaliseEmail } from "../../site/worker/index.js";
import { DAY, esc, fingerprint, logStatement, randomToken, Refused, sameSecret, sha256 } from "./util.js";
import { base32, codesOn, digits, lock, mailCode, mailHash, newSecret, picture, setupLink, stepOf, unlock } from "./totp.js";

const CODE_MS = 10 * 60 * 1000;
const TRIES = 5; // for one emailed code, and for one new secret
const MAX_FAILS = 5; // wrong six-digit codes in an hour, from someone who did have the emailed one or a session
const HOUR = 3600000;
const MAX_MAILS = 5; // to one person, in ten minutes
const MAX_MAILS_DAY = 20; // so that knowing someone's address isn't enough to fill their inbox. A passkey still works then
const wrong = () => new Refused("One of those codes isn’t right, or was used already. Check both and try again. After five wrong ones, codes stop working for an hour.", 403);
const off = () => new Refused("Codes aren’t set up on this site yet. Use a passkey.", 503);

// Takes one try from a flow, before anything is compared: many tries at once can't get more than their share.
async function useTry(request, env, purpose, now) {
  const flow = auth.cookie(request, auth.FLOW);
  const row = flow && (await env.DB.prepare(
    "UPDATE challenges SET tries = tries + 1 WHERE flow_hash = ?1 AND purpose = ?2 AND tries < ?3 AND expires_at > ?4 RETURNING *",
  ).bind(await sha256(flow), purpose, TRIES, now).first());
  if (!row) throw new Refused("That took too long, or there were too many tries. Start again.", 403);
  return { ...row, flow };
}

// Checks the six digits and uses them up, in one step. Wrong ones are counted for the person, wherever they come from.
export async function checkCode(env, person, code, now) {
  if (!codesOn(env)) throw off();
  const { DB } = env;
  // The fifth wrong one closes the door for the rest of the hour. Counted first, and given back when it was right.
  const row = await DB.prepare(`UPDATE totp SET fails = CASE WHEN fails_from > ?2 THEN fails + 1 ELSE 1 END, fails_from = CASE WHEN fails_from > ?2 THEN fails_from ELSE ?3 END
    WHERE person_id = ?1 AND (fails_from <= ?2 OR fails < ?4) RETURNING *`).bind(person, now - HOUR, now, MAX_FAILS).first();
  if (!row) throw wrong();
  const typed = digits(code, 6);
  const step = typed && (await stepOf(await unlock(env, person, row.secret), typed, now));
  const used = step && (await DB.prepare("UPDATE totp SET last_step = ?2, used_at = ?3, fails = 0, fails_from = 0 WHERE person_id = ?1 AND last_step < ?2").bind(person, step, now).run());
  if (used && used.meta.changes) return;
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
export async function start(request, env, ctx, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const address = normaliseEmail(String(body.email || "").slice(0, 254));
  if (!address) throw new Refused("That doesn’t look like an email address.");
  const hash = await fingerprint(env, `email:${address.normalised}`);
  const found = await env.DB.prepare(`SELECT p.id, (SELECT COUNT(*) FROM challenges c WHERE c.person_id = p.id AND c.purpose = 'code' AND c.expires_at > ?2) AS open
    FROM person_identities i JOIN people p ON p.id = i.person_id JOIN totp t ON t.person_id = p.id
    WHERE i.hash = ?1 AND i.kind = 'email' AND i.login = 1 AND p.status = 'active'`).bind(hash, now).first();
  const may = found && found.open < MAX_MAILS && (await env.DB.prepare(`UPDATE totp SET mails = CASE WHEN mails_from > ?2 THEN mails + 1 ELSE 1 END, mails_from = CASE WHEN mails_from > ?2 THEN mails_from ELSE ?3 END
    WHERE person_id = ?1 AND (mails_from <= ?2 OR mails < ?4)`).bind(found.id, now - DAY, now, MAX_MAILS_DAY).run()).meta.changes;
  const person = may ? found.id : null;
  const [flow, code] = [randomToken(), mailCode()];
  // The same work and the same answer for an address we don't know. The email goes out afterwards, so its time says nothing either.
  const set = await auth.startFlow(env, { challenge: randomToken(), purpose: "code", person, flow, mail: await mailHash(flow, code), ms: CODE_MS }, now);
  if (person) ctx.waitUntil(send(env, address.address, code, "Here is the code you asked for to sign in:").catch((err) => console.error("sign-in email failed", err && err.code)));
  return { body: { ok: true }, cookies: [set] };
}

export async function verify(request, env, user, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const c = await useTry(request, env, "code", now);
  const right = await sameSecret(await mailHash(c.flow, digits(body.mail, 8) || ""), c.mail_hash);
  // Someone without the emailed code never reaches the app's code, so they can't lock anyone out by guessing it.
  if (!right || !c.person_id) throw wrong();
  await checkCode(env, c.person_id, body.code, now);
  const done = await env.DB.prepare("DELETE FROM challenges WHERE hash = ? RETURNING 1 AS ok").bind(c.hash).first();
  if (!done) throw wrong();
  const token = randomToken();
  await env.DB.batch(await auth.openSession(env, user, c.person_id, token, "code", now));
  return { body: { ok: true, next: "/" }, cookies: [auth.sessionCookie(token)] };
}

// Already signed in, and about to change people, keys or settings: the six digits again.
export async function again(env, user, body, now = Date.now()) {
  await checkCode(env, user.id, body.code, now);
  const token = randomToken();
  // A new session, so that a cookie copied earlier doesn't become a fresh one.
  await env.DB.batch([
    env.DB.prepare("INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at) SELECT ?1, person_id, created_at, ?3, ?3 FROM sessions WHERE hash = ?2").bind(await sha256(token), user.session, now),
    env.DB.prepare("DELETE FROM sessions WHERE hash = ?").bind(user.session),
  ]);
  return { body: { ok: true, next: "/" }, cookies: [auth.sessionCookie(token)] };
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
    who = { id: found.person_id, name: found.name, via: found.token_hash, email: null };
  } else if (user) {
    if (!user.fresh) throw new Refused("Check it’s you again first.", 403);
    const address = normaliseEmail(String(body.email || "").slice(0, 254));
    if (!address) throw new Refused("That doesn’t look like an email address.");
    const { n } = await env.DB.prepare("SELECT COUNT(*) AS n FROM challenges WHERE person_id = ? AND purpose = 'totp' AND expires_at > ?").bind(user.id, now).first();
    if (n >= MAX_MAILS) throw new Refused("That’s enough emails for now. Try again in ten minutes.", 429);
    who = { id: user.id, name: user.name, via: "signed-in", email: await fingerprint(env, `email:${address.normalised}`) };
    if (await env.DB.prepare("SELECT 1 FROM person_identities WHERE hash = ? AND login = 1 AND person_id <> ?").bind(who.email, user.id).first()) throw new Refused("Someone else on the team signs in with that address.");
    const code = mailCode();
    mail = await mailHash(flow, code);
    await send(env, address.address, code, "Here is the code to finish adding your authenticator app:").catch(() => { throw new Refused("The email couldn’t be sent. Check the address and try again.", 502); });
  } else throw new Refused("Sign in first.", 401);
  const secret = newSecret();
  const link = setupLink(secret, who.name);
  const set = await auth.startFlow(env, { challenge: randomToken(), purpose: "totp", person: who.id, via: who.via, flow, secret: await lock(env, who.id, secret), mail, email: who.email, ms: CODE_MS }, now);
  return { body: { key: base32(secret), picture: picture(link) }, cookies: [set] };
}

export async function enrolVerify(request, env, user, body, now = Date.now()) {
  if (!codesOn(env)) throw off();
  const c = await useTry(request, env, "totp", now);
  const signedIn = c.via === "signed-in";
  if (signedIn && (!user || user.id !== c.person_id || !user.fresh)) throw new Refused("Sign in again first.", 401);
  if (signedIn && !(await sameSecret(await mailHash(c.flow, digits(body.mail, 8) || ""), c.mail_hash))) throw wrong();
  const typed = digits(body.code, 6);
  const step = typed && (await stepOf(await unlock(env, c.person_id, c.secret), typed, now));
  if (!step) throw wrong();
  const { DB } = env;
  const steps = signedIn ? [
    DB.prepare("INSERT INTO person_identities (person_id, hash, kind) VALUES (?, ?, 'email') ON CONFLICT DO NOTHING").bind(c.person_id, c.email_hash),
    DB.prepare("UPDATE person_identities SET login = (hash = ?2) WHERE person_id = ?1").bind(c.person_id, c.email_hash),
  ] : await auth.joinSteps(env, c, now);
  const token = randomToken();
  // Saved only if this flow, and the invitation, are still there: both are used up here.
  const holds = `EXISTS (SELECT 1 FROM challenges WHERE hash = ?5)${signedIn ? "" : " AND EXISTS (SELECT 1 FROM invitations WHERE token_hash = ?6)"}`;
  const out = await DB.batch([
    ...steps,
    DB.prepare(`INSERT INTO totp (person_id, secret, last_step, created_at) SELECT p.id, ?2, ?3, ?4 FROM people p WHERE p.id = ?1 AND p.status = 'active' AND ${holds}
      ON CONFLICT(person_id) DO UPDATE SET secret = excluded.secret, last_step = excluded.last_step, created_at = excluded.created_at, used_at = NULL, fails = 0, fails_from = 0`)
      .bind(c.person_id, c.secret, step, now, c.hash, ...(signedIn ? [] : [c.via])),
    ...(signedIn ? [
      // A new app replaces the old one: whoever is signed in elsewhere has to do it again.
      DB.prepare("DELETE FROM sessions WHERE person_id = ? AND hash <> ?").bind(c.person_id, user.session),
    ] : [
      DB.prepare(`INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at) SELECT ?1, person_id, ?3, ?3, ?3 FROM totp WHERE person_id = ?2 AND created_at = ?3 AND secret = ?4`).bind(await sha256(token), c.person_id, now, c.secret),
      DB.prepare("DELETE FROM invitations WHERE person_id = ?").bind(c.person_id),
    ]),
    DB.prepare("DELETE FROM challenges WHERE hash = ?").bind(c.hash),
  ]);
  if (!out[steps.length].meta.changes) throw new Refused("That was used already. Start again.", 403);
  await logStatement(env, { person: c.person_id, kind: "team", action: signedIn ? "totp_added" : "joined", at: now }).run();
  return { body: { ok: true, next: signedIn ? "/account?done=app" : "/" }, cookies: signedIn ? [] : [auth.sessionCookie(token)] };
}
