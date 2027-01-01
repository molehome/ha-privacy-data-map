// The list of work: what comes in, who has it, and what happens when a machine stops half-way.
//
//   new -> preparing (Claude) -> needs_decision -> approved -> publishing (GitHub) -> done
//   A person can decide in any of the first three, so nothing waits for Claude. "failed" is with a person too.
//
// WIRED: syncReview() from the site's hook (once MANAGE_HOOK is on), intake() from GitHub's webhook, reconcile() nightly,
//   tick() every ten minutes.
// WAITS FOR LAUNCH: all of it, because nothing here is deployed. And "changed_answer" has no sender yet: whatever
//   re-reads the policies should call intake() with it (docs/MANAGE.md, "Not built").
import { baseDomain, DAY, isHttps, kbData, logStatement, newId, own, parse, sha256, siteJson } from "./util.js";

export const CLAIM_MS = 24 * 60 * 60 * 1000;
export const AI_LEASE_MS = 14 * 60 * 1000;
export const PUBLISH_LEASE_MS = 2 * 60 * 60 * 1000;
export const MAX_ATTEMPTS = 3;
export const DECIDABLE = "('new', 'preparing', 'needs_decision', 'failed')";
const DOMAIN_KEY = /^[a-z0-9_]{1,64}(@(eu|gb|us|ca|au))?$/;

export const disputed = (answers) => Object.keys(answers).filter((id) => answers[id] === "no" || answers[id] === "missing");
// Trust comes from what someone has sent, not from who they say they are: three reviews that stand, and nothing turned down.
export const TRUST_AFTER = 3;
export async function recordOf(env, hash) {
  const [sent, no] = await Promise.all([
    env.DB.prepare("SELECT answers FROM reviews WHERE reviewer_hash = ? AND source = 'github' AND status = 'confirmed'").bind(hash).all(),
    env.DB.prepare(`SELECT (SELECT COUNT(*) FROM withdrawn WHERE by_maintainer = 1 AND reviewer_hash = ?1)
      + (SELECT COUNT(*) FROM work_items WHERE kind = 'first_pr' AND subject_hash = ?1 AND json_extract(result, '$.action') = 'reject') AS n`).bind(hash).first(),
  ]);
  const accepted = sent.results.filter((r) => !disputed(parse(r.answers)).length).length;
  return { accepted, rejected: no.n, enough: accepted >= TRUST_AFTER && no.n === 0 };
}
export const serversOf = (review) => parse(review.servers, null); // the column comes with reviews by pull request

// Adds one thing to do, or starts it again if it is newer than what we have. Anything else changes nothing.
export async function intake(env, { kind, source, ref, version, domain = "", subject = null, payload = {} }, now = Date.now()) {
  if (domain && !DOMAIN_KEY.test(domain)) throw new Error("not an entry");
  const done = await env.DB.prepare(
    `INSERT INTO work_items (id, kind, source, ref, version, domain, state, created_at, updated_at, subject_hash, payload)
     VALUES (?1, ?2, ?3, ?4, ?5, ?6, 'new', ?7, ?7, ?8, ?9)
     ON CONFLICT(source, ref) DO UPDATE SET kind = excluded.kind, version = excluded.version, domain = excluded.domain, state = 'new', updated_at = excluded.updated_at,
       claimed_by = NULL, lease = NULL, lease_until = NULL, attempts = 0, op = NULL, first_by = NULL, decided_by = NULL, problem = NULL, result = '{}',
       subject_hash = excluded.subject_hash, payload = excluded.payload
     WHERE excluded.version > work_items.version OR (excluded.version = work_items.version AND excluded.kind <> work_items.kind)`,
  ).bind(newId(), kind, source, ref, version, domain, now, subject, JSON.stringify(payload)).run();
  return done.meta.changes > 0;
}

// Whatever it was, it is gone at its source or dealt with elsewhere. What was decided still goes to GitHub (publish.js).
const settle = (env, source, ref, why, now) => env.DB.prepare(
  `UPDATE work_items SET state = 'done', claimed_by = NULL, lease = NULL, lease_until = NULL, result = json_object('action', ?3), updated_at = ?4
   WHERE source = ?1 AND ref = ?2 AND state IN ${DECIDABLE}`).bind(source, ref, why, now).run();

