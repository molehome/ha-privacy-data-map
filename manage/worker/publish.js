// Handing decisions to .github/workflows/publish-decisions.yml, and hearing back. The workflow proves who it is with
// GitHub's OIDC, so there is no secret, and nothing here can write to GitHub.
import { verifyGithubToken, readText } from "../../site/worker/index.js";
import { closeReport, toClose } from "./accepted.js";
import { asciiSize } from "./decide.js";
import { MAX_ATTEMPTS, PUBLISH_LEASE_MS } from "./queue.js";
import { logStatement, newId, own, parse, REPO, siteJson } from "./util.js";

export const PUBLISH_TOKEN = { events: ["schedule", "workflow_dispatch"], workflow: `${REPO}/.github/workflows/publish-decisions.yml@refs/heads/main` };
const AT_ONCE = 20;
const MAX_WORK = 90000; // bytes: the workflow hands it on in one variable, and Linux allows 131072
const MAX_REPORT = 256 * 1024;

export async function fromWorkflow(request, env, now = Date.now()) {
  try {
    await verifyGithubToken((request.headers.get("authorization") || "").replace(/^Bearer\s+/i, ""), env.ORIGIN, now, PUBLISH_TOKEN);
    return true;
  } catch (err) {
    console.warn("publish: token rejected", err.message);
    return false;
  }
}

// Everything approved, leased to this run.
export async function claimApproved(env, now = Date.now()) {
  const lease = newId();
  const { DB } = env;
  // Whoever left while theirs was being published, and that failed: it came back as approved after takeBack() had looked.
  const { results: gone } = await DB.prepare("SELECT DISTINCT decided_by AS id FROM work_items WHERE state = 'approved' AND decided_by IS NOT NULL AND decided_by NOT IN (SELECT id FROM people WHERE status = 'active' AND role IN ('editor', 'owner'))").all();
  for (const g of gone) await DB.batch(takeBack(env, g.id, "NOT EXISTS (SELECT 1 FROM people WHERE id = ?1 AND status = 'active' AND role IN ('editor', 'owner'))"));
  await DB.prepare(`UPDATE work_items SET state = 'failed', problem = 'It couldn''t be published after three tries.' WHERE state = 'approved' AND attempts >= ?`).bind(MAX_ATTEMPTS).run();
  await DB.prepare(`UPDATE work_items SET state = 'publishing', lease = ?1, lease_until = ?2, attempts = attempts + 1
    WHERE id IN (SELECT id FROM work_items WHERE state = 'approved' ORDER BY updated_at LIMIT ${AT_ONCE})`).bind(lease, now + PUBLISH_LEASE_MS).run();
  const { results } = await DB.prepare(`SELECT w.*, a.wording, a.entry_hash AS read_hash, a.review_at, r.confirmed_at, r.ref AS review_ref
    FROM work_items w LEFT JOIN reviews r ON r.id = w.ref AND w.source = 'review' LEFT JOIN dispute_analysis a ON a.review_id = r.id AND a.accepted_at IS NOT NULL
    WHERE w.lease = ? AND w.state = 'publishing' ORDER BY w.updated_at`).bind(lease).all();
  const out = [];
  for (const w of results) {
    const result = parse(w.result);
    const payload = parse(w.payload);
    const base = { id: w.id, kind: w.kind, action: result.action, key: w.domain, reply: result.reply || "", says: result.says || null };
    if (w.source === "review" && result.action === "accept") {
      // Changed or withdrawn since it was accepted: the reviewer has the last word.
      if (!w.wording || w.review_at !== w.confirmed_at) {
        await DB.prepare("UPDATE work_items SET state = ?2, lease = NULL, lease_until = NULL, problem = 'The review changed after this was accepted.' WHERE id = ?1").bind(w.id, w.confirmed_at ? "needs_decision" : "done").run();
        continue;
      }
      out.push({ ...base, wording: parse(w.wording), entry_hash: w.read_hash, evidence: result.evidence || {}, issue: issueOf(w.review_ref) });
    } else if (w.source === "review") {
      const gone = await DB.prepare("SELECT ref FROM withdrawn WHERE by_maintainer = 1 AND ref LIKE 'github:#%' AND domain = ? AND withdrawn_at = ?").bind(w.domain, w.updated_at).first();
      out.push({ ...base, issue: issueOf(gone?.ref) });
    } else if (w.kind === "new_entry" && result.wording) {
      // Changes to an entry that exists, perhaps in another region than the link was sent for.
      out.push({ ...base, key: result.key, wording: result.wording, entry_hash: result.entry_hash, source: result.source, evidence: result.evidence, issue: payload.issue || null });
    } else if (w.kind === "first_pr") out.push({ ...base, pr: payload.pr, login: payload.login, head: result.head });
    else if (w.kind === "new_entry") out.push({ ...base, issue: payload.issue || null, title: payload.title || "", draft: result.draft || null });
    else out.push({ ...base, wording: result.wording, entry_hash: result.entry_hash, evidence: result.evidence || {}, issue: null });
  }
  out.push(...(await toClose(env, AT_ONCE - out.length, now)));
  // What doesn't fit waits for the next run. The first always fits: decide.js limits each.
  let size = 0;
  const now_ = out.filter((d, i) => { size += asciiSize(JSON.stringify(d)) * 1.1; return i === 0 || size <= MAX_WORK; });
  const later = out.filter((d) => !now_.includes(d)).map((d) => d.id);
  if (later.length) await DB.prepare("UPDATE work_items SET state = 'approved', lease = NULL, lease_until = NULL, attempts = attempts - 1 WHERE lease = ?1 AND id IN (SELECT value FROM json_each(?2))").bind(lease, JSON.stringify(later)).run();
  return { lease, decisions: now_ };
}

