// Who is asking. Invitation by email, then a passkey (WebAuthn), or an authenticator app with a code by email (codes.js). No passwords.
import { generateAuthenticationOptions, generateRegistrationOptions, verifyAuthenticationResponse, verifyRegistrationResponse } from "@simplewebauthn/server";
import { b64url, fingerprint, logStatement, newId, randomToken, Refused, sameSecret, setting, sha256, unb64url, line, esc } from "./util.js";
import { normaliseEmail } from "../../site/worker/index.js";
import { lockShown, SAVE_SHOWN } from "./totp.js";

export const IDLE_MS = 60 * 60 * 1000;
export const ABSOLUTE_MS = 12 * 60 * 60 * 1000;
const CHALLENGE_MS = 5 * 60 * 1000;
export const INVITE_MS = 72 * 60 * 60 * 1000;
const MAX_INVITES_PER_DAY = 20;
const CHANGE_MS = 10 * 60 * 1000;
export const KNOWN_MS = 180 * 86400000;
const ALGORITHMS = [-7, -257]; // ES256 and RS256
const SESSION = "__Host-pdm";
export const FLOW = "__Host-pdm-flow";
const CHANGE = "__Host-pdm-change";
export const KNOWN = "__Host-pdm-known";
export const COOKIE = "Path=/; HttpOnly; Secure; SameSite=Strict";

const rpId = (env) => new URL(env.ORIGIN).hostname;

const bare = (s) => s.replace(/^[ \t]+/, "").replace(/[ \t]+$/, "");
export function cookie(request, name) {
  for (const part of (request.headers.get("cookie") || "").split(";")) {
    const at = part.indexOf("=");
    // Only spaces and tabs: trim() also takes off characters that would get a cookie past the browser's rules for "__Host-".
    if (at > 0 && bare(part.slice(0, at)) === name) return bare(part.slice(at + 1));
  }
  return null;
}

// ---------------------------------------------------------------- sessions
export const sessionCookie = (token) => `${SESSION}=${token}; Max-Age=${ABSOLUTE_MS / 1000}; ${COOKIE}`;
export const clearCookie = `${SESSION}=; Max-Age=0; ${COOKIE}`;

// Two factors are mandatory, and there is no setting for it. Every way to a session needs both: a passkey opened with a fingerprint,
// face or PIN, or an emailed code and one from an authenticator app. This is the same rule once more, asked on every request.
const HAS_SECOND_FACTOR = "(EXISTS (SELECT 1 FROM passkeys k WHERE k.person_id = p.id) OR EXISTS (SELECT 1 FROM totp t WHERE t.person_id = p.id))";

// The person behind a request, or null. Read from the database every time, so a changed role or a removal counts at once.
export async function whoIs(request, env, now = Date.now()) {
  const token = cookie(request, SESSION);
  if (!token || !/^[\w-]{43}$/.test(token)) return null;
  const hash = await sha256(token);
  const row = await env.DB.prepare(
    `SELECT p.id, p.name, p.role, s.seen_at, s.change_hash, s.change_until FROM sessions s JOIN people p ON p.id = s.person_id
     WHERE s.hash = ?1 AND p.status = 'active' AND s.seen_at > ?2 AND s.created_at > ?3
       AND ${HAS_SECOND_FACTOR}`,
  ).bind(hash, now - IDLE_MS, now - ABSOLUTE_MS).first();
  if (!row) return null;
  if (now - row.seen_at > 60000) {
    await env.DB.batch([
      env.DB.prepare("UPDATE sessions SET seen_at = ? WHERE hash = ?").bind(now, hash),
      env.DB.prepare("UPDATE people SET last_at = ? WHERE id = ?").bind(now, row.id),
    ]);
  }
  const change = cookie(request, CHANGE);
  return {
    id: row.id, name: row.name, role: row.role, session: hash, 
    change: Boolean(change && row.change_hash && row.change_until > now && (await sha256(change)) === row.change_hash),
  };
}