// What a review needs from us, if anything. Reads it from the database: the caller only says which one.
export async function syncReview(env, id, now = Date.now()) {
  const r = await env.DB.prepare("SELECT * FROM reviews WHERE id = ? AND status IN ('confirmed', 'held')").bind(id).first();
  if (!r) {
    await settle(env, "review", id, "gone", now);
    await settle(env, "servers", id, "gone", now);
    return;
  }
  const answers = parse(r.answers);
  const settled = await env.DB.prepare("SELECT 1 FROM dispute_analysis WHERE review_id = ? AND settled_at IS NOT NULL AND review_at = ?").bind(id, r.confirmed_at).first();
  let kind = null;
  if (disputed(answers).length) kind = "dispute";
  else if (r.status === "held" && r.held_reason !== "servers") kind = "held";
  else if (r.status === "confirmed" && String(r.comment || "").trim() && !Object.values(answers).includes("fixed") && !settled) kind = "comment";
  if (kind) {
    const changed = await intake(env, { kind, source: "review", ref: id, version: r.confirmed_at, domain: r.domain }, now);
    // The reviewer changed it after we accepted wording for it: that no longer stands.
    if (changed) await env.DB.prepare("UPDATE dispute_analysis SET wording = NULL, accepted_at = NULL WHERE review_id = ? AND review_at <> ?").bind(id, r.confirmed_at).run();
  } else {
    // Not while its correction is being published: that is what makes a dispute stop being one.
    await env.DB.prepare(`UPDATE work_items SET state = 'done', result = json_remove(result, '$.guidance'), updated_at = ?2 WHERE source = 'review' AND ref = ?1 AND state IN ${DECIDABLE}`).bind(id, now).run();
  }
  if (serversOf(r)?.verdict === "doesnt_fit") await intake(env, { kind: "servers", source: "servers", ref: id, version: r.confirmed_at, domain: r.domain }, now);
  else await settle(env, "servers", id, "changed", now);
}

// The same address, whatever the end of it looks like.
const address = (url) => { try { const u = new URL(url); return `${u.host}${u.pathname.replace(/\/+$/, "")}${u.search}`; } catch { return url; } };
// Whether we cite this page already, in any region's policy.
export const cited = (entries, domain, url) => Object.entries(entries).some(([key, e]) => baseDomain(key) === baseDomain(domain) && e.policies.some((p) => address(p.url) === address(url)));

// Nightly: everything there is, compared with what we have. So a missed message costs a day at most.
export async function reconcile(env, now = Date.now()) {
  const { entries } = await kbData(env);
  const { results: reviews } = await env.DB.prepare("SELECT id FROM reviews WHERE status IN ('confirmed', 'held')").all();
  for (const r of reviews) await syncReview(env, r.id, now);
  const { results: gone } = await env.DB.prepare("SELECT DISTINCT ref FROM work_items WHERE source IN ('review', 'servers') AND state <> 'done' AND ref NOT IN (SELECT id FROM reviews)").all();
  for (const g of gone) await syncReview(env, g.ref, now);

  const { results: requests } = await env.DB.prepare("SELECT domain, count, first_at FROM requests").all();
  for (const r of requests) {
    if (own(entries, r.domain)) await settle(env, "request", r.domain, "published", now);
    else await intake(env, { kind: "new_entry", source: "request", ref: r.domain, version: r.first_at, domain: r.domain }, now);
  }
  const { results: links } = await env.DB.prepare("SELECT domain, url, MIN(created_at) AS at FROM policy_submissions GROUP BY domain, url").all();
  for (const l of links) {
    if (!isHttps(l.url)) continue;
    const ref = `${l.domain}|${(await sha256(l.url)).slice(0, 16)}`;
    if (cited(entries, l.domain, l.url)) await settle(env, "link", ref, "published", now); // the entry was made from it
    else await intake(env, { kind: "new_entry", source: "link", ref, version: l.at, domain: l.domain, payload: { url: l.url } }, now);
  }
  // Guidance about an entry that has changed since is no use either. And what failed gets another chance each day.
  const { results: guided } = await env.DB.prepare(`SELECT id, domain, json_extract(result, '$.guidance.entry_hash') AS hash, json_type(result, '$.guidance') AS there FROM work_items
    WHERE state IN ${DECIDABLE} AND (json_type(result, '$.guidance') IS NOT NULL OR json_extract(result, '$.guide_tries') > 0)`).all();
  for (const g of guided) if (!g.there || g.hash !== (own(entries, g.domain)?.hash || null)) await env.DB.prepare(`UPDATE work_items SET result = json_remove(result, '$.guidance', '$.guide_tries') WHERE id = ? AND state IN ${DECIDABLE}`).bind(g.id).run();
  // An analysis of an entry that has changed since is no use: write it again.
  const live = await siteJson(env, "/data/kb.json");
  if (live) {
    const { results: read } = await env.DB.prepare(`SELECT w.id, w.domain, a.entry_hash FROM work_items w JOIN dispute_analysis a ON a.review_id = w.ref
      WHERE w.source = 'review' AND w.state = 'needs_decision' AND a.settled_at IS NULL`).all();
    for (const w of read) {
      if (own(live, w.domain) && live[w.domain].hash !== w.entry_hash) await env.DB.prepare("UPDATE work_items SET state = 'new', attempts = 0 WHERE id = ? AND state = 'needs_decision'").bind(w.id).run();
    }
  }
  await cleanup(env, now);
}

