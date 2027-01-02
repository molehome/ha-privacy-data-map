// Settling one piece of work. Every decision is one transaction: the item moves only if nothing has changed since the
// page was opened and this person may decide, and everything else happens only if the item moved.
import { checkFields, draftProblems, Invalid, answerKinds, partsOf } from "./check.js";
import { DECIDABLE, disputed, syncReview } from "./queue.js";
import { isNo, told } from "./publish.js";
import { blocked, MAY_DECIDE } from "./roles.js";
import { baseDomain, isHttps, isOwn, kbData, line, logStatement, newId, own, parse, Refused, same, siteJson } from "./util.js";

export const MIN_OWN_REASON = 15;
export const MAX_REASON = 600;
const MAX_REPLY = 1000;
const MIN_WHY = 15;

// What can be decided about each kind. The first is the usual one.
export const ACTIONS = {
  dispute: ["accept", "release", "reject"],
  comment: ["accept", "dismiss"],
  held: ["accept", "reject"],
  servers: ["cant_tell", "fits", "doesnt_fit"],
  first_pr: ["approve", "reject"],
  changed_answer: ["accept", "reject"],
  overruled: ["accept", "reject"],
  new_entry: ["accept", "reject"],
};
// What this person can choose for this item right now.
export const possible = (d, user) => (d.payload.proposal ? ["handled"] : ACTIONS[d.item.kind]).filter((a) => (a !== "release" || d.review?.status === "held") && !(a === "doesnt_fit" && d.item.first_by === user.id));
// A link for an entry that exists is its own kind of work, with words of its own.
export const kindFor = (d) => (d.payload.proposal ? "proposal" : d.item.kind === "new_entry" && d.entry ? "entry_link" : d.item.kind);
// A helper's claim keeps other helpers away, never someone who can decide.
export const HELPERS_CLAIM = "EXISTS (SELECT 1 FROM people h WHERE h.id = work_items.claimed_by AND h.role = 'helper')";
const MAX_DECISION = 60000; // bytes as GitHub gets them: a bigger one couldn't be handed over, and would hold up the rest
const TOO_LONG = "Nothing was decided: that’s too long to publish. Make the texts shorter.";
const OPEN_ITEM = `id = ?1 AND version = ?3 AND state IN ${DECIDABLE} AND (claimed_by IS NULL OR claimed_by = ?2 OR lease_until <= ?4 OR ${HELPERS_CLAIM}) AND ${MAY_DECIDE}`;
const REVIEW_THERE = "EXISTS (SELECT 1 FROM reviews r WHERE r.id = work_items.ref AND r.confirmed_at = work_items.version)";

// Everything known about one item.
export async function loadItem(env, id) {
  const item = await env.DB.prepare("SELECT w.*, p.name AS claimed_name, p.role AS claimed_role, f.name AS first_name FROM work_items w LEFT JOIN people p ON p.id = w.claimed_by LEFT JOIN people f ON f.id = w.first_by WHERE w.id = ?").bind(id).first();
  if (!item) return null;
  const { entries, person = [] } = await kbData(env);
  const entry = own(entries, item.domain) || null;
  const fromReview = item.source === "review" || item.source === "servers";
  const [review, analysis, live] = await Promise.all([
    fromReview ? env.DB.prepare("SELECT * FROM reviews WHERE id = ?").bind(item.ref).first() : null,
    item.source === "review" ? env.DB.prepare("SELECT * FROM dispute_analysis WHERE review_id = ? AND settled_at IS NULL").bind(item.ref).first() : null,
    siteJson(env, "/data/kb.json"),
  ]);
  const liveHash = live ? own(live, item.domain)?.hash || null : undefined;
  const result = parse(item.result);
  // An analysis counts only for this version of the review and of the entry.
  let work = null;
  if (item.source === "review") work = analysis?.analysis && analysis.review_at === item.version && (analysis.accepted_at || analysis.entry_hash === entry?.hash) ? parse(analysis.analysis, null) : null;
  else if (result.analysis && result.analysis.entry_hash === entry?.hash) work = result.analysis;
  return {
    item, entry, review, liveHash, person, result, work, payload: parse(item.payload),
    written: work ? analysis?.written_at || item.updated_at : 0,
    accepted: analysis?.accepted_at ? parse(analysis.wording) : result.wording || null,
    sender: review?.reviewer_hash || item.subject_hash || null,
    answers: review ? parse(review.answers) : {},
    // Our build of the entries and the live site have to agree before anything is published against them.
    current: Boolean(entry) && liveHash === entry.hash,
  };
}

