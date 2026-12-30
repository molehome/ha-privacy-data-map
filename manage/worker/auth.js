// Who is asking. Invitation by email, then a passkey (WebAuthn). No passwords.
import { generateAuthenticationOptions, generateRegistrationOptions, verifyAuthenticationResponse, verifyRegistrationResponse } from "@simplewebauthn/server";
import { b64url, fingerprint, logStatement, newId, randomToken, Refused, sameSecret, setting, sha256, unb64url, line, esc } from "./util.js";
import { normaliseEmail } from "../../site/worker/index.js";

export const IDLE_MS = 60 * 60 * 1000;
export const ABSOLUTE_MS = 12 * 60 * 60 * 1000;
export const FRESH_MS = 15 * 60 * 1000; // managing people, keys and settings needs the passkey again after this
const CHALLENGE_MS = 5 * 60 * 1000;
export const INVITE_MS = 72 * 60 * 60 * 1000;
const MAX_INVITES_PER_DAY = 20;
const MAX_OPEN_CHALLENGES = 1000;
const ALGORITHMS = [-7, -257]; // ES256 and RS256
const SESSION = "__Host-pdm";
const FLOW = "__Host-pdm-flow";
const COOKIE = "Path=/; HttpOnly; Secure; SameSite=Strict";

const rpId = (env) => new URL(env.ORIGIN).hostname;

export function cookie(request, name) {
  for (const part of (request.headers.get("cookie") || "").split(";")) {
    const at = part.indexOf("=");
    if (at > 0 && part.slice(0, at).trim() === name) return part.slice(at + 1).trim();
  }
  return null;
}

// ---------------------------------------------------------------- sessions
const sessionCookie = (token) => `${SESSION}=${token}; Max-Age=${ABSOLUTE_MS / 1000}; ${COOKIE}`;
export const clearCookie = `${SESSION}=; Max-Age=0; ${COOKIE}`;

// The person behind a request, or null. Read from the database every time, so a changed role or a removal counts at once.
export async function whoIs(request, env, now = Date.now()) {
  const token = cookie(request, SESSION);
  if (!token || !/^[\w-]{43}$/.test(token)) return null;
  const hash = await sha256(token);
  const row = await env.DB.prepare(
    `SELECT p.id, p.name, p.role, s.seen_at, s.auth_at FROM sessions s JOIN people p ON p.id = s.person_id
     WHERE s.hash = ?1 AND p.status = 'active' AND s.seen_at > ?2 AND s.created_at > ?3`,
  ).bind(hash, now - IDLE_MS, now - ABSOLUTE_MS).first();
  if (!row) return null;
  if (now - row.seen_at > 60000) {
    await env.DB.batch([
      env.DB.prepare("UPDATE sessions SET seen_at = ? WHERE hash = ?").bind(now, hash),
      env.DB.prepare("UPDATE people SET last_at = ? WHERE id = ?").bind(now, row.id),
    ]);
  }
  return { id: row.id, name: row.name, role: row.role, session: hash, fresh: now - row.auth_at < FRESH_MS };
}

export const signOut = (env, user) => env.DB.prepare("DELETE FROM sessions WHERE hash = ?").bind(user.session).run();

// ---------------------------------------------------------------- challenges
async function startFlow(env, { challenge, purpose, person = null, via = null, name = null }, now) {
  const flow = randomToken();
  const { n } = await env.DB.prepare("SELECT COUNT(*) AS n FROM challenges WHERE expires_at > ?").bind(now).first();
  if (n >= MAX_OPEN_CHALLENGES) throw new Refused("Too many people are signing in right now. Try again in five minutes.", 429);
  await env.DB.batch([
    env.DB.prepare("DELETE FROM challenges WHERE expires_at <= ?").bind(now),
    env.DB.prepare("INSERT INTO challenges (hash, flow_hash, purpose, person_id, via, name, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)")
      .bind(await sha256(challenge), await sha256(flow), purpose, person, via, name, now + CHALLENGE_MS),
  ]);
  return `${FLOW}=${flow}; Max-Age=${CHALLENGE_MS / 1000}; ${COOKIE}`;
}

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
  // Any person at all, even a removed one, means that this has been used.
  const used = (await setting(env, "bootstrap_used")) || (await env.DB.prepare("SELECT 1 FROM people WHERE status <> 'invited' LIMIT 1").first());
  if (used || !env.BOOTSTRAP_TOKEN || String(env.BOOTSTRAP_TOKEN).length < 32 || !(await sameSecret(token, env.BOOTSTRAP_TOKEN)))
    throw new Refused("That code doesn't work, or was used already.", 403);
}