// When someone leaves or can no longer decide: nothing of theirs is published after that. A rejected review is gone already, so only its
// issue is still closed.
export function takeBack(env, id, when) {
  const theirs = "decided_by = ?1 AND state = 'approved' AND NOT (source = 'review' AND json_extract(result, '$.action') = 'reject')";
  return [
    env.DB.prepare(`UPDATE dispute_analysis SET wording = NULL, accepted_at = NULL WHERE review_id IN (SELECT ref FROM work_items WHERE source = 'review' AND ${theirs}) AND ${when}`).bind(id),
    env.DB.prepare(`UPDATE work_items SET state = 'needs_decision', op = NULL, decided_by = NULL, problem = 'Whoever approved this can''t decide any more. Look again.' WHERE ${theirs} AND ${when}`).bind(id),
    env.DB.prepare(`UPDATE work_items SET first_by = NULL WHERE first_by = ?1 AND state <> 'done' AND ${when}`).bind(id),
  ];
}
// What publish_decisions.py says on GitHub when nobody wrote a message. The same words as its STANDARD: a test compares them.
export const STANDARD = {
  accept: "Thank you for spotting this, and for taking the time to tell us. We checked it against the policy and corrected the entry. The website shows it within a few minutes.",
  new_entry: "Thank you for suggesting this. The entry is now published, and the website shows it within a few minutes. It helps everyone who uses this integration.",
  reject: "Thank you for checking this against the policy. We looked at it again with care, and we're leaving the entry as it is, so this review won't count.\n\nHere is why: {why}\n\nDo you still see it differently? Then please review it again with the form on privacydatamap.org, and paste the words of the policy that show it. A person will look again.",
  reject_held: "Thank you for taking the time to review this. We can't count this review.\n\nHere is why: {why}\n\nYou're welcome to review it again with the form on privacydatamap.org.",
  reject_link: "Thank you for sending this policy. We compared it with our entry, and we're leaving the entry as it is.\n\nHere is why: {why}\n\nIf we missed something, please review the entry with the form on privacydatamap.org, and paste the words of the policy that show it. A person will look again.",
  reject_entry: "Thank you for suggesting this. We looked into it, and we're not adding an entry for now.\n\nHere is why: {why}\n\nIf that changes, please suggest it again. We'd be glad to have another look.",
  reject_pull: "Thank you for the work you put into this pull request. We read it, and we can't merge it as it is.\n\nHere is why: {why}\n\nIf you can change that, you're welcome to open a new one.",
  approve_pull: "Thank you for the care you put into this review. A person on our team has read it and approved it. The next step is to merge it, and you'll hear from us here once it counts.",
  close: "Thank you for your review. It is recorded and counts, and it helps people see what this integration does with their data. This issue is closed only because there is nothing left to do here. To change your review, reopen the issue first and then edit it.",
};
// What someone on GitHub gets for each decision: { key, then } or null for nothing. It follows decide() and claimApproved().
// Every no has a place for the reason, and decide() asks for one: nobody is turned down without hearing why.
export function told(d, action) {
  const { item, review, payload } = d;
  if (payload.proposal) return null;
  if (item.kind === "first_pr") return action === "reject" ? { key: "reject_pull", then: "The pull request is closed" } : { key: "approve_pull", then: "It’s ready to merge" };
  const issue = item.source === "review" ? issueOf(review?.ref) : item.kind === "new_entry" ? payload.issue : null;
  if (!issue || !["accept", "reject"].includes(action) || (item.kind === "held" && action === "accept")) return null;
  if (action === "reject") return { key: item.kind === "held" ? "reject_held" : item.kind !== "new_entry" ? "reject" : d.entry ? "reject_link" : "reject_entry", then: "The issue is closed as not planned" };
  return { key: item.kind === "new_entry" && !d.entry ? "new_entry" : "accept", then: "The issue is closed as completed" };
}
export const isNo = (says) => Boolean(says?.key.startsWith("reject"));
const issueOf = (ref) => Number(/^github:#(\d+)$/.exec(ref || "")?.[1]) || null;

// What became of each. Nothing counts as published until the live site shows it.
export async function report(request, env, now = Date.now()) {
  const body = parse(await readText(request, MAX_REPORT), null);
  if (!body || typeof body.lease !== "string" || !Array.isArray(body.results) || body.results.length > AT_ONCE) return null;
  const live = await siteJson(env, "/data/kb.json");
  const out = {};
  for (const r of body.results) {
    const w = await env.DB.prepare("SELECT * FROM work_items WHERE id = ? AND lease = ? AND state = 'publishing'").bind(String(r.id), body.lease).first();
    if (!w) { out[r.id] = await closeReport(env, r, now); continue; }
    const result = parse(w.result);
    const changesEntry = result.action === "accept";
    if (r.ok === true && changesEntry && (!/^[0-9a-f]{16}$/.test(r.new_hash) || own(live, result.key || w.domain)?.hash !== r.new_hash)) out[r.id] = await again(env, w, "The website doesn't show the new version yet.", now);
    else if (r.ok === true) out[r.id] = await finished(env, w, result, r.new_hash, now);
    else if (r.retry === true) out[r.id] = await again(env, w, String(r.problem || "").slice(0, 300), now);
    else out[r.id] = await back(env, w, String(r.problem || "It couldn't be published.").slice(0, 300), now);
  }
  return out;
}

const HELD = "EXISTS (SELECT 1 FROM work_items WHERE id = ?1 AND lease = ?2 AND state = 'publishing')";

async function finished(env, w, result, hash, now) {
  const { DB } = env;
  const steps = [];
  if (w.source === "review" && result.action === "accept") {
    // As in docs/DISPUTES.md: the review moves to the new version, and only if it is still the one that was accepted.
    const accepted = "SELECT 1 FROM dispute_analysis WHERE review_id = ?3 AND accepted_at IS NOT NULL AND review_at = ?4";
    if (w.kind === "comment") {
      steps.push(
        DB.prepare(`UPDATE reviews SET entry_hash = ?5 WHERE id = ?3 AND confirmed_at = ?4 AND entry_hash = (SELECT entry_hash FROM dispute_analysis WHERE review_id = ?3) AND EXISTS (${accepted}) AND ${HELD}`).bind(w.id, w.lease, w.ref, w.version, hash),
        DB.prepare(`UPDATE dispute_analysis SET settled_at = ?5, analysis = '', wording = NULL, accepted_at = NULL, problem = NULL WHERE review_id = ?3 AND review_at = ?4 AND ${HELD}`).bind(w.id, w.lease, w.ref, w.version, now),
      );
    } else {
      steps.push(
        DB.prepare(`UPDATE reviews SET entry_hash = ?5, status = 'confirmed', held_reason = NULL, answers = replace(replace(answers, ':"no"', ':"fixed"'), ':"missing"', ':"fixed"')
          WHERE id = ?3 AND confirmed_at = ?4 AND EXISTS (${accepted}) AND ${HELD}`).bind(w.id, w.lease, w.ref, w.version, hash),
        DB.prepare(`DELETE FROM dispute_analysis WHERE review_id = ?3 AND ${HELD} AND EXISTS (SELECT 1 FROM reviews WHERE id = ?3 AND entry_hash = ?4)`).bind(w.id, w.lease, w.ref, hash),
      );
    }
  }
  const end = [
    logStatement(env, { item: w.id, kind: w.kind, domain: w.domain, action: "published", detail: hash ? { hash } : {}, at: now }),
    DB.prepare("UPDATE work_items SET state = 'done', lease = NULL, lease_until = NULL, problem = NULL, updated_at = ?3 WHERE id = ?1 AND lease = ?2").bind(w.id, w.lease, now),
  ];
  try {
    await DB.batch([...steps, ...end]);
  } catch (err) {
    if (!/UNIQUE constraint failed/i.test(String(err && err.message))) throw err;
    // The same person has already reviewed the new version: that review stands, and this older one goes.
    await DB.batch([
      DB.prepare(`DELETE FROM reviews WHERE id = ?3 AND confirmed_at = ?4 AND ${HELD}`).bind(w.id, w.lease, w.ref, w.version),
      DB.prepare(`DELETE FROM dispute_analysis WHERE review_id = ?3 AND ${HELD}`).bind(w.id, w.lease, w.ref),
      ...end,
    ]);
  }
  return "done";
}

async function again(env, w, problem, now) {
  const state = w.attempts >= MAX_ATTEMPTS ? "failed" : "approved";
  await env.DB.prepare("UPDATE work_items SET state = ?3, problem = ?4, lease = NULL, lease_until = NULL, updated_at = CASE WHEN ?3 = 'failed' THEN ?5 ELSE updated_at END WHERE id = ?1 AND lease = ?2")
    .bind(w.id, w.lease, state, problem, now).run();
  return state;
}

// Trying again won't help: back to a person, with the reason, and nothing accepted.
async function back(env, w, problem, now) {
  await env.DB.batch([
    env.DB.prepare(`UPDATE dispute_analysis SET wording = NULL, accepted_at = NULL, problem = ?4 WHERE review_id = ?3 AND ${HELD}`).bind(w.id, w.lease, w.source === "review" ? w.ref : "", problem),
    env.DB.prepare("UPDATE work_items SET state = 'needs_decision', problem = ?3, lease = NULL, lease_until = NULL, updated_at = ?4 WHERE id = ?1 AND lease = ?2").bind(w.id, w.lease, problem, now),
  ]);
  return "needs_decision";
}

// A quick start instead of waiting for the hourly run. Only with a token, which nobody needs to make: see docs/MANAGE.md
// for why it must wait until feature releases need approval.
export async function startPublishing(env) {
  if (!env.GITHUB_DISPATCH_TOKEN) return;
  const res = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/publish-decisions.yml/dispatches`, {
    method: "POST", body: JSON.stringify({ ref: "main" }), signal: AbortSignal.timeout(8000),
    headers: { authorization: `Bearer ${env.GITHUB_DISPATCH_TOKEN}`, accept: "application/vnd.github+json", "content-type": "application/json", "user-agent": "privacydatamap-manage" },
  }).catch((err) => ({ ok: false, status: err.name }));
  if (!res.ok) console.warn("couldn't start publishing", res.status);
}