export async function whyBlocked(env, user, d) {
  const { entries } = await kbData(env);
  return blocked(env, user, d.item, d.sender, d.entry, (d.payload.domains || []).map((key) => ({ key, entry: own(entries, key) || null })));
}

// The statements a person can edit: those Claude looked at, or without its analysis, those in question.
export function editable(d) {
  if (d.work?.statements.length) return d.work.statements.map((s) => ({ id: s.id, label: s.label, current: s.current, proposed: s.proposed }));
  if (!d.entry) return [];
  const wanted = d.item.source === "review" ? disputed(d.answers) : d.payload.statements || [];
  const some = d.entry.statements.filter((s) => wanted.includes(s.id));
  return (some.length ? some : d.entry.statements).map((s) => ({ id: s.id, label: s.label, current: s.current, proposed: s.current }));
}

// The new wording, from the boxes: only what differs from the entry. An addition can be left empty.
export function wordingFrom(form, statements) {
  const out = {};
  for (const s of statements) {
    const parts = Object.keys(s.proposed);
    const got = Object.fromEntries(parts.map((p) => [p, line(form.get(`w:${s.id}:${p}`), 1500)]));
    const filled = parts.filter((p) => got[p]).length;
    if (!filled && !s.current) continue;
    try {
      checkFields(s.id, got, s.current ? partsOf(s) : parts);
    } catch (err) {
      if (err instanceof Invalid) throw new Refused(`Nothing was decided. ${s.label}: ${err.message.split(": ").slice(1).join(": ")}.`, 400, { field: `w:${s.id}:${parts.find((p) => !got[p]) || parts[0]}` });
      throw err;
    }
    if (!same(got, s.current)) out[s.id] = got;
  }
  return out;
}

// Where on the page each changed statement is: its heading, and the first and last words. As in scripts/evidence.py, a
// statement that says nothing has no place, and neither do the product's own settings.
const SILENT = /^(?:not|none) stated(?: in the policy)?\.?$/i;
const silent = (f) => SILENT.test(String(f.statement ?? f.period ?? "").trim()) || ["not_stated", "not_checked", "not_applicable"].includes(f.answer);
export const hasPlace = (id) => !id.startsWith("user_controls");
function placesFrom(form, wording, statements, { always = false } = {}) {
  const evidence = {};
  const missing = [];
  for (const [id, fields] of Object.entries(wording)) {
    const s = statements.find((x) => x.id === id);
    if (!hasPlace(id) || silent(fields)) continue;
    const [from, to, section] = ["from", "to", "section"].map((p) => line(form.get(`e:${id}:${p}`), p === "section" ? 120 : 200));
    if ([from, to].some((t) => t.split(" ").length > 8)) throw new Refused(`Nothing was decided. ${s.label}: eight words at most for where it is on the page.`, 400, { field: `e:${id}:${from.split(" ").length > 8 ? "from" : "to"}` });
    if (from) evidence[id] = { ...(section ? { section } : {}), from, ...(to ? { to } : {}) };
    else if (always || !s.current || silent(s.current)) missing.push([s.label, id]); // otherwise the place we have stays
  }
  if (missing.length) throw new Refused(`Nothing was decided. Give the first words of the passage for: ${missing.slice(0, 6).map(([label]) => label).join(", ")}.`, 400, { field: `e:${missing[0][1]}:from` });
  return evidence;
}

// The policies of the same integration that we have: one for each region.
export const policiesOf = (entries, domain) => Object.entries(entries).filter(([key]) => baseDomain(key) === baseDomain(domain)).map(([, e]) => e);