const findInvitation = async (env, token, now) =>
  /^[\w-]{43}$/.test(String(token)) &&
  env.DB.prepare("SELECT i.*, p.name, p.role FROM invitations i JOIN people p ON p.id = i.person_id WHERE i.token_hash = ? AND i.expires_at > ? AND p.status <> 'removed'")
    .bind(await sha256(token), now).first();
export const invitation = findInvitation;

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
    if (!user.fresh) throw new Refused("Use your passkey again first.", 403);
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

export async function registerVerify(request, env, user, body, now = Date.now()) {
  const c = await takeChallenge(request, env, body, "register", now);
  if (c.via === "signed-in" && (!user || user.id !== c.person_id)) throw new Refused("Sign in first.", 401);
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
        WHERE NOT EXISTS (SELECT 1 FROM people WHERE status <> 'invited') AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'bootstrap_used')`).bind(c.person_id, c.name, now),
      DB.prepare("INSERT INTO settings (key, value) SELECT 'bootstrap_used', ?2 WHERE EXISTS (SELECT 1 FROM people WHERE id = ?1) ON CONFLICT(key) DO NOTHING").bind(c.person_id, String(now)),
    );
  } else if (c.via !== "signed-in") {
    const inv = await DB.prepare("SELECT replaces FROM invitations WHERE token_hash = ? AND expires_at > ?").bind(c.via, now).first();
    if (!inv) throw new Refused("This invitation has expired or was used already. Ask for a new one.", 403);
    if (inv.replaces) {
      const mine = "person_id = ?1 AND EXISTS (SELECT 1 FROM invitations WHERE token_hash = ?2)";
      first.push(DB.prepare(`DELETE FROM passkeys WHERE ${mine}`).bind(c.person_id, c.via), DB.prepare(`DELETE FROM sessions WHERE ${mine}`).bind(c.person_id, c.via));
    }
    first.push(DB.prepare("UPDATE people SET status = 'active', last_at = ?3 WHERE id = ?1 AND status <> 'removed' AND EXISTS (SELECT 1 FROM invitations WHERE token_hash = ?2)").bind(c.person_id, c.via, now));
  }
  // The key is saved only if the way in still holds, all in one transaction.
  const allowed = c.via === "signed-in" ? "p.status = 'active'" : c.via === "setup" ? "p.status = 'active' AND p.role = 'owner'"
    : "p.status = 'active' AND EXISTS (SELECT 1 FROM invitations WHERE token_hash = ?7)";
  const args = [key.id, c.person_id, b64url(key.publicKey), key.counter, JSON.stringify(key.transports || []), now];
  await DB.batch([
    ...first,
    DB.prepare(`INSERT INTO passkeys (id, person_id, public_key, counter, transports, created_at)
      SELECT ?1, p.id, ?3, ?4, ?5, ?6 FROM people p WHERE p.id = ?2 AND ${allowed}`).bind(...args, ...(allowed.includes("?7") ? [c.via] : [])),
    ...(c.via === "signed-in" ? [] : [
      DB.prepare(`INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at) SELECT ?1, person_id, ?3, ?3, ?3 FROM passkeys WHERE id = ?2 AND person_id = ?4 AND created_at = ?3`)
        .bind(marker, key.id, now, c.person_id),
      DB.prepare("DELETE FROM invitations WHERE token_hash = ? OR person_id = ?").bind(c.via, c.person_id),
    ]),
  ]);
  const made = await DB.prepare("SELECT 1 FROM passkeys WHERE id = ? AND person_id = ?").bind(key.id, c.person_id).first();
  if (!made) throw new Refused("This invitation has expired or was used already. Ask for a new one.", 403);
  await logStatement(env, { person: c.person_id, kind: "team", action: c.via === "setup" ? "set_up" : c.via === "signed-in" ? "passkey_added" : "joined", at: now }).run();
  return { body: { ok: true, next: c.via === "signed-in" ? "/account" : "/" }, cookies: c.via === "signed-in" ? [] : [sessionCookie(token)] };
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
  await env.DB.batch([
    // Signing in again replaces this browser's session, so an old cookie stops working.
    env.DB.prepare("DELETE FROM sessions WHERE hash = ?").bind(user ? user.session : ""),
    env.DB.prepare("INSERT INTO sessions (hash, person_id, created_at, seen_at, auth_at) SELECT ?1, id, ?3, ?3, ?3 FROM people WHERE id = ?2 AND status = 'active'").bind(await sha256(token), key.person_id, now),
    env.DB.prepare("UPDATE people SET last_at = ? WHERE id = ?").bind(now, key.person_id),
  ]);
  return { body: { ok: true, next: "/" }, cookies: [sessionCookie(token)] };
}

// ---------------------------------------------------------------- invitations
export async function invite(env, by, { name, email, role, person = null }, now = Date.now()) {
  const address = normaliseEmail(email || "");
  if (!address) throw new Refused("That doesn't look like an email address.");
  const { n } = await env.DB.prepare("SELECT COUNT(*) AS n FROM decisions WHERE kind = 'team' AND action IN ('invited', 'new_link') AND at > ?").bind(now - 86400000).first();
  if (n >= MAX_INVITES_PER_DAY) throw new Refused("That's enough invitations for one day.", 429);
  // So that they can't decide on a review sent from this address. Only the fingerprint is kept.
  const hash = await fingerprint(env, `email:${address.normalised}`);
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
    if (!shown) throw new Refused("Give a name.");
    if (!["helper", "editor", "owner"].includes(role)) throw new Refused("Choose a role.");
    steps.push(DB.prepare("INSERT INTO people (id, name, role, status, created_at) VALUES (?, ?, ?, 'invited', ?)").bind(id, shown, role, now));
  }
  await DB.batch([
    ...steps,
    DB.prepare("INSERT INTO person_identities (person_id, hash, kind) VALUES (?, ?, 'email') ON CONFLICT DO NOTHING").bind(id, hash),
    DB.prepare("DELETE FROM invitations WHERE person_id = ?").bind(id),
    DB.prepare("INSERT INTO invitations (token_hash, person_id, replaces, created_at, expires_at) VALUES (?, ?, ?, ?, ?)").bind(await sha256(token), id, person ? 1 : 0, now, now + INVITE_MS),
    logStatement(env, { person: by.id, kind: "team", action: person ? "new_link" : "invited", detail: { who: id, ...(person ? {} : { role }) }, at: now }),
  ]);
  const link = `${env.ORIGIN}/join?t=${token}`;
  try {
    await env.EMAIL.send({
      to: address.address, from: { email: env.FROM_ADDRESS, name: "Privacy Data Map" },
      subject: person ? "A new sign-in link for Privacy Data Map" : `${by.name} invited you to help run Privacy Data Map`,
      text: `Hello ${shown},\n\n${person ? "Use this link to make a new passkey. Your old ones stop working when you do." : `${by.name} would like you to help run Privacy Data Map, as ${role === "helper" ? "a helper" : role === "editor" ? "an editor" : "an owner"}.`}\n\n` +
        `Open this on the device you'll use (it works once, for three days):\n${link}\n\nIf you didn't expect it, ignore it.\n\nWe don't keep your email address.\n${env.SITE_ORIGIN}/privacy/\n`,
      html: `<p>Hello ${esc(shown)},</p><p>${person ? "Use this link to make a new passkey. Your old ones stop working when you do." : `${esc(by.name)} would like you to help run Privacy Data Map.`}</p>` +
        `<p><a href="${esc(link)}">Make your passkey</a></p><p>Open it on the device you'll use. It works once, for three days. If you didn't expect it, ignore it. We don't keep your email address.</p>`,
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
