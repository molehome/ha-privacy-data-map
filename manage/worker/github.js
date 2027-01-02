// What GitHub tells us: issues and pull requests. Signed with a secret that only GitHub and this Worker have.
import { closedThere } from "./accepted.js";
import { intake, recordOf } from "./queue.js";
import { DAY, fingerprint, hmacHex, isHttps, isOwn, line, logStatement, newId, parse, Refused, REPO, setting, sha256 } from "./util.js";
import { DOMAIN_RE, readText } from "../../site/worker/index.js";

const MAX_BODY = 1024 * 1024;
const MAX_AGE_MS = 7 * DAY;
// Bugs and security reports are handled on GitHub. An issue gets in only with a label from ISSUE_LABELS and none of these.
const NEVER = /bug|security|vulnerab/i;
const ISSUE_LABELS = ["knowledge-base"];

// The value under a heading of an issue form.
export function formField(body, title) {
  for (const block of String(body || "").split(/^### /m).slice(1)) {
    const at = block.indexOf("\n");
    if (at > 0 && block.slice(0, at).trim() === title) {
      const value = block.slice(at + 1).trim();
      return value === "_No response_" ? "" : value;
    }
  }
  return "";
}

const labels = (thing) => (thing.labels || []).map((l) => String(l.name || ""));

export async function webhook(request, env, now = Date.now()) {
  const reply = (status, text) => new Response(text, { status });
  if (!env.WEBHOOK_SECRET || String(env.WEBHOOK_SECRET).length < 32) return reply(503, "Not set up.");
  const body = await readText(request, MAX_BODY);
  if (body === null) return reply(413, "Too long.");
  const bytes = new TextEncoder().encode(body);
  const want = `sha256=${await hmacHex(env.WEBHOOK_SECRET, bytes)}`;
  const got = request.headers.get("x-hub-signature-256") || "";
  // Hashed first, so the comparison takes as long whatever was sent.
  if ((await sha256(want)) !== (await sha256(got))) return reply(401, "Bad signature.");
  let event;
  try {
    event = JSON.parse(body);
  } catch {
    return reply(400, "Not JSON.");
  }
  if (event?.repository?.full_name !== REPO) return reply(202, "Another repository.");
  // The delivery id isn't signed, so a copy is recognised by the body itself, and an old one by its date.
  const hash = await sha256(bytes);
  if (await env.DB.prepare("SELECT 1 FROM webhook_seen WHERE hash = ?").bind(hash).first()) return reply(200, "Seen before.");
  const thing = event.issue || event.pull_request;
  const at = Date.parse(thing?.updated_at);
  if (!thing || !(at > now - MAX_AGE_MS)) return reply(202, "Nothing to do.");
  const name = request.headers.get("x-github-event");
  // The header isn't signed either: what the body holds decides.
  const done = event.pull_request && !event.issue && name === "pull_request" ? await pull(env, event, at, now)
    : event.issue && !event.issue.pull_request && name === "issues" ? await issue(env, event, at, now) : false;
  // Only now: if something above failed, GitHub's "Redeliver" still works.
  await env.DB.prepare("INSERT INTO webhook_seen (hash, at) VALUES (?, ?) ON CONFLICT DO NOTHING").bind(hash, now).run();
  return reply(done ? 201 : 202, done ? "Queued." : "Nothing to do.");
}

const close = (env, source, ref, now) => env.DB.prepare(
  "UPDATE work_items SET state = 'done', claimed_by = NULL, updated_at = ?3 WHERE source = ?1 AND ref = ?2 AND state IN ('new', 'preparing', 'needs_decision', 'failed')").bind(source, ref, now).run();

async function issue(env, event, at, now) {
  const it = event.issue;
  const names = labels(it);
  const ref = String(Number(it.number));
  if (event.action === "deleted" || it.state === "closed" || event.action === "closed" || names.some((l) => NEVER.test(l))) {
    await close(env, "issue", ref, now); // also when a "bug" label is added later
    if (event.action === "closed" && names.includes("kb-review")) await closedThere(env, it.number, now);
    return false;
  }
  if (!["opened", "edited", "reopened", "labeled"].includes(event.action)) return false;
  if (!names.some((l) => ISSUE_LABELS.includes(l)) || it.user?.type === "Bot") return false;
  const domain = (formField(it.body, "Integration") || formField(it.body, "Integration domain")).replace(/`/g, "").trim().toLowerCase();
  const url = line(formField(it.body, "Link to the vendor's privacy policy"), 300);
  return intake(env, {
    kind: "new_entry", source: "issue", ref, version: at, domain: DOMAIN_RE.test(domain) ? domain : "",
    subject: await fingerprint(env, `github:${Number(it.user.id)}`),
    // Their text stays on GitHub. We keep a link.
    payload: { issue: Number(it.number), title: line(it.title, 200), ...(isHttps(url) ? { url } : {}) },
  }, now);
}

const LOGIN = /^[A-Za-z0-9-]{1,39}$/;
async function pull(env, event, at, now) {
  const pr = event.pull_request;
  const ref = String(Number(pr.number));
  if (event.action === "closed" || labels(pr).some((l) => NEVER.test(l))) {
    await close(env, "pull", ref, now);
    return false;
  }
  if (!["opened", "reopened", "synchronize", "ready_for_review"].includes(event.action) || pr.draft || pr.user?.type === "Bot") return false;
  if (pr.base?.ref !== "main" || !/^[0-9a-f]{40}$/.test(pr.head?.sha) || !LOGIN.test(pr.user?.login)) return false;
  const files = await changedFiles(ref);
  // A pull request that changes code is looked at on GitHub. If GitHub didn't answer, it is queued and says so.
  if (files && !files.some((f) => /^(reviews|kb)\//.test(f))) return false;
  // Every entry it is about. Our own comes first, so that its stricter rule applies to the whole pull request.
  const domains = [...new Set((files || []).map(entryOf).filter(Boolean))].sort((a, b) => isOwn(b) - isOwn(a));
  const subject = await fingerprint(env, `github:${Number(pr.user.id)}`);
  const proposal = isProposal(files);
  // Something turned down since then, and we look again.
  const trusted = (await env.DB.prepare("SELECT 1 FROM trusted_reviewers WHERE hash = ?").bind(subject).first()) && (await recordOf(env, subject)).enough;
  const queued = await intake(env, {
    kind: "first_pr", source: "pull", ref, version: at, subject, domain: domains[0] || "",
    payload: { pr: Number(pr.number), title: line(pr.title, 200), login: pr.user.login, head: pr.head.sha, files: files && files.slice(0, 30), domains, trusted: Boolean(trusted) && !proposal, ...(proposal ? { proposal } : {}) },
  }, now);
  if (queued && proposal) await giveToOwner(env, ref);
  // Off unless the owner turns it on. publish-decisions.yml still checks the files, the commit and the checks.
  if (queued && trusted && files?.every((f) => reviewOf(f, pr.user.login)) && (await setting(env, "trusted_go_ahead", "off")) === "on") {
    const op = newId();
    await env.DB.batch([
      env.DB.prepare("UPDATE work_items SET state = 'approved', op = ?3, result = ?4 WHERE source = 'pull' AND ref = ?1 AND version = ?2 AND state = 'new'").bind(ref, at, op, JSON.stringify({ action: "approve", head: pr.head.sha })),
      logStatement(env, { kind: "first_pr", domain: "", action: "trusted_reviewer", op, at: now }),
    ]);
  }
  return queued;
}
// A pull request that changes anything but reviews and entries, such as the instructions for reviewers, proposes a change to
// the project. Nobody decides on that here: it goes to the owner, who answers on GitHub. Its kind in the database stays
// "first_pr", and kindFor() in decide.js tells them apart.
const isProposal = (files) => Boolean(files) && files.some((f) => !entryOf(f));
const FOREVER = 4102444800000; // 2100: unlike a claim, this doesn't run out. The owner can still pass it on
const giveToOwner = (env, ref) => env.DB.prepare(`UPDATE work_items SET claimed_by = (SELECT id FROM people WHERE role = 'owner' AND status = 'active' ORDER BY created_at LIMIT 1), lease_until = ?2
  WHERE source = 'pull' AND ref = ?1 AND state = 'new' AND EXISTS (SELECT 1 FROM people WHERE role = 'owner' AND status = 'active')`).bind(ref, FOREVER).run();
// Those that came in before they were told apart.
export async function sortProposals(env) {
  const { results } = await env.DB.prepare("SELECT id, ref, payload FROM work_items WHERE kind = 'first_pr' AND state IN ('new', 'needs_decision', 'failed') AND json_type(payload, '$.proposal') IS NULL").all();
  for (const w of results.filter((x) => isProposal(parse(x.payload).files))) {
    await env.DB.prepare("UPDATE work_items SET state = 'new', problem = NULL, payload = json_set(payload, '$.proposal', json('true')), result = json_remove(result, '$.guidance', '$.guide_tries') WHERE id = ? AND state IN ('new', 'needs_decision', 'failed')").bind(w.id).run();
    await giveToOwner(env, w.ref);
  }
}
// What a proposal says and changes, as text, without the sender's GitHub name. null if GitHub didn't give it.
const MAX_PROPOSAL = 60000;
export async function proposalOf({ pr, login }) {
  const ask = async (path) => {
    const res = await fetch(`https://api.github.com/repos/${REPO}/pulls/${Number(pr)}${path}`, { headers: { accept: "application/vnd.github+json", "user-agent": "privacydatamap-manage" }, signal: AbortSignal.timeout(8000) });
    return res.ok ? res.json() : null;
  };
  try {
    const [it, files] = await Promise.all([ask(""), ask("/files?per_page=100")]);
    if (!it || !Array.isArray(files)) return null;
    const all = [`Title: ${it.title}`, String(it.body || "No description."), ...files.map((f) => `${f.status} ${f.filename}\n${f.patch || "(GitHub shows no lines for this file)"}`)].join("\n\n");
    const text = LOGIN.test(login) ? all.replace(new RegExp(login, "gi"), "(sender)") : all;
    return { text: text.slice(0, MAX_PROPOSAL), cut: text.length > MAX_PROPOSAL };
  } catch {
    return null;
  }
}
function entryOf(path) {
  const review = /^reviews\/([a-z0-9_]{1,64})\/(main|eu|gb|us|ca|au)\//.exec(path);
  if (review) return review[2] === "main" ? review[1] : `${review[1]}@${review[2]}`;
  return /^kb\/(?:evidence\/|endpoints\/)?([a-z0-9][a-z0-9_]{0,63})\.yaml$/.exec(path)?.[1] || null;
}
export const reviewOf = (path, login) => new RegExp(`^reviews/[a-z0-9_]+/(main|eu|gb|us|ca|au)/${login.toLowerCase()}\\.yaml$`).test(path);

// The number behind a GitHub name. GitHub's API allows few questions from one address without an account, and at
// Cloudflare many sites share an address. The link to someone's picture carries the same number, so ask that next.
export async function accountNumber(login) {
  const ask = (url, more) => fetch(url, { headers: { "user-agent": "privacydatamap-manage", ...more }, redirect: "manual", signal: AbortSignal.timeout(8000) }).catch(() => null);
  const missing = () => new Refused("There’s no GitHub account with that name. Check the spelling.", 404);
  const api = await ask(`https://api.github.com/users/${login}`, { accept: "application/vnd.github+json" });
  if (api?.status === 404) throw missing();
  const id = api?.ok ? (await api.json().catch(() => null))?.id : null;
  if (Number.isInteger(id)) return id;
  const picture = await ask(`https://github.com/${login}.png`);
  if (picture?.status === 404) throw missing();
  const number = /^https:\/\/avatars\.githubusercontent\.com\/u\/([1-9]\d{0,15})(?:\?|$)/.exec(picture?.headers.get("location") || "")?.[1];
  if (number) return Number(number);
  console.warn("GitHub didn't answer about a name", api?.status, picture?.status);
  throw new Refused("GitHub didn’t answer. The name may be fine: try again in a few minutes.", 502);
}

// The files of a pull request as they were when it was queued, for Claude's guidance. Text only, a few, and nothing is run.
// The sender's GitHub name is taken out. Returns null for a file that GitHub didn't give.
export async function filesOf({ files, head, login }, max = 4) {
  const wanted = (files || []).filter((f) => entryOf(f)).slice(0, max);
  const name = LOGIN.test(login) ? new RegExp(login, "gi") : null;
  const clean = (text) => (name ? text.replace(name, "(sender)") : text);
  return Promise.all(wanted.map(async (path) => {
    const res = await fetch(`https://api.github.com/repos/${REPO}/contents/${path}?ref=${head}`, {
      headers: { accept: "application/vnd.github.raw+json", "user-agent": "privacydatamap-manage" }, signal: AbortSignal.timeout(8000),
    }).catch(() => null);
    const text = res?.ok ? await readText(res, 60000).catch(() => null) : null;
    return { path: clean(path), text: text === null ? null : clean(text) };
  }));
}

// The checks of a pull request's last commit, as GitHub has them: [{ name, state }], or null if it didn't say. The review
// check is always in the list for a review, because one that never started is easy to miss.
const REVIEW_CHECK = ".github/workflows/review-pr.yml";
const CHECK_STATE = { success: "passed", skipped: "passed", neutral: "passed", action_required: "waiting", startup_failure: "blocked" };
export async function checksOf({ head, files }) {
  if (!/^[0-9a-f]{40}$/.test(head)) return null;
  try {
    const res = await fetch(`https://api.github.com/repos/${REPO}/actions/runs?head_sha=${head}&per_page=100`, {
      headers: { accept: "application/vnd.github+json", "user-agent": "privacydatamap-manage" }, signal: AbortSignal.timeout(5000), cf: { cacheTtlByStatus: { "200-299": 60 } },
    });
    if (!res.ok) return null;
    const newest = new Map();
    for (const r of (await res.json()).workflow_runs) {
      if (r.path === REVIEW_CHECK && r.event !== "pull_request_target") continue; // only main's own copy of it counts
      if (!newest.has(r.path) || newest.get(r.path).id < r.id) newest.set(r.path, r);
    }
    const list = [...newest.values()].map((r) => ({ name: line(r.name, 60), state: r.status !== "completed" ? "running" : CHECK_STATE[r.conclusion] || "failed" }));
    if (!newest.has(REVIEW_CHECK) && (files || []).some((f) => f.startsWith("reviews/"))) list.unshift({ name: "Review check", state: "missing" });
    return list;
  } catch {
    return null;
  }
}
export const SAY_CHECK = { passed: "passed", running: "is still running", waiting: "is waiting for someone to let it run on GitHub", blocked: "never started: GitHub blocked it", missing: "hasn’t run", failed: "failed" };
// What stands between this pull request and a merge, in words. Empty: nothing that we know of. publish_decisions.py has the last word.
export function inTheWay({ files, login }, checks) {
  const out = [];
  if (!files) out.push("GitHub didn’t say which files it changes.");
  else if (!files.length || !files.every((f) => reviewOf(f, login))) out.push("It changes more than the sender’s own review files, so it has to be dealt with on GitHub.");
  if (!checks) out.push("GitHub didn’t say whether its checks passed.");
  else if (!checks.length) out.push("No check has run yet.");
  else for (const c of checks) if (c.state !== "passed") out.push(`${c.name} ${SAY_CHECK[c.state]}.`);
  return out;
}

// Public information, asked without an account, so it can be refused when many ask at once.
async function changedFiles(number) {
  try {
    const res = await fetch(`https://api.github.com/repos/${REPO}/pulls/${number}/files?per_page=100`, {
      headers: { accept: "application/vnd.github+json", "user-agent": "privacydatamap-manage" }, signal: AbortSignal.timeout(8000),
    });
    if (!res.ok) return null;
    const list = await res.json();
    // A list cut off at 100 can't be trusted to be all of it.
    return list.length < 100 ? list.map((f) => String(f.filename)) : null;
  } catch {
    return null;
  }
}