// Changes to an entry that exists, from a link someone sent: only the statements that differ, where they come from, and
// where on the page they are. The names of the boxes are made in pages.js.
export function editFrom(form, d, entries) {
  const key = String(form.get("policy") || "");
  const entry = own(entries, key);
  if (!entry || baseDomain(key) !== baseDomain(d.item.domain)) throw new Refused("Choose which policy this is about.");
  if (form.get("policy_version") !== entry.hash) throw new Refused("Nothing was published: this entry has changed since you opened it. Look again.", 409, { reload: true });
  const wording = wordingFrom(form, entry.statements.map((s) => ({ id: s.id, label: s.label, current: s.current, proposed: s.current })));
  if (!Object.keys(wording).length) throw new Refused("Nothing was published: every statement is the same as now. Change what is wrong, or choose “Nothing to change”.");
  const url = String(form.get("from_url") || "");
  const known = entry.policies.some((p) => p.url === url);
  if (!known && (url !== d.payload.url || !isHttps(url))) throw new Refused("Choose which page the changes come from.");
  const source = { url, ...(known ? {} : { title: line(form.get("from_title"), 120), version: line(form.get("from_version"), 120) || "No date given" }) };
  if (!known && !source.title) throw new Refused("Nothing was published: give the title of the new policy.", 400, { field: "from_title" });
  const evidence = placesFrom(form, wording, entry.statements, { always: true });
  return { key, entry_hash: entry.hash, wording, source, evidence };
}

// A new entry, from its form. The names of the boxes are made in pages.js.
export function draftFrom(form, questions) {
  const get = (name, max = 400) => line(form.get(`d:${name}`), max);
  const draft = {
    policy: { url: get("policy.url", 300), title: get("policy.title", 120), version: get("policy.version", 120) },
    vendor: get("vendor", 120), about: get("about", 600), about_source: get("about_source", 300), scope: get("scope", 6) || "global",
    controllers: [], retention: [], answers: {}, evidence: {},
  };
  const evidence = (id) => {
    const [from, to, section] = [get(`${id}.from`, 200), get(`${id}.to`, 200), get(`${id}.section`, 120)];
    if (from) draft.evidence[id] = { ...(section ? { section } : {}), from, ...(to ? { to } : {}) };
  };
  for (let i = 0; i < 4; i += 1) {
    const [name, country, role] = ["name", "country", "role"].map((p) => get(`controllers.${i}.${p}`, 200));
    if (name || country || role) { evidence(`controllers.${i}`); draft.controllers.push({ name, country, role }); }
  }
  for (let i = 0; i < 8; i += 1) {
    const [data, period] = ["data", "period"].map((p) => get(`retention.${i}.${p}`, 300));
    if (data || period) { evidence(`retention.${i}`); draft.retention.push({ data, period }); }
  }
  for (const f of ["stated_data", "recipients", "regions", "transfers"]) { draft[f] = { statement: get(f) }; evidence(f); }
  for (const [id, kind] of Object.entries(answerKinds(questions))) {
    draft.answers[id] = { ...(kind === "standard" ? { answer: get(`answers.${id}.answer`, 20) } : {}), statement: get(`answers.${id}`) };
    evidence(`answers.${id}`);
  }
  return draft;
}

// As JSON with everything but plain letters written as \uXXXX, which is how the workflow carries it.
export const asciiSize = (text) => text.replace(/[^\x00-\x7f]/g, "\\u0000").length;