async function cleanup(env, now) {
  const { DB } = env;
  await DB.batch([
    DB.prepare("DELETE FROM sessions WHERE created_at < ? OR seen_at < ?").bind(now - DAY, now - DAY),
    DB.prepare("DELETE FROM challenges WHERE expires_at < ?").bind(now),
    DB.prepare("DELETE FROM signins WHERE at < ?").bind(now - 90 * DAY),
    DB.prepare("DELETE FROM known_browsers WHERE created_at < ?").bind(now - 180 * DAY),
    DB.prepare("DELETE FROM invitations WHERE expires_at < ?").bind(now - 7 * DAY),
    DB.prepare("DELETE FROM webhook_seen WHERE at < ?").bind(now - 30 * DAY),
    // The history keeps what was decided. The rest goes, notes included, 90 days after it is done.
    DB.prepare("DELETE FROM recommendations WHERE item_id IN (SELECT id FROM work_items WHERE state = 'done' AND updated_at < ?)").bind(now - 90 * DAY),
    DB.prepare("UPDATE work_items SET payload = '{}', result = '{}', subject_hash = NULL WHERE state = 'done' AND updated_at < ?").bind(now - 90 * DAY),
    DB.prepare("DELETE FROM recommendations WHERE item_id IN (SELECT id FROM work_items WHERE source IN ('review', 'servers') AND ref NOT IN (SELECT id FROM reviews))"),
    DB.prepare("DELETE FROM dispute_analysis WHERE review_id NOT IN (SELECT id FROM reviews)"),
  ]);
}

// Leases that ran out. Three tries, then a person looks.
export async function expireLeases(env, now = Date.now()) {
  const { DB } = env;
  await DB.batch([
    DB.prepare("UPDATE work_items SET claimed_by = NULL, lease_until = NULL WHERE claimed_by IS NOT NULL AND lease_until <= ?").bind(now),
    DB.prepare(`UPDATE work_items SET state = CASE WHEN attempts >= ?2 THEN 'needs_decision' ELSE 'new' END,
      problem = CASE WHEN attempts >= ?2 THEN 'Claude couldn''t prepare this after three tries.' ELSE problem END, lease = NULL, lease_until = NULL
      WHERE state = 'preparing' AND lease_until <= ?1`).bind(now, MAX_ATTEMPTS),
    DB.prepare(`UPDATE work_items SET state = CASE WHEN attempts >= ?2 THEN 'failed' ELSE 'approved' END,
      problem = CASE WHEN attempts >= ?2 THEN 'It couldn''t be published after three tries.' ELSE problem END, lease = NULL, lease_until = NULL
      WHERE state = 'publishing' AND lease_until <= ?1`).bind(now, MAX_ATTEMPTS),
  ]);
}