// Changing ways in, people or settings needs more than a session: a second cookie, given only when someone has just joined, or has just used
// their passkey or app again. So a copied session cookie can never be turned into a way in of the thief's own, by a new link or invitation either.
export async function newChange(now) {
  const token = randomToken();
  return { hash: await sha256(token), until: now + CHANGE_MS, cookie: `${CHANGE}=${token}; Max-Age=${CHANGE_MS / 1000}; ${COOKIE}` };
}
// Remembers the browser, for its own allowance of emailed codes.
export async function rememberBrowser(env, request, person, now) {
  const old = cookie(request, KNOWN);
  if (old && (await env.DB.prepare("SELECT 1 FROM known_browsers WHERE hash = ? AND person_id = ? AND created_at > ?").bind(await sha256(old), person, now - KNOWN_MS / 2).first())) return [];
  const token = randomToken();
  await env.DB.prepare("INSERT INTO known_browsers (hash, person_id, created_at) VALUES (?, ?, ?)").bind(await sha256(token), person, now).run();
  return [`${KNOWN}=${token}; Max-Age=${KNOWN_MS / 1000}; ${COOKIE}`];
}

export const signOut = (env, user) => env.DB.prepare("DELETE FROM sessions WHERE hash = ?").bind(user.session).run();

// ---------------------------------------------------------------- challenges
export async function startFlow(env, { challenge, purpose, person = null, via = null, name = null, flow = randomToken(), secret = null, mail = null, email = null, login = null, shown = null, ms = CHALLENGE_MS }, now) {
  // No limit for everybody together: one computer could fill it and keep everyone out. Each connection has its own (index.js).
  await env.DB.batch([
    env.DB.prepare("DELETE FROM challenges WHERE expires_at <= ?").bind(now),
    env.DB.prepare("INSERT INTO challenges (hash, flow_hash, purpose, person_id, via, name, secret, mail_hash, email_hash, login_hash, shown, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
      .bind(await sha256(challenge), await sha256(flow), purpose, person, via, name, secret, mail, email, login, shown, now + ms),
  ]);
  return flowCookie(flow, ms);
}
export const flowCookie = (flow, ms) => `${FLOW}=${flow}; Max-Age=${ms / 1000}; ${COOKIE}`;

// Takes a challenge out of the database, whatever happens next: it can't be tried twice.
async function takeChallenge(request, env, response, purpose, now) {
  let sent;
  try {
    sent = JSON.parse(new TextDecoder().decode(unb64url(response.response.clientDataJSON))).challenge;
  } catch {
    throw new Refused("Your browser's answer couldn't be read. Try again.");
  }
  const flow = cookie(request, FLOW);
  if (typeof sent !== "string" || !flow) throw new Refused("That took too long. Try again.");
  const row = await env.DB.prepare("DELETE FROM challenges WHERE hash = ?1 AND flow_hash = ?2 AND purpose = ?3 RETURNING *")
    .bind(await sha256(sent), await sha256(flow), purpose).first();
  if (!row || row.expires_at <= now) throw new Refused("That took too long, or was used already. Try again.");
  return { ...row, challenge: sent };
}

// ---------------------------------------------------------------- the first owner, once
async function checkBootstrap(env, token) {
  // Only while there is no owner, and never twice: starting again takes a change in the database by hand (docs/MANAGE.md, "Going back").
  const used = (await setting(env, "bootstrap_used")) || (await env.DB.prepare("SELECT 1 FROM people WHERE status = 'active' AND role = 'owner' LIMIT 1").first());
  if (used || !env.BOOTSTRAP_TOKEN || String(env.BOOTSTRAP_TOKEN).length < 32 || !(await sameSecret(token, env.BOOTSTRAP_TOKEN)))
    throw new Refused("That code doesn't work, or was used already.", 403);
}

const findInvitation = async (env, token, now) =>
  /^[\w-]{43}$/.test(String(token)) &&
  env.DB.prepare("SELECT i.*, p.name, p.role FROM invitations i JOIN people p ON p.id = i.person_id WHERE i.token_hash = ? AND i.expires_at > ? AND p.status <> 'removed'")
    .bind(await sha256(token), now).first();
export const invitation = findInvitation;
// Whether the page for the first owner should exist at all.
export const setupOpen = async (env) => String(env.BOOTSTRAP_TOKEN || "").length >= 32 && !(await setting(env, "bootstrap_used"))
  && !(await env.DB.prepare("SELECT 1 FROM people WHERE status = 'active' AND role = 'owner' LIMIT 1").first());

// ---------------------------------------------------------------- making a passkey
export async function registerOptions(request, env, user, body, now = Date.now()) {
  let who;
  if (body.setup !== undefined) {
    await checkBootstrap(env, body.setup);
    const name = line(body.name, 60);
    if (!name) throw new Refused("Say what to call you.");
    who = { person: newId(), name, via: "setup" };
  } else if (body.invite !== undefined) {
    const found = await findInvitation(env, body.invite, now);
    if (!found) throw new Refused("This invitation has expired or was used already. Ask for a new one.", 403);
    who = { person: found.person_id, name: found.name, via: found.token_hash };
  } else if (user) {
    if (!user.change) throw new Refused("Check it’s you again first.", 403);
    who = { person: user.id, name: user.name, via: "signed-in" };
  } else throw new Refused("Sign in first.", 401);

  const { results } = await env.DB.prepare("SELECT id FROM passkeys WHERE person_id = ?").bind(who.person).all();
  const options = await generateRegistrationOptions({
    rpName: "Privacy Data Map management", rpID: rpId(env), userName: who.name, userDisplayName: who.name,
    userID: new TextEncoder().encode(who.person), attestationType: "none", supportedAlgorithmIDs: ALGORITHMS,
    excludeCredentials: who.via === "signed-in" ? results : [],
    authenticatorSelection: { residentKey: "required", userVerification: "required" }, timeout: CHALLENGE_MS,
  });
  const flow = await startFlow(env, { challenge: options.challenge, purpose: "register", person: who.person, via: who.via, name: who.via === "setup" ? who.name : null }, now);
  return { body: options, cookies: [flow] };
}

// What using an invitation does, whichever way in the person chooses. Goes in the same transaction as saving that way in.
export async function joinSteps(env, c, now) {
  const { DB } = env;
  const inv = await DB.prepare("SELECT replaces, login_hash FROM invitations WHERE token_hash = ? AND expires_at > ?").bind(c.via, now).first();
  if (!inv) throw new Refused("This invitation has expired or was used already. Ask for a new one.", 403);
  const still = "EXISTS (SELECT 1 FROM invitations WHERE token_hash = ?2)";
  const steps = inv.replaces ? ["passkeys", "totp", "sessions", "known_browsers"].map((t) => DB.prepare(`DELETE FROM ${t} WHERE person_id = ?1 AND ${still}`).bind(c.person_id, c.via)) : [];
  // They opened the link, so the address is theirs: codes for signing in may go there, and nowhere else.
  steps.push(
    DB.prepare(`UPDATE people SET status = 'active', last_at = ?3, login_hash = ?4 WHERE id = ?1 AND status <> 'removed' AND ${still}`).bind(c.person_id, c.via, now, inv.login_hash),
  );
  return steps;
}

// Two people can't sign in with one address: a code for one would be a code for the other.
export async function saveWay(env, steps) {
  try {
    return await env.DB.batch(steps);
  } catch (err) {
    if (/UNIQUE constraint failed.*login_hash/i.test(String(err && err.message))) throw new Refused("Someone else on the team signs in with that address.", 409);
    throw err;
  }
}

export async function registerVerify(request, env, user, body, now = Date.now()) {
  const c = await takeChallenge(request, env, body, "register", now);
  if (c.via === "signed-in" && (!user || user.id !== c.person_id || !user.change)) throw new Refused("Sign in first.", 401);
  let info;
  try {
    const done = await verifyRegistrationResponse({
      response: body, expectedChallenge: c.challenge, expectedOrigin: env.ORIGIN, expectedRPID: rpId(env),
      requireUserVerification: true, supportedAlgorithmIDs: ALGORITHMS,
    });
    if (!done.verified) throw new Error("not verified");
    info = done.registrationInfo;
  } catch (err) {
    console.warn("passkey refused:", err && err.message);
    throw new Refused("That passkey couldn't be checked. Try again.");
  }
  const key = info.credential;
  const token = randomToken();
  const marker = await sha256(token);
  const { DB } = env;
  const first = [];
  if (c.via === "setup") {
    // One statement decides: the first owner exists only if nobody did.
    first.push(
      DB.prepare(`INSERT INTO people (id, name, role, status, created_at, last_at) SELECT ?1, ?2, 'owner', 'active', ?3, ?3
        WHERE NOT EXISTS (SELECT 1 FROM people WHERE status = 'active' AND role = 'owner') AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'bootstrap_used')`).bind(c.person_id, c.name, now),
      DB.prepare("INSERT INTO settings (key, value) SELECT 'bootstrap_used', ?2 WHERE EXISTS (SELECT 1 FROM people WHERE id = ?1) ON CONFLICT(key) DO NOTHING").bind(c.person_id, String(now)),
    );
  } else if (c.via !== "signed-in") {
    first.push(...(await joinSteps(env, c, now)));
  }
  // The key is saved only if the way in still holds, all in one transaction.
  const allowed = c.via === "signed-in" ? "p.status = 'active'" : c.via === "setup" ? "p.status = 'active' AND p.role = 'owner'"
    : "p.status = 'active' AND EXISTS (SELECT 1 FROM invitations WHERE token_hash = ?7)";
  const args = [key.id, c.person_id, b64url(key.publicKey), key.counter, JSON.stringify(key.transports || []), now];
  const change = await newChange(now);
  await saveWay(env, [
    ...first,
    DB.prepare(`INSERT INTO passkeys (id, person_id, public_key, counter, transports, created_at)
      SELECT ?1, p.id, ?3, ?4, ?5, ?6 FROM people p WHERE p.id = ?2 AND ${allowed}`).bind(...args, ...(allowed.includes("?7") ? [c.via] : [])),
    ...(c.via === "signed-in" ? [] : [
      DB.prepare(`INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at, change_hash, change_until) SELECT ?1, person_id, ?3, ?3, ?3, ?5, ?6 FROM passkeys WHERE id = ?2 AND person_id = ?4 AND created_at = ?3`)
        .bind(marker, key.id, now, c.person_id, change.hash, change.until),
      DB.prepare("DELETE FROM invitations WHERE token_hash = ? OR person_id = ?").bind(c.via, c.person_id),
    ]),
  ]);
  const made = await DB.prepare("SELECT 1 FROM passkeys WHERE id = ? AND person_id = ?").bind(key.id, c.person_id).first();
  if (!made) throw new Refused("This invitation has expired or was used already. Ask for a new one.", 403);
  await logStatement(env, { person: c.person_id, kind: "team", action: c.via === "setup" ? "set_up" : c.via === "signed-in" ? "passkey_added" : "joined", at: now }).run();
  return { body: { ok: true, next: c.via === "signed-in" ? "/account" : "/" }, cookies: c.via === "signed-in" ? [] : [sessionCookie(token), change.cookie, ...(await rememberBrowser(env, request, c.person_id, now))] };
}

// ---------------------------------------------------------------- signing in
export async function signinOptions(request, env, now = Date.now()) {
  // The same answer for everyone: it says nothing about who has an account.
  const options = await generateAuthenticationOptions({ rpID: rpId(env), userVerification: "required", timeout: CHALLENGE_MS });
  return { body: options, cookies: [await startFlow(env, { challenge: options.challenge, purpose: "signin" }, now)] };
}

export async function signinVerify(request, env, user, body, now = Date.now()) {
  const c = await takeChallenge(request, env, body, "signin", now);
  const no = () => new Refused("That passkey isn't one we know. Ask the owner for a new link if you've lost yours.", 403);
  const key = typeof body.id === "string" && (await env.DB.prepare(
    "SELECT k.* FROM passkeys k JOIN people p ON p.id = k.person_id WHERE k.id = ? AND p.status = 'active'").bind(body.id).first());
  if (!key) throw no();
  let info;
  try {
    const handle = body.response.userHandle;
    if (handle && new TextDecoder().decode(unb64url(handle)) !== key.person_id) throw new Error("another person's key");
    const done = await verifyAuthenticationResponse({
      response: body, expectedChallenge: c.challenge, expectedOrigin: env.ORIGIN, expectedRPID: rpId(env), requireUserVerification: true,
      credential: { id: key.id, publicKey: unb64url(key.public_key), counter: key.counter, transports: JSON.parse(key.transports) },
    });
    if (!done.verified) throw new Error("not verified");
    info = done.authenticationInfo;
  } catch (err) {
    // A sign count that goes backwards ends up here too: it can mean a copied key.
    console.warn("sign-in refused:", err && err.message);
    throw no();
  }
  const token = randomToken();
  // Two sign-ins at the same moment can't both use one count.
  const used = await env.DB.prepare("UPDATE passkeys SET counter = ?2, used_at = ?3 WHERE id = ?1 AND (counter < ?2 OR (counter = 0 AND ?2 = 0))").bind(key.id, info.newCounter, now).run();
  if (!used.meta.changes) throw no();
  // Someone who was signed in and used it again is about to change something.
  const change = user?.id === key.person_id ? await newChange(now) : null;
  const opened = await env.DB.batch(await openSession(env, user, key.person_id, token, "passkey", now, change, { sql: "EXISTS (SELECT 1 FROM passkeys WHERE person_id = ?2 AND id = ?4)", value: key.id }));
  if (!opened[1].meta.changes) throw no();
  return { body: { ok: true, next: "/" }, cookies: [sessionCookie(token), ...(change ? [change.cookie] : []), ...(await rememberBrowser(env, request, key.person_id, now))] };
}

// `way`: the passkey or app that was used still has to be there at this very moment. It may just have been removed.
export async function openSession(env, user, person, token, how, now, change, way) {
  const { DB } = env;
  const hash = await sha256(token);
  return [
    // Signing in again replaces this browser's session, so an old cookie stops working.
    DB.prepare("DELETE FROM sessions WHERE hash = ?").bind(user ? user.session : ""),
    DB.prepare(`INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at, change_hash, change_until) SELECT ?1, id, ?3, ?3, ?3, ?5, ?6 FROM people WHERE id = ?2 AND status = 'active' AND ${way.sql}`)
      .bind(hash, person, now, way.value, change?.hash || null, change?.until || 0),
    DB.prepare("UPDATE people SET last_at = ? WHERE id = ?").bind(now, person),
    DB.prepare("INSERT INTO signins (person_id, at, how) SELECT person_id, ?2, ?3 FROM sessions WHERE hash = ?1").bind(hash, now, how),
  ];
}

// ---------------------------------------------------------------- taking a way in away
// One always stays, decided inside the change itself. Whoever used the one that goes is signed out everywhere else.
const WAYS = "(SELECT COUNT(*) FROM passkeys WHERE person_id = ?1) + (SELECT COUNT(*) FROM totp WHERE person_id = ?1)";
export async function removeWay(env, user, { passkey = null }, now = Date.now()) {
  const { DB } = env;
  // All in one: whoever is signing in with it at this moment either comes before this, and is signed out, or finds it gone.
  const left = passkey ? "NOT EXISTS (SELECT 1 FROM passkeys WHERE person_id = ?1 AND id = ?2)" : "NOT EXISTS (SELECT 1 FROM totp WHERE person_id = ?1)";
  const args = passkey ? [user.id, passkey] : [user.id];
  const at = `?${args.length + 1}`;
  const [gone] = await DB.batch([
    passkey ? DB.prepare(`DELETE FROM passkeys WHERE person_id = ?1 AND id = ?2 AND ${WAYS} > 1`).bind(user.id, passkey)
      : DB.prepare(`DELETE FROM totp WHERE person_id = ?1 AND ${WAYS} > 1`).bind(user.id),
    DB.prepare(`DELETE FROM sessions WHERE person_id = ?1 AND hash <> ${at} AND ${left}`).bind(...args, user.session),
    DB.prepare(`DELETE FROM challenges WHERE person_id = ?1 AND ${left}`).bind(...args),
  ]);
  if (!gone.meta.changes) throw new Refused("That’s your only way in. Add another one first.", 409);
  await logStatement(env, { person: user.id, kind: "team", action: passkey ? "passkey_removed" : "totp_removed", at: now }).run();
}
export const signOutElsewhere = (env, user) => env.DB.prepare("DELETE FROM sessions WHERE person_id = ? AND hash <> ?").bind(user.id, user.session).run();

// ---------------------------------------------------------------- addresses
// Only plain letters: some others turn into them, and would then be someone else's address.
export function readAddress(text) {
  const typed = String(text ?? "").trim().slice(0, 254);
  const address = /^[\x21-\x7e]+$/.test(typed) ? normaliseEmail(typed) : null;
  if (!address) throw new Refused("That doesn’t look like an email address.", 400, { field: "email" });
  return address;
}
// For signing in, the exact address counts. "hal+x@" is the same reviewer as "hal@", but it can be another mailbox.
export const loginHash = (env, address) => fingerprint(env, `login:${address.address.toLowerCase()}`);

// ---------------------------------------------------------------- invitations
export async function invite(env, by, { name, email, role, person = null }, now = Date.now()) {
  const address = readAddress(email);
  const { n } = await env.DB.prepare("SELECT COUNT(*) AS n FROM decisions WHERE kind = 'team' AND action IN ('invited', 'new_link') AND at > ?").bind(now - 86400000).first();
  if (n >= MAX_INVITES_PER_DAY) throw new Refused("That's enough invitations for one day.", 429);
  // So that they can't decide on a review sent from this address.
  const hash = await fingerprint(env, `email:${address.normalised}`);
  const login = await loginHash(env, address);
  if (await env.DB.prepare("SELECT 1 FROM people WHERE login_hash = ?1 AND id <> ?2 UNION SELECT 1 FROM invitations WHERE login_hash = ?1 AND person_id <> ?2 AND expires_at > ?3").bind(login, person || "", now).first())
    throw new Refused("Someone else on the team has that address.", 409);
  const token = randomToken();
  const { DB } = env;
  const id = person || newId();
  let shown = name;
  const steps = [];
  if (person) {
    const found = await DB.prepare("SELECT name, status FROM people WHERE id = ? AND status <> 'removed'").bind(person).first();
    if (!found) throw new Refused("That person isn't on the team any more.", 404);
    shown = found.name;
  } else {
    shown = line(name, 60);
    if (!shown) throw new Refused("Give a name.", 400, { field: "name" });
    if (!["helper", "editor", "owner"].includes(role)) throw new Refused("Choose a role.");
    steps.push(DB.prepare("INSERT INTO people (id, name, role, status, created_at) VALUES (?, ?, ?, 'invited', ?)").bind(id, shown, role, now));
  }
  await DB.batch([
    ...steps,
    DB.prepare(`INSERT INTO person_identities (person_id, hash, kind, shown) VALUES (?, ?, 'email', ?) ${SAVE_SHOWN}`).bind(id, hash, await lockShown(env, id, hash, address.address)),
    DB.prepare("DELETE FROM invitations WHERE person_id = ?").bind(id),
    DB.prepare("INSERT INTO invitations (token_hash, person_id, replaces, login_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)").bind(await sha256(token), id, person ? 1 : 0, login, now, now + INVITE_MS),
    logStatement(env, { person: by.id, kind: "team", action: person ? "new_link" : "invited", detail: { who: id, ...(person ? {} : { role }) }, at: now }),
  ]);
  const link = `${env.ORIGIN}/join?t=${token}`;
  try {
    await env.EMAIL.send({
      to: address.address, from: { email: env.FROM_ADDRESS, name: "Privacy Data Map" },
      subject: person ? "A new sign-in link for Privacy Data Map" : `${by.name} invited you to help run Privacy Data Map`,
      text: `Hello ${shown},\n\n${person ? "Use this link to make a new way in. Your old passkeys and authenticator app stop working when you do." : `${by.name} would like you to help run Privacy Data Map, as ${role === "helper" ? "a helper" : role === "editor" ? "an editor" : "an owner"}.`}\n\n` +
        `Open this on the device you'll use (it works once, for three days):\n${link}\n\nIf you didn't expect it, ignore it.\n\nWe keep your email address encrypted, and only you can see it on the page. The email service's delivery log keeps it for 31 days.\n${env.SITE_ORIGIN}/privacy/#team\n`,
      html: `<p>Hello ${esc(shown)},</p><p>${person ? "Use this link to make a new way in. Your old passkeys and authenticator app stop working when you do." : `${esc(by.name)} would like you to help run Privacy Data Map.`}</p>` +
        `<p><a href="${esc(link)}">Choose how you'll sign in</a></p><p>Open it on the device you'll use. It works once, for three days. If you didn't expect it, ignore it. We keep your email address encrypted, and only you can see it on the page. The email service’s delivery log keeps it for 31 days.</p>`,
    });
  } catch (err) {
    console.error("invitation email failed", err && err.code);
    await DB.batch([
      DB.prepare("DELETE FROM invitations WHERE person_id = ?").bind(id),
      ...(person ? [] : [DB.prepare("DELETE FROM person_identities WHERE person_id = ?").bind(id), DB.prepare("DELETE FROM people WHERE id = ? AND status = 'invited'").bind(id)]),
    ]);
    throw new Refused("The email couldn't be sent. Check the address and try again.", 502);
  }
  return id;
}
