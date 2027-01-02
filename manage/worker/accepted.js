// Reviews sent on GitHub that count, shown until someone has seen them. Nothing has to be decided, so they aren't work
// items. What was done with one is in the history, and a newer version of the review starts it again.
import { disputed } from "./queue.js";
import { DAY, logStatement, own, parse, Refused, setting, siteJson } from "./util.js";

export const POINTS = 2;
const SINCE = "d.item_id = r.id AND d.kind = 'accepted' AND d.at >= r.confirmed_at";
const HANDLED = `EXISTS (SELECT 1 FROM decisions d WHERE ${SINCE} AND d.action IN ('seen', 'closed'))`;
// Asked for, and not come back with a problem. After a day without an answer the button is there again.
const LAST = `(SELECT d.action FROM decisions d WHERE ${SINCE} AND d.action IN ('close_asked', 'close_failed') AND d.at > ?1 ORDER BY d.at DESC, d.rowid DESC LIMIT 1)`;
// One that is still a dispute or a comment to look at is in the queue already.
const COUNTS = "r.source = 'github' AND r.status = 'confirmed' AND NOT EXISTS (SELECT 1 FROM work_items w WHERE w.source = 'review' AND w.ref = r.id AND w.state <> 'done')";

const issueOf = (ref) => Number(/^github:#(\d+)$/.exec(ref || "")?.[1]) || null;
const fileOf = (ref) => /^github:(reviews\/[a-z0-9_]+\/[a-z]+\/([a-z0-9-]+)\.yaml)$/.exec(ref || "");

export async function accepted(env, now = Date.now()) {
  const { results } = await env.DB.prepare(`SELECT r.id, r.domain, r.ref, r.answers, r.confirmed_at, ${LAST} AS last FROM reviews r
    WHERE ${COUNTS} AND NOT ${HANDLED} ORDER BY r.confirmed_at LIMIT 100`).bind(now - DAY).all();
  const list = results.filter((r) => !disputed(parse(r.answers)).length);
  const medals = list.length ? (await siteJson(env, "/api/medals"))?.entries : null;
  return list.map((r) => ({
    id: r.id, domain: r.domain, at: r.confirmed_at, issue: issueOf(r.ref), file: fileOf(r.ref)?.[1] || null, login: fileOf(r.ref)?.[2] || null,
    closing: r.last === "close_asked", failed: r.last === "close_failed", medal: (medals && own(medals, r.domain)?.medal) || null,
  }));
}

// Closing is done by publish-decisions.yml. Until that runs, nothing would answer the button.
export const canClose = async (env, now = Date.now()) => Number(await setting(env, "ran_publish", "0")) > now - DAY / 4;

export async function handle(env, user, id, what, now = Date.now()) {
  if (!["seen", "close"].includes(what)) throw new Refused("That can’t be done with this one.");
  const one = (await accepted(env, now)).find((r) => r.id === id);
  if (!one) throw new Refused("Someone else was quicker, or the review has changed. Look again.", 409, { reload: true });
  if (what === "close" && (!one.issue || one.closing || !(await canClose(env, now)))) throw new Refused("That can’t be closed from here now. Close it on GitHub.", 409);
  await logStatement(env, { person: user.id, item: id, kind: "accepted", domain: one.domain, action: what === "seen" ? "seen" : "close_asked", at: now }).run();
}

// For the workflow: it closes an issue that is open, as completed, and leaves any other alone. So asking twice does no harm.
export const toClose = async (env, room, now = Date.now()) =>
  (await accepted(env, now)).filter((r) => r.closing && r.issue).slice(0, Math.max(0, room)).map((r) => ({ id: r.id, kind: "accepted", action: "close", key: r.domain, reply: "", issue: r.issue }));

export async function closeReport(env, r, now = Date.now()) {
  const one = (await accepted(env, now)).find((x) => x.id === String(r.id) && x.closing);
  if (!one) return "unknown";
  if (r.ok !== true && r.retry === true) return "approved"; // asked again at the next run
  await logStatement(env, { item: one.id, kind: "accepted", domain: one.domain, action: r.ok === true ? "closed" : "close_failed", at: now }).run();
  return r.ok === true ? "done" : "needs_decision";
}

// Closed on GitHub, by whoever.
export async function closedThere(env, number, now = Date.now()) {
  const r = await env.DB.prepare(`SELECT r.id, r.domain FROM reviews r WHERE r.ref = ? AND NOT ${HANDLED}`).bind(`github:#${Number(number)}`).first();
  if (r) await logStatement(env, { item: r.id, kind: "accepted", domain: r.domain, action: "closed", at: now }).run();
}