export async function decide(env, user, id, form, now = Date.now()) {
  const d = await loadItem(env, id);
  if (!d) throw new Refused("That isn't in the queue any more.", 404);
  const { item, review } = d;
  const action = String(form.get("action") || "");
  const no = await whyBlocked(env, user, d);
  if (no) throw new Refused(no, 403);
  if (action === "undo") return undo(env, user, item, line(form.get("reason"), MAX_REASON), now);
  if (!(d.payload.proposal ? ["handled"] : ACTIONS[item.kind]).includes(action)) throw new Refused("That can't be done with this one.");
  if (String(item.version) !== form.get("version") || String(d.written) !== form.get("written"))
    throw new Refused("Nothing was decided: this has changed since you opened it. Look again.", 409, { reload: true });
  const reason = line(form.get("reason"), MAX_REASON);
  if (reason.length < 3 && action !== "handled") throw new Refused("Nothing was decided yet. Say why first, in a few words.", 400, { field: "reason" });
  const reply = String(form.get("reply") || "").trim().slice(0, MAX_REPLY);

  const op = newId();
  const { DB } = env;
  const ifDone = "EXISTS (SELECT 1 FROM work_items WHERE op = ?1)";
  const also = [];
  let state = "done";
  const says = told(d, action);
  if (isNo(says) && reply.length < MIN_WHY) throw new Refused("Nothing was decided. Tell the sender why, in “Why not, for the sender”. Nobody gets a no without a reason.", 400, { field: "reply" });
  let result = { action, ...(reply ? { reply } : {}), ...(says ? { says: says.key } : {}) };
  let where = "";
  const fromReview = item.source === "review" || item.source === "servers";
  if (fromReview) {
    if (!review || review.confirmed_at !== item.version) throw new Refused("That review has changed or gone. Look again.", 409, { reload: true });
    where = ` AND ${REVIEW_THERE}`;
  }
  const github = /^github:#(\d+)$/.exec(review?.ref || "")?.[1] || (item.source === "issue" ? item.ref : null);

  if (item.kind === "held" && action === "accept") {
    also.push(DB.prepare(`UPDATE reviews SET status = 'confirmed', held_reason = NULL WHERE id = ?2 AND status = 'held' AND ${ifDone}`).bind(op, item.ref));
  } else if (["dispute", "comment", "changed_answer", "overruled"].includes(item.kind) && action === "accept") {
    if (!d.current) throw new Refused("The website shows another version of this entry than we have here, so nothing can be published right now. Try again in a few minutes.", 409);
    const statements = editable(d);
    const wording = wordingFrom(form, statements);
    // With no change the dispute would stand, unless the entry was corrected since the review.
    if (!Object.keys(wording).length && !(item.kind === "dispute" && review.entry_hash !== d.entry.hash))
      throw new Refused("Nothing was accepted: the wording is the same as now. Change it first, or choose something else.");
    const evidence = placesFrom(form, wording, statements);
    result.evidence = evidence;
    if (asciiSize(JSON.stringify({ wording, reply, evidence })) > MAX_DECISION) throw new Refused(TOO_LONG);
    state = "approved";
    if (item.source === "review") {
      const analysis = d.work || {
        key: item.domain, entry_hash: d.entry.hash, review_hash: review.entry_hash, answers: d.answers, summary: "Settled by a person, without an analysis.",
        statements: statements.filter((s) => own(wording, s.id)).map((s) => ({
          ...s, reviewer: "See the review.", quote_found: "none", policy: "", policy_url: "", view: "partly", sure: "medium", reason, against: "None was written.", proposed: wording[s.id],
        })),
      };
      also.push(DB.prepare(`INSERT INTO dispute_analysis (review_id, review_at, entry_hash, analysis, written_at, wording, accepted_at)
        SELECT ?2, ?3, ?4, ?5, ?6, ?7, ?6 WHERE ${ifDone}
        ON CONFLICT(review_id) DO UPDATE SET review_at = excluded.review_at, entry_hash = excluded.entry_hash, analysis = excluded.analysis, written_at = excluded.written_at,
          wording = excluded.wording, accepted_at = excluded.accepted_at, problem = NULL, settled_at = NULL`)
        .bind(op, item.ref, item.version, d.entry.hash, JSON.stringify(analysis), now, JSON.stringify(wording)));
    } else {
      const { guidance, guiding, guide_tries, ...kept } = d.result; // it has done its work
      result = { ...kept, ...result, wording, entry_hash: d.entry.hash };
    }
  } else if (action === "release") {
    if (review.status !== "held") throw new Refused("That review isn't held.");
    state = "needs_decision"; // it still has to be settled
    result = d.result.guidance ? { guidance: d.result.guidance } : {};
    also.push(DB.prepare(`UPDATE reviews SET status = 'confirmed', held_reason = NULL WHERE id = ?2 AND status = 'held' AND ${ifDone}`).bind(op, item.ref));
  } else if (action === "dismiss") {
    also.push(DB.prepare(`INSERT INTO dispute_analysis (review_id, review_at, entry_hash, analysis, written_at, settled_at)
      SELECT id, confirmed_at, entry_hash, '', ?3, ?3 FROM reviews WHERE id = ?2 AND ${ifDone}
      ON CONFLICT(review_id) DO UPDATE SET review_at = excluded.review_at, analysis = '', written_at = excluded.written_at, settled_at = excluded.settled_at,
        wording = NULL, accepted_at = NULL, problem = NULL`).bind(op, item.ref, now));
  } else if (item.source === "review" && action === "reject") {
    const publish = item.kind === "dispute" && isOwn(item.domain);
    if (publish && reason.length < MIN_OWN_REASON) throw new Refused("Nothing was rejected: this is about our own policy, so your reason is published. Write a sentence or two.", 400, { field: "reason" });
    if (publish) also.push(DB.prepare(`INSERT INTO own_decisions (day, statements, reason) SELECT ?2, ?3, ?4 WHERE ${ifDone}`)
      .bind(op, new Date(now).toISOString().slice(0, 10), JSON.stringify(disputed(d.answers)), reason));
    also.push(
      // As when a maintainer closes the issue: without it, an edit would bring the review back.
      DB.prepare(`INSERT INTO withdrawn (ref, domain, entry_hash, reviewer_hash, by_maintainer, withdrawn_at)
        SELECT ref, domain, entry_hash, reviewer_hash, 1, ?3 FROM reviews WHERE id = ?2 AND ref IS NOT NULL AND ${ifDone}
        ON CONFLICT(ref) DO UPDATE SET domain = excluded.domain, entry_hash = excluded.entry_hash, by_maintainer = 1, withdrawn_at = excluded.withdrawn_at`).bind(op, item.ref, now),
      DB.prepare(`DELETE FROM reviews WHERE id = ?2 AND ${ifDone}`).bind(op, item.ref),
      DB.prepare(`DELETE FROM dispute_analysis WHERE review_id = ?2 AND ${ifDone}`).bind(op, item.ref),
    );
    if (publish) result = { ...result, statements: disputed(d.answers), own: true };
    if (github) state = "approved"; // its issue still has to be closed
  } else if (item.kind === "servers") {
    if (action === "doesnt_fit" && item.first_by !== user.id && !item.first_by) {
      // The first of two. It goes back in the queue for someone else.
      state = "needs_decision";
      result = { ...d.result, first_reason: reason };
    } else if (action === "doesnt_fit" && item.first_by === user.id) {
      throw new Refused("You've already said this doesn't fit. Someone else has to agree.", 403);
    } else {
      result = { ...result, verdict: action };
    }
    // Someone has looked, so the review counts, whatever they said: it did nothing wrong. Only "doesn't fit" itself waits for a second person.
    also.push(DB.prepare(`UPDATE reviews SET status = 'confirmed', held_reason = NULL WHERE id = ?2 AND status = 'held' AND held_reason = 'servers' AND ${ifDone}`).bind(op, item.ref));
  } else if (d.payload.proposal) { // answered, merged or closed on GitHub: nothing to publish
  } else if (item.kind === "first_pr") {
    // Without the list we can't tell whose review it is, or whether it is about our own policy.
    if (action !== "reject" && !d.payload.files) throw new Refused("GitHub didn’t say which files this changes, so it can’t be approved here. Decide on GitHub.", 409);
    state = "approved";
    result = { ...result, action: action === "reject" ? "reject" : "approve", head: d.payload.head };
  } else if (item.kind === "new_entry") {
    if (action === "accept" && d.entry) {
      const { entries } = await kbData(env);
      const edit = editFrom(form, d, entries);
      const live = await siteJson(env, "/data/kb.json");
      if (own(live, edit.key)?.hash !== edit.entry_hash) throw new Refused("The website shows another version of this entry than we have here, so nothing can be published right now. Try again in a few minutes.", 409);
      result = { ...result, ...edit };
      state = "approved";
    } else if (action === "accept") {
      const { questions } = await kbData(env);
      const draft = draftFrom(form, questions);
      const problems = draftProblems(draft, questions);
      for (const [k, name] of [["vendor", "who runs it"], ["about", "what it does"], ["about_source", "a link to its documentation"]]) if (!draft[k]) problems.push(`Missing: ${name}`);
      if (problems.length) throw new Refused(`Nothing was published yet. ${problems.slice(0, 6).join(". ")}${problems.length > 6 ? `. And ${problems.length - 6} more` : ""}.`);
      result = { ...result, draft };
      state = "approved";
    } else if (github) state = "approved";
  }

  const first = item.kind === "servers" && action === "doesnt_fit" && state === "needs_decision";
  const text = JSON.stringify(result);
  if (asciiSize(text) > MAX_DECISION) throw new Refused(TOO_LONG);
  // Who sent a dispute about our own policy that the owner turned down: kept with the item, so that they can't be the one to overrule it.
  const args = [item.id, user.id, item.version, now, state, op, text, first ? user.id : null, state === "approved" ? user.id : null, result.own ? review.reviewer_hash : null];
  // For "doesn't fit": the first and second person can't be the same one, even in two tabs.
  if (item.kind === "servers") where += first ? " AND first_by IS NULL" : action === "doesnt_fit" ? " AND first_by IS NOT NULL AND first_by <> ?2" : "";
  await DB.batch([
    DB.prepare(`UPDATE work_items SET state = ?5, op = ?6, result = ?7, first_by = ?8, decided_by = ?9, subject_hash = COALESCE(?10, subject_hash), claimed_by = NULL, lease_until = NULL, lease = NULL, attempts = 0, problem = NULL, updated_at = ?4
      WHERE ${OPEN_ITEM}${where}`).bind(...args),
    ...also,
    logStatement(env, { person: user.id, item: item.id, kind: item.kind, domain: item.domain, action: first ? "doesnt_fit_first" : action, reason, op, at: now,
      detail: result.wording || result.own ? { ...(result.own ? { own: result.statements } : {}) } : {} }),
  ]);
  const moved = await DB.prepare("SELECT 1 FROM work_items WHERE id = ? AND op = ?").bind(item.id, op).first();
  if (!moved) throw new Refused("Nothing was decided: someone else has it, or it has changed since you opened it.", 409, { reload: true });
  if (fromReview && state !== "approved") await syncReview(env, item.ref, now); // a released review may still have a comment to look at
  return { state, action, first };
}