// ---------------------------------------------------------------- people
const MAX_HELPER_CLAIMS = 5;
export async function claim(env, user, id, now = Date.now()) {
  const over = user.role === "helper" ? `AND (SELECT COUNT(*) FROM work_items o WHERE o.claimed_by = ?2 AND o.lease_until > ?4 AND o.id <> ?1) < ${MAX_HELPER_CLAIMS} AND (claimed_by IS NULL OR claimed_by <> ?2)`
    : "";
  const helpers = user.role === "helper" ? "" : "OR EXISTS (SELECT 1 FROM people h WHERE h.id = work_items.claimed_by AND h.role = 'helper')";
  const done = await env.DB.prepare(`UPDATE work_items SET claimed_by = ?2, lease_until = ?3 WHERE id = ?1 AND state IN ('new', 'needs_decision', 'failed') AND (claimed_by IS NULL OR claimed_by = ?2 OR lease_until <= ?4 ${helpers}) ${over}`)
    .bind(id, user.id, now + CLAIM_MS, now).run();
  if (done.meta.changes) await logItem(env, user, id, "claimed", "", now);
  return done.meta.changes > 0;
}

export async function passOn(env, user, id, reason, now = Date.now()) {
  const done = await env.DB.prepare("UPDATE work_items SET claimed_by = NULL, lease_until = NULL WHERE id = ? AND claimed_by = ?").bind(id, user.id).run();
  if (done.meta.changes) await logItem(env, user, id, "passed_on", reason, now);
  return done.meta.changes > 0;
}

async function logItem(env, user, id, action, reason, now) {
  const item = await env.DB.prepare("SELECT kind, domain FROM work_items WHERE id = ?").bind(id).first();
  await logStatement(env, { person: user.id, item: id, kind: item.kind, domain: item.domain, action, reason, at: now }).run();
}

// ---------------------------------------------------------------- Claude
// Hands out the oldest piece of new work, once. A person's claim keeps Claude off it.
// `have`: entries that exist. A link for one of those gets guidance only, and no draft of a new entry.
export function leaseForAi(env, kinds, have, now = Date.now()) {
  return env.DB.prepare(
    `UPDATE work_items SET state = 'preparing', lease = ?1, lease_until = ?2, attempts = attempts + 1
     WHERE id = (SELECT id FROM work_items WHERE state = 'new' AND attempts < ?3 AND claimed_by IS NULL AND kind IN (SELECT value FROM json_each(?4))
       AND (kind <> 'new_entry' OR (json_extract(payload, '$.url') IS NOT NULL AND domain NOT IN (SELECT value FROM json_each(?5)))) ORDER BY attempts, created_at LIMIT 1) RETURNING *`,
  ).bind(newId(), now + AI_LEASE_MS, MAX_ATTEMPTS, JSON.stringify(kinds), JSON.stringify(have)).first();
}

// Hands out the oldest item without guidance, once. Not while an analysis or a draft is still to come, because guidance
// builds on those. Someone's claim doesn't matter: they are the one who needs it.
export function leaseForGuidance(env, prepared, have, now = Date.now()) {
  return env.DB.prepare(
    `UPDATE work_items SET result = json_set(result, '$.guiding', ?1, '$.guide_tries', COALESCE(json_extract(result, '$.guide_tries'), 0) + 1)
     WHERE id = (SELECT id FROM work_items WHERE json_type(result, '$.guidance') IS NULL AND COALESCE(json_extract(result, '$.guide_tries'), 0) < ?3 AND COALESCE(json_extract(result, '$.guiding'), 0) <= ?2
       AND (state IN ('needs_decision', 'failed') OR (state = 'new' AND (kind NOT IN (SELECT value FROM json_each(?4))
         OR (kind = 'new_entry' AND (json_extract(payload, '$.url') IS NULL OR domain IN (SELECT value FROM json_each(?5)))))))
       ORDER BY COALESCE(json_extract(result, '$.guide_tries'), 0), created_at LIMIT 1) RETURNING *`,
  ).bind(now + AI_LEASE_MS, now, MAX_ATTEMPTS, JSON.stringify(prepared), JSON.stringify(have)).first();
}

// Back in the queue after a failed try, or to a person after the third. `giveUp`: trying again won't help.
export function aiFailed(env, item, problem, giveUp, now = Date.now()) {
  const person = giveUp || item.attempts >= MAX_ATTEMPTS;
  return env.DB.prepare("UPDATE work_items SET state = ?3, problem = ?4, lease = NULL, lease_until = NULL, updated_at = ?5 WHERE id = ?1 AND lease = ?2 AND state = 'preparing'")
    .bind(item.id, item.lease, person ? "needs_decision" : "new", person ? problem : null, now).run();
}