// Until it is being published, the person or any other editor can take a decision back.
async function undo(env, user, item, reason, now) {
  if (item.state !== "approved" || parse(item.result).action === "reject") throw new Refused("That can't be undone now.", 409);
  const op = newId();
  await env.DB.batch([
    env.DB.prepare(`UPDATE work_items SET state = 'needs_decision', op = ?3, decided_by = NULL, updated_at = ?4 WHERE id = ?1 AND state = 'approved' AND ${MAY_DECIDE}`).bind(item.id, user.id, op, now),
    env.DB.prepare("UPDATE dispute_analysis SET wording = NULL, accepted_at = NULL WHERE review_id = ?2 AND EXISTS (SELECT 1 FROM work_items WHERE op = ?1 AND source = 'review')").bind(op, item.ref),
    logStatement(env, { person: user.id, item: item.id, kind: item.kind, domain: item.domain, action: "undone", reason, op, at: now }),
  ]);
  if (!(await env.DB.prepare("SELECT 1 FROM work_items WHERE op = ?").bind(op).first())) throw new Refused("That can't be undone now.", 409);
  return { action: "undo", state: "needs_decision" };
}

// The owner turned down a dispute about our own policy, while there was no editor. An editor looks again: the statements
// go back in the queue, and that is published beside the owner's reason, which stays.
export async function overrule(env, user, decisionId, reason, now = Date.now()) {
  const row = await env.DB.prepare(`SELECT d.*, p.role FROM decisions d JOIN people p ON p.id = d.person_id
    WHERE d.id = ? AND d.kind = 'dispute' AND d.action = 'reject' AND d.domain LIKE 'privacy\\_data\\_map%' ESCAPE '\\'`).bind(decisionId).first();
  if (!row || row.role !== "owner") throw new Refused("Only the owner's decisions about our own policy can be overruled.", 404);
  const text = line(reason, MAX_REASON);
  if (text.length < MIN_OWN_REASON) throw new Refused("Your reason is published, so write a sentence or two.", 400, { field: "reason" });
  // The one who sent the dispute can't be the one who brings it back. After 90 days we no longer know who that was.
  const old = await env.DB.prepare("SELECT subject_hash FROM work_items WHERE id = ?").bind(row.item_id).first();
  if (!old?.subject_hash) throw new Refused("This was too long ago. Ask the reviewer to send it again.", 409);
  if (await env.DB.prepare("SELECT 1 FROM person_identities WHERE person_id = ? AND hash = ?").bind(user.id, old.subject_hash).first())
    throw new Refused("You sent this yourself, so someone else decides.", 403);
  const statements = parse(row.detail).own || [];
  const id = newId();
  const op = newId();
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO work_items (id, kind, source, ref, version, domain, state, created_at, updated_at, op, payload, subject_hash)
      SELECT ?1, 'overruled', 'overrule', ?2, ?3, ?4, 'needs_decision', ?3, ?3, ?5, ?6, ?8
      WHERE EXISTS (SELECT 1 FROM people WHERE id = ?7 AND role = 'editor' AND status = 'active') ON CONFLICT(source, ref) DO NOTHING`)
      .bind(id, decisionId, now, row.domain, op, JSON.stringify({ statements }), user.id, old.subject_hash),
    env.DB.prepare("INSERT INTO own_decisions (day, statements, reason) SELECT ?2, ?3, ?4 WHERE EXISTS (SELECT 1 FROM work_items WHERE op = ?1)")
      .bind(op, new Date(now).toISOString().slice(0, 10), JSON.stringify(statements), `Overruled by an editor: ${text}`),
    logStatement(env, { person: user.id, item: id, kind: "overruled", domain: row.domain, action: "overruled", reason: text, op, at: now }),
  ]);
  if (!(await env.DB.prepare("SELECT 1 FROM work_items WHERE op = ?").bind(op).first())) throw new Refused("That was overruled already.", 409);
  return id;
}

// A note, or what they would do. Changes nothing else.
export async function recommend(env, user, id, form, now = Date.now()) {
  const d = await loadItem(env, id);
  if (!d) throw new Refused("That isn't in the queue any more.", 404);
  const { item } = d;
  if (["done", "publishing"].includes(item.state)) throw new Refused("That has been settled.", 409);
  const text = String(form.get("text") || form.get("reason") || "").trim().slice(0, 2000);
  const action = String(form.get("recommend") || "") || null;
  if (!text) throw new Refused("Write something first.", 400, { field: action ? "reason" : "text" });
  let wording = null;
  if (action) {
    if (!ACTIONS[item.kind].includes(action)) throw new Refused("That can't be recommended here.");
    const no = await whyBlocked(env, user, d);
    if (no && !no.startsWith("This is about our own policy")) throw new Refused(no, 403);
    if (action === "accept" && ["dispute", "comment", "changed_answer", "overruled"].includes(item.kind)) {
      wording = wordingFrom(form, editable(d));
      wording.places = placesFrom(form, wording, editable(d));
    }
    if (action === "accept" && item.kind === "new_entry") {
      const { entries, questions } = await kbData(env);
      wording = d.entry ? { edit: editFrom(form, d, entries) } : { draft: draftFrom(form, questions) };
    }
  }
  await env.DB.batch([
    env.DB.prepare("INSERT INTO recommendations (id, item_id, version, person_id, action, text, wording, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)")
      .bind(newId(), item.id, item.version, user.id, action, text, wording ? JSON.stringify(wording) : null, now),
    logStatement(env, { person: user.id, item: item.id, kind: item.kind, domain: item.domain, action: action ? "recommended" : "noted", at: now }),
  ]);
}

// Where the policy is, for a request that came without a link. Then it can be read.
export async function setPolicy(env, user, id, url, now = Date.now()) {
  const done = await env.DB.prepare(`UPDATE work_items SET payload = json_set(payload, '$.url', ?2), state = CASE WHEN state IN ('needs_decision', 'failed') THEN 'new' ELSE state END, attempts = 0, problem = NULL, updated_at = ?3
    WHERE id = ?1 AND kind = 'new_entry' AND state IN ('new', 'needs_decision', 'failed')`).bind(id, url, now).run();
  if (!done.meta.changes) throw new Refused("That isn't waiting for a link.", 409);
  await logStatement(env, { person: user.id, item: id, kind: "new_entry", action: "policy_link", detail: { url }, at: now }).run();
}
