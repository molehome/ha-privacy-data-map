// The pages. Everything from outside goes through esc(), and the CSP allows no script or style but our own files.
import { accepted, canClose, POINTS } from "./accepted.js";
import { answerKinds, ANSWERS, NOT_STATED } from "./check.js";
import { editable, hasPlace, kindFor, loadItem, MAX_REASON, policiesOf, possible, whyBlocked } from "./decide.js";
import { disputed, serversOf, recordOf, TRUST_AFTER } from "./queue.js";
import { aiSettings, guidanceOf, MODELS, whyNoText, whyOff } from "./ai.js";
import { checksOf, inTheWay, reviewOf, SAY_CHECK } from "./github.js";
import { isNo, STANDARD, told } from "./publish.js";
import { readShown } from "./totp.js";
import { baseDomain, DAY, esc, isHttps, isOwn, kbData, own, parse, REPO, setting, siteJson } from "./util.js";

const LOGO = '<svg width="38" height="38" viewBox="0 0 256 256" aria-hidden="true"><path fill="#4fb3e6" fill-rule="evenodd" d="M73 72 140 145.9V240A8 8 0 0 1 132 248H14A8 8 0 0 1 6 240V145.9ZM53 248V186A20 20 0 0 1 93 186V248Z"/><g fill="#e39a1c"><circle cx="150" cy="214" r="13"/><circle cx="200.5" cy="187.8" r="13"/><circle cx="212.9" cy="144.3" r="13"/><path fill-rule="evenodd" d="M212 129.5 178 60.9A38 38 0 1 1 246 60.9ZM212 29A15 15 0 1 0 212 59 15 15 0 1 0 212 29Z"/></g></svg>';
const NAV = [["/", "Needs you"], ["/kb", "Knowledge base"], ["/reviewers", "Reviewers"], ["/requests", "Requests"], ["/health", "Health"], ["/team", "Team"]];
const ROLE = { helper: "Helper", editor: "Editor", owner: "Owner" };
const OPEN = "state IN ('new', 'preparing', 'needs_decision', 'failed')";

const num = (n) => Number(n || 0).toLocaleString("en-GB");
const many = (n, one, more) => `${num(n)} ${n === 1 ? one : more}`;
const when = (ms) => (ms ? new Date(ms).toLocaleString("en-GB", { timeZone: "Europe/London", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "");
const ago = (ms, now = Date.now()) => {
  if (!ms) return "";
  const d = Math.floor((now - ms) / DAY);
  return now - ms < 5 * 60000 ? "Now" : d < 1 ? "Today" : d === 1 ? "Yesterday" : `${d} days ago`;
};
const link = (url, text) => (isHttps(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>` : esc(text));
const initials = (name) => name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
const hidden = (name, value) => `<input type="hidden" name="${esc(name)}" value="${esc(value)}">`;
const button = (text, { value = "", name = "action", cls = "", off = false } = {}) => `<button class="btn ${cls}"${value ? ` name="${name}" value="${esc(value)}"` : ""}${off ? " disabled" : ""}>${esc(text)}</button>`;

const HEAD = (title) => `<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${esc(title)} | Privacy Data Map management</title>
<link rel="icon" href="/favicon.ico"><link rel="stylesheet" href="/manage.css"><script src="/manage.js" defer></script></head>`;

// On a phone each row becomes a card (manage.css), and each cell says which column it is.
const labelled = (html) => html.replace(/<table class="wide">([\s\S]*?)<\/table>/g, (table, inside) => {
  const heads = [...inside.matchAll(/<th scope="col">([^<]*)<\/th>/g)].map((m) => m[1]).slice(1);
  return table.replace(/<tr>(?!<th scope="col">)[\s\S]*?<\/tr>/g, (row) => { let i = -1; return row.replace(/<td(?![^>]*colspan)/g, () => { i += 1; return `<td data-column="${heads[i] || ""}"`; }); });
});

export async function shell(env, user, { title, path, body, note = "" }) {
  const { n } = await env.DB.prepare(`SELECT COUNT(*) AS n FROM work_items WHERE ${OPEN}`).first();
  const nav = NAV.map(([href, text]) => `<a href="${href}"${href === path ? ' aria-current="page"' : ""}><span>${text}</span>${href === "/" && n ? `<span class="count">${n}<span class="sr"> waiting</span></span>` : ""}</a>`).join("");
  return `${HEAD(title)}<body><a class="skip" href="#main">Skip to the page</a><div class="frame"><nav class="side" aria-label="Management">
<div class="brand">${LOGO}<div>Privacy Data Map<br><span>Management</span></div></div><div class="links">${nav}</div>
<div class="me"><span class="face" aria-hidden="true">${esc(initials(user.name))}</span><div><a href="/account"><strong>${esc(user.name)}</strong></a><br><span>${ROLE[user.role]}</span></div>
<form method="post" action="/signout"><button class="plain">Sign out</button></form></div></nav>
<main id="main">${note ? `<p class="note" role="status">${esc(note)}</p>` : ""}${labelled(body)}</main></div></body></html>`;
}

const outside = (title, body) => `${HEAD(title)}<body class="outside"><main id="main"><div class="brand dark">${LOGO}<div>Privacy Data Map<br><span>Management</span></div></div>${body}<p class="note bad" id="problem" role="alert" hidden></p><noscript><p class="note bad">Signing in needs JavaScript.</p></noscript></main></body></html>`;

// Which ways in someone has. Never shown to anyone who isn't signed in.
export async function waysOf(env, id) {
  const r = await env.DB.prepare("SELECT (SELECT COUNT(*) FROM passkeys WHERE person_id = ?1) AS keys, (SELECT COUNT(*) FROM totp WHERE person_id = ?1) AS app").bind(id).first();
  return { passkey: r.keys > 0, app: r.app > 0 };
}
const six = '<label>Six-digit code from your authenticator app<input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" required></label>';
const eight = '<label>Eight-digit code from the email<input name="mail" inputmode="numeric" autocomplete="off" maxlength="9" required></label>';

export function signinPage({ again = "", codes = false, has = null }) {
  const key = `<button class="btn go" data-passkey="signin"${again ? ` data-next="${esc(again)}"` : ""}>Use my passkey</button>`;
  if (again) return outside("Sign in", `<h1>Check it’s you</h1><p>You’re about to change people, ways to sign in, or settings.</p>${has.passkey ? key : ""}
${has.app ? `${has.passkey ? '<p class="or">or</p>' : ""}<form data-code="again" data-next="${esc(again)}">${six}<button class="btn${has.passkey ? "" : " go"}">Use this code</button></form>` : ""}`);
  return outside("Sign in", `<h1>Sign in</h1><p>There is no password. You always need two things, whichever way you choose.</p>
<section class="way"><h2>Passkey</h2><p>Your device or password manager, and your fingerprint, face or PIN.</p>${key}</section>
${codes ? `<section class="way"><h2>Authenticator app</h2><p>A code we email you, and the six digits from your app, such as 1Password.</p>
<form data-code="start"><label>Your email address<input name="email" type="email" autocomplete="email" maxlength="254" required></label><button class="btn">Email me a code</button></form>
<form data-code="verify" hidden><p role="status">If that address is on the team and uses an authenticator app, a code is on its way.</p>${eight}${six}<button class="btn go">Sign in</button><p><a href="/signin">Start again with a new code</a></p></form></section>` : ""}
<p class="muted">Lost your way in? Ask the owner for a new link.</p>`);
}

// The secret arrives by script, after a press, so that it is never part of a page that could be saved or cached.
const appSetup = (mailed) => `<div data-secret hidden><p><strong>Scan this with your authenticator app</strong>, or paste the key into it. In 1Password: edit an item, add “one-time password”.</p>
<div class="qr" data-qr></div><label>Or copy this key<input data-key readonly autocomplete="off" spellcheck="false"></label>
<form data-code="enrol">${mailed ? eight : ""}${six}<button class="btn go">Finish</button></form></div>`;
export const joinPage = (inv, token, codes = false) => outside("Join", inv
  ? `<h1>Hello ${esc(inv.name)}</h1><p>${inv.replaces ? "Make a new way in here. Your old passkeys and authenticator app stop working." : `You’re invited as ${inv.role === "helper" ? "a helper" : inv.role === "editor" ? "an editor" : "an owner"}.`} There is no password. Choose how you’ll sign in: you can add the other later.</p>
<section class="way"><h2>Passkey <span class="muted">recommended</span></h2><p>Kept by this device or your password manager, and opened with your fingerprint, face or PIN. We never see those. A fake website can’t use it.</p>
<button class="btn go" data-passkey="register" data-invite="${esc(token)}">Make my passkey</button></section>
${codes ? `<section class="way"><h2>Authenticator app</h2><p>Each time you sign in, we email you a code, and you type the six digits from your app as well.</p>
<button class="btn" data-enrol data-invite="${esc(token)}">Set up my app</button>${appSetup(false)}</section>` : ""}`
  : '<h1>That link has expired</h1><p>It works once, for three days. Ask the owner for a new one.</p>');
export const setupPage = () => outside("Set up", `<h1>Set up the first owner</h1><p>This works once. You need the setup code.</p><form id="setup"><label>Your name<input name="name" maxlength="60" autocomplete="name" required></label>
<label>Setup code<input name="setup" type="password" autocomplete="off" required></label><button class="btn go">Make my passkey</button></form>`);
export const messagePage = (title, text) => outside(title, `<h1>${esc(title)}</h1><p>${esc(text)}</p><p><a href="/">Back to the start</a></p>`);

// ---------------------------------------------------------------- Needs you
const KIND = {
  dispute: ["Disputed answer", "red"], comment: ["Comment on a review", "blue"], held: ["Review held back", "grey"], servers: ["Servers may not fit the policy", "amber"],
  first_pr: ["First pull request", "blue"], changed_answer: ["Answer has changed", "grey"], overruled: ["Our own policy, looked at again", "red"], new_entry: ["New entry", "blue"], entry_link: ["Link for an entry we have", "blue"],
  proposal: ["Proposal to change the project", "blue"],
  accepted: ["Review accepted on GitHub", "blue"], // only in the history
};
const kindOf = (item, data, payload = parse(item.payload)) => (item.kind === "new_entry" && own(data.entries, item.domain) ? KIND.entry_link : item.kind === "dispute" && isOwn(item.domain) ? ["Dispute about our own policy", "red"] : payload.proposal ? KIND.proposal : item.kind === "first_pr" && payload.trusted ? ["Pull request, trusted reviewer", "blue"] : KIND[item.kind]);
const nameOf = (item, data) => {
  const e = own(data.entries, item.domain);
  if (e) return e.region === "Worldwide" ? e.name : `${e.name}, ${e.region}`;
  const p = parse(item.payload);
  return own(data.names, item.domain)?.[0] || item.domain || p.title || "Unknown";
};
const HELD = {
  network: "Another review of this version already counts from the same network", burst: "Several reviews came from one connection close together", quick: "Sent less than a minute after the form was opened",
  no_sources: "Sent without opening any source link", disputes: "This reviewer or network already has five disputes counted in a day", servers: "The reviewer says the servers don’t fit the policy",
};

function rowState(item, user) {
  const who = item.claimed_by ? (item.claimed_by === user.id ? "Claimed by you" : `Claimed by ${item.claimed_name}`) : "Unclaimed";
  const how = item.problem ? "Came back with a problem" : item.state === "preparing" ? "Claude is working on it" : item.state === "failed" ? "Couldn’t be published" : item.first_by ? "Needs a second person" : item.kind === "dispute" && item.ready ? "Claude’s analysis is ready" : parse(item.result).guidance ? "Claude’s guidance is ready" : "";
  return [how, who].filter(Boolean).join(". ");
}

// Reviews from GitHub that count already. Nothing to decide, but good to know, and their issues stay open until someone closes them.
async function acceptedReviews(env, user, data) {
  const list = await accepted(env);
  if (!list.length) return "";
  const [able, decides] = [await canClose(env), user.role !== "helper"];
  const row = (r) => {
    const there = r.issue ? link(`https://github.com/${REPO}/issues/${r.issue}`, `issue #${r.issue}`) : r.file ? link(`https://github.com/${REPO}/blob/main/${r.file}`, `review file by ${r.login}`) : "GitHub";
    const does = (what, text, cls = "") => `<form method="post" action="/accepted/${esc(r.id)}">${button(text, { name: "do", value: what, cls })}</form>`;
    const close = !r.issue ? "" : r.closing ? '<span class="muted">Closes at the next run, within the hour</span>' : able ? does("close", "Close on GitHub", "go") : "";
    return `<li><span><strong>${esc(nameOf(r, data))}</strong><span class="sub">${POINTS} points${["gold", "silver", "bronze", "disputed"].includes(r.medal) ? `. The entry is ${MEDAL[r.medal]} now` : ""}. Sent ${esc(when(r.at))}, ${there}${r.failed ? ". <strong>GitHub couldn’t close it: do it there</strong>" : ""}</span></span>${decides ? `<span class="btns">${close}${does("seen", "Seen")}</span>` : ""}</li>`;
  };
  // Closed when it is long, so that it doesn’t push the decisions away.
  return `<details class="card accepted"${list.length <= 3 ? " open" : ""}><summary><h2>${many(list.length, "review", "reviews")} accepted on GitHub</h2></summary><ul class="ways">${list.map(row).join("")}</ul>
${list.some((r) => r.issue) ? `<p class="muted">${able ? `Close on GitHub closes the issue as completed, so the review keeps counting.</p><p class="told"><strong>They get on GitHub:</strong> “${esc(STANDARD.close)}”`  : "To close an issue, open it on GitHub and choose “Close as completed”: “not planned” would withdraw the review. It then leaves this list by itself."}</p>` : ""}</details>`;
}

export async function needsYou(env, user, url) {
  const data = await kbData(env);
  const { results } = await env.DB.prepare(`SELECT w.*, p.name AS claimed_name, EXISTS (SELECT 1 FROM dispute_analysis a WHERE a.review_id = w.ref AND a.review_at = w.version AND a.analysis <> '') AS ready
    FROM work_items w LEFT JOIN people p ON p.id = w.claimed_by WHERE w.${OPEN} ORDER BY w.kind = 'new_entry', w.created_at LIMIT 200`).all();
  const { results: going } = await env.DB.prepare("SELECT * FROM work_items WHERE state IN ('approved', 'publishing') ORDER BY updated_at LIMIT 50").all();
  const show = ["mine", "free"].includes(url.searchParams.get("show")) ? url.searchParams.get("show") : "all";
  const sets = { all: results, mine: results.filter((r) => r.claimed_by === user.id), free: results.filter((r) => !r.claimed_by) };
  const asked = url.searchParams.get("item");
  const chosen = asked || sets[show][0]?.id;
  const d = chosen ? await loadItem(env, chosen) : null;
  const row = (r) => {
    const [text, colour] = kindOf(r, data);
    return `<li><a class="row" href="/?show=${show}&amp;item=${esc(r.id)}#item"${r.id === chosen ? ' aria-current="true"' : ""}><span class="kind ${colour}">${esc(text)}</span><span class="name">${esc(nameOf(r, data))}</span><span class="sub">${esc(rowState(r, user))}</span></a></li>`;
  };
  const tab = (key, text) => `<a class="chip" href="/?show=${key}"${key === show ? ' aria-current="true"' : ""}>${text} ${sets[key].length}</a>`;
  const n = results.length;
  return `<header class="top"><h1>${n ? `${many(n, "thing needs", "things need")} a decision` : "Nothing needs a decision"}</h1><div class="chips" role="group" aria-label="Show">${tab("all", "All")}${tab("mine", "Mine")}${tab("free", "Unclaimed")}</div></header>
${await acceptedReviews(env, user, data)}<div class="split${asked ? " picked" : ""}"><section class="queue" aria-label="Queue"><ul>${sets[show].map(row).join("") || '<li class="empty">Nothing here.</li>'}</ul>
${going.length ? `<h2>Waiting to be published</h2><ul>${going.map((g) => row({ ...g, problem: null })
    .replace(/<span class="sub">[^<]*/, `<span class="sub">${g.state === "publishing" ? "Being published now" : "At the next run, within the hour"}`)).join("")}</ul>` : ""}</section>
${d?.item ? await itemArticle(env, user, d, data, url.searchParams.get("policy")) : asked ? '<article class="item" id="item"><p>That isn’t in the queue any more.</p></article>' : ""}</div>`;
}

const PART = { statement: "Wording", answer: "Answer", name: "Company", country: "Country", role: "Role", data: "What", period: "How long" };
const ANSWER = { yes: "Yes", no: "No", some: "In some cases", not_stated: "Not stated", not_checked: "Couldn’t be checked", not_applicable: "Doesn’t apply" };
const VIEW = { reviewer_right: "The reviewer is right", partly: "The reviewer is partly right", entry_right: "The entry looks right", cant_tell: "Can’t tell" };
const SURE = { high: "confident", medium: "fairly confident", low: "not confident" };
const FOUND = { page: "Their text is on the page.", elsewhere: "Their text is on another of the company’s pages.", not_found: "Their text wasn’t found. That doesn’t make it wrong: policies change, and differ by region.", none: "" };
const said = (c) => (c.period ? `${c.data}: ${c.period}` : c.name ? `${c.name} (${c.country}): ${c.role}` : c.answer ? `${ANSWER[c.answer] || c.answer}. ${c.statement}` : c.statement);
const ANSWERED = { yes: "Matches", no: "Says something different", missing: "Can’t find it", fixed: "Disputed, then corrected" };

const choose = (name, value, label) => `<label>${esc(label)}<select name="${esc(name)}">${["", ...ANSWERS].map((a) => `<option value="${a}"${a === (value || "") ? " selected" : ""}>${a ? ANSWER[a] : "Choose…"}</option>`).join("")}</select></label>`;
const area = (name, value, label, max = 400) => `<label>${esc(label)}<textarea name="${esc(name)}" rows="${Math.min(6, Math.ceil(String(value || "").length / 80) || 1)}" maxlength="${max}">${esc(value)}</textarea></label>`;
const box = (name, value, label, max = 200) => `<label>${esc(label)}<input name="${esc(name)}" value="${esc(value)}" maxlength="${max}"></label>`;
// Where on the page a statement is. Filled in from Claude's analysis, if that found the words on the page we cite.
const where = (id, e = {}) => (hasPlace(id) ? `<div class="passage">${box(`e:${id}:section`, e.section, "Heading", 120)}${box(`e:${id}:from`, e.from, "First words of the passage")}${box(`e:${id}:to`, e.to, "Last words")}</div>` : "");
function placeOf(s, d, wording) {
  const mine = own(wording?.places, s.id);
  if (mine) return mine;
  const source = d.entry?.statements.find((x) => x.id === s.id)?.source || d.entry?.policies[0].url;
  const words = String(s.policy || "").trim().split(/\s+/);
  if (!s.policy || s.policy_url !== source || /…|\.\.\.|\[/.test(s.policy)) return {};
  return words.length <= 8 ? { from: words.join(" ") } : { from: words.slice(0, 6).join(" "), to: words.slice(Math.max(6, words.length - 6)).join(" ") };
}
const PLACE = '<p class="muted">Where is it on the page? People who open the policy from our entry land there. Needed if we said nothing about this until now. Eight words at most.</p>';
const boxes = (s, wording) => Object.entries({ ...s.proposed, ...(own(wording, s.id) || {}) }).map(([part, v]) => (part === "answer" ? choose(`w:${s.id}:${part}`, v, PART[part]) : area(`w:${s.id}:${part}`, v, PART[part]))).join("");

function statementBlock(s, d, edit, wording) {
  const quote = own(parse(d.review?.quotes), s.id);
  const text = VIEW[s.view] || VIEW.cant_tell;
  return `<section class="statement"><h3>${esc(s.label)}</h3><div class="sides"><div class="side-box policy"><h4>The policy says</h4>${s.policy ? `<blockquote>${esc(s.policy)}</blockquote>` : "<p>It couldn’t be checked.</p>"}${isHttps(s.policy_url) ? link(s.policy_url, "Open the policy") : ""}</div>
<div class="side-box theirs"><h4>The reviewer says</h4><p>${esc(s.reviewer)}</p>${quote ? `<blockquote>${esc(quote)}</blockquote>` : ""}<p class="muted">${esc(FOUND[s.quote_found] || "")}</p></div>
<div class="side-box"><h4>We say</h4><p>${s.current ? esc(said(s.current)) : "Nothing about this."}</p></div></div>
<h4 class="view">Claude suggests: ${esc(text)}${s.view === "cant_tell" ? "" : ` <span class="muted">(${esc(SURE[s.sure] || SURE.low)})</span>`}</h4><p>${esc(s.reason)}</p><h4>The case against</h4><p>${esc(s.against)}</p>
${edit ? `<div class="edit"><h4>${s.current ? "Wording to publish" : "Suggested addition. Empty it to leave it out"}</h4>${boxes({ ...s }, wording)}${hasPlace(s.id) ? PLACE : ""}${where(s.id, placeOf(s, d, wording))}</div>` : ""}</section>`;
}

function reviewFacts(d) {
  const { review, entry } = d;
  if (!review) return "";
  const labels = Object.fromEntries((entry?.statements || []).map((s) => [s.id, s]));
  const quotes = parse(review.quotes);
  const rows = Object.entries(d.answers).map(([id, a]) => {
    const s = own(labels, id);
    return `<tr${a === "no" || a === "missing" ? ' class="off"' : ""}><th scope="row">${esc(s?.label || (id === "github" ? "Whole entry" : id))}${s ? `<span class="sub">${esc(said(s.current))}</span>` : ""}</th><td>${esc(id === "github" ? "Something doesn’t match: see the comment" : ANSWERED[a] || a)}${own(quotes, id) ? `<blockquote>${esc(quotes[id])}</blockquote>` : ""}</td></tr>`;
  }).join("");
  const old = entry && review.entry_hash !== entry.hash;
  const servers = serversOf(review);
  const file = /^github:(reviews\/[a-z0-9_]+\/[a-z]+\/[a-z0-9-]+\.yaml)$/.exec(review.ref || "")?.[1];
  const issue = /^github:#(\d+)$/.exec(review.ref || "")?.[1];
  return `<section><h3>The review</h3><p class="muted">Sent ${esc(when(review.confirmed_at))} ${file ? `as a ${link(`https://github.com/${REPO}/blob/main/${file}`, "review file")}` : issue ? `from GitHub, ${link(`https://github.com/${REPO}/issues/${issue}`, `issue #${issue}`)}` : "from a confirmed email address"}.${review.status === "held" ? ` <strong>Held:</strong> ${esc(HELD[review.held_reason] || HELD.burst)}.` : ""}${old ? " The entry has changed since: the wording below is today’s." : ""}</p>
${String(review.comment || "").trim() ? `<h4>Their comment</h4><blockquote class="pre">${esc(review.comment)}</blockquote>` : ""}${servers ? `<p><strong>Servers:</strong> ${esc({ fits: "fit", doesnt_fit: "don’t fit", cant_tell: "can’t tell" }[servers.verdict])}. ${esc(servers.note)}</p>` : ""}
<details><summary>All their answers</summary><div class="scroll"><table><thead><tr><th scope="col">Statement</th><th scope="col">Their answer</th></tr></thead><tbody>${rows}</tbody></table></div></details></section>`;
}

const SAY = {
  accept: { dispute: "Accept", comment: "Accept", held: "Accept", changed_answer: "Accept", overruled: "Accept", new_entry: "Publish this entry", entry_link: "Publish the changes" },
  release: "Release", dismiss: "Dismiss comment", reject: { changed_answer: "Leave it as it is", overruled: "Leave it as it is", first_pr: "Close it", new_entry: "No entry", entry_link: "Nothing to change" },
  approve: "Approve", fits: "Fits", doesnt_fit: "Doesn’t fit", cant_tell: "Can’t tell", handled: "It’s dealt with",
};
export const sayAction = (action, kind) => (typeof SAY[action] === "string" ? SAY[action] : own(SAY[action], kind) || "Reject");
function effect(d) {
  const { item, review, current } = d;
  const later = "is published at the next run, within the hour";
  if (item.kind === "new_entry" && d.entry) return "Publish the changes: they are on the website after the next run, within the hour. Nothing to change: it leaves the queue, and our entry stays as it is.";
  const text = {
    dispute: `Accept: the wording above ${later}, and the review counts.${review?.status === "held" ? " Release: the entry shows Disputed, and this stays here." : " The entry shows Disputed until this is settled."} Reject: the review is deleted for good.${isOwn(item.domain) ? " It is about our own policy, so with Reject your reason is published on our entry: don’t say who they are or quote them." : ""}`,
    comment: `Accept: the wording above ${later}. The entry’s other reviews stop counting. Dismiss: the review stays as it was.`,
    held: "Accept: the review counts now. Reject: it is deleted for good.",
    servers: "Any answer lets the review count at once. “Doesn’t fit” is noted, and waits here for a second person to agree. The website doesn’t show it.",
    first_pr: "Approve: at the next run, if nothing was pushed since and every check passed, the sender is thanked. Merging by itself is off, so it then comes back here until someone merges it on GitHub.",
    changed_answer: `Accept: the wording above ${later}. The entry’s reviews stop counting.`, overruled: `Accept: the wording above ${later}.`,
    new_entry: `Publish: the entry ${later}, without a medal until it has been read twice.`,
  }[item.kind];
  const needsEntry = ["dispute", "comment", "changed_answer", "overruled"].includes(item.kind);
  return text + (needsEntry && !current ? " Accept is off: the website shows another version of this entry than we have here, or didn’t answer. Try again in a few minutes." : "");
}

// Claude writes into the box above it (manage.js). Greyed out, with the reason beside it, while it can't.
const writers = (box, list, item, off) => `<div class="writer">${list.map(([what, text]) => `<button type="button" class="btn" data-suggest="${what}" data-item="${esc(item.id)}" aria-describedby="why-${box}"${off ? " disabled" : ""}>${text}</button>`).join("")}<span class="muted" id="why-${box}" role="status">${esc(off)}</span></div>`;
// A line under a box that says what it is for. A refusal takes its place (manage.js), so nothing on the page moves.
const hint = (name, text) => `<p class="hint" data-hint="${name}">${esc(text)}</p>`;

// Whether a pull request can be approved, before anyone presses the button.
function readiness({ payload }, checks) {
  const blocking = inTheWay(payload, checks);
  const row = (good, text) => `<li class="${good ? "yes" : "no"}">${esc(text)}</li>`;
  const own = payload.files?.length && payload.files.every((f) => reviewOf(f, payload.login));
  return `<section class="ready"><h3>${blocking.length ? "Not ready to approve" : "Ready to approve"}</h3>
<ul class="checks">${row(own, own ? "It changes only the sender’s own review files" : blocking[0])}${checks?.length ? checks.map((c) => row(c.state === "passed", `${c.name} ${SAY_CHECK[c.state]}`)).join("") : row(false, checks ? "No check has run yet" : "GitHub didn’t say whether its checks passed. Look there")}</ul>
<p>${blocking.length ? "If you approve it now, it comes back here and the sender hears nothing." : "Approve thanks the sender at the next run. Then it comes back here, for you to merge on GitHub."} ${link(`https://github.com/${REPO}/pull/${Number(payload.pr)}`, "Open it on GitHub")}</p></section>`;
}

// What the sender gets on GitHub, button by button. manage.js puts in the message someone types.
function onGithub(d, act) {
  const rows = act.map((a) => {
    const t = told(d, a);
    const words = t && STANDARD[t.key];
    return `<li><strong>${esc(sayAction(a, kindFor(d)))}:</strong> ${t ? `${esc(t.then)}, and they get:<blockquote class="pre" data-standard="${esc(words)}">${esc(words.replace("{why}", "(what you write above)"))}</blockquote>` : "nothing is posted."}</li>`;
  }).join("");
  return `<div class="told"><p><strong>What the sender sees on GitHub</strong></p><ul>${rows}</ul><p>It’s public, and is posted at the next run. “Your reason” isn’t posted: it stays in our history.</p></div>`;
}

// What Claude makes of it, on every item. Advice: the buttons are below it, and nothing is chosen in advance.
function guidanceBlock(d, off) {
  const g = guidanceOf(d);
  const box = (inner) => `<section class="guidance" aria-label="Claude’s guidance"><h3>Claude’s guidance</h3>${inner}</section>`;
  if (!g) return box(`<p class="muted">${esc(off || (d.result.guide_tries >= 3 ? "Claude couldn’t write this after three tries. It tries again tonight." : "Not written yet. It is usually here within twenty minutes, and you can decide without it."))}</p>`);
  if (g.reply) return box(`<p>${esc(g.about)}</p><div class="sides"><div class="side-box"><h4>For</h4><p>${esc(g.case_for)}</p></div><div class="side-box"><h4>Against</h4><p>${esc(g.case_against)}</p></div></div>
${g.unchecked.length ? `<h4>Not checked</h4><ul>${g.unchecked.map((u) => `<li>${esc(u)}</li>`).join("")}</ul>` : ""}<label>A reply you could post<textarea id="suggested" rows="7">${esc(g.reply)}</textarea></label>
<div class="writer"><button type="button" class="btn" data-copy="suggested">Copy the reply</button><span class="muted" role="status">Nothing is posted from here. Change it, copy it, and paste it on GitHub.</span></div><p class="muted">Written ${esc(when(g.at))}. It can be wrong. You decide.</p>`);
  const choice = g.decision === "unsure" ? "Claude can’t tell" : `Claude would choose: ${sayAction(g.decision, kindFor(d))}`;
  return box(`<p>${esc(g.about)}</p><h4>${esc(choice)}${g.decision === "unsure" ? "" : ` <span class="muted">(${esc(SURE[g.sure] || SURE.low)})</span>`}</h4>
<div class="sides"><div class="side-box"><h4>${g.decision === "unsure" ? "For a change" : "For"}</h4><p>${esc(g.case_for)}</p></div><div class="side-box"><h4>Against</h4><p>${esc(g.case_against)}</p></div></div>
${g.unchecked.length ? `<h4>Not checked</h4><ul>${g.unchecked.map((u) => `<li>${esc(u)}</li>`).join("")}</ul>` : ""}<p class="muted">Written ${esc(when(g.at))}. It can be wrong. You decide.</p>`);
}

// A link for an entry that exists: its statements in boxes. Only what was changed is published.
function changeEntry(d, data, can, asked, edit) {
  const { payload, item } = d;
  const all = policiesOf(data.entries, item.domain);
  const keyOf = (e) => Object.keys(data.entries).find((k) => data.entries[k] === e);
  const entry = all.find((e) => keyOf(e) === asked) || all.find((e) => keyOf(e) === edit?.key) || all.find((e) => e.policies.some((p) => p.url === payload.url)) || d.entry;
  const key = keyOf(entry);
  const mine = edit?.key === key ? edit : null;
  const known = entry.policies.some((p) => p.url === payload.url);
  const intro = `<section><p>Someone sent a link to a policy for an entry we have. ${payload.url ? link(payload.url, "Open the policy they sent") : ""}</p>${known ? '<p class="note">Our entry cites this page already. Unless the page has changed, there is nothing to do.</p>' : ""}</section>`;
  if (!can) return intro;
  const chips = all.length > 1 ? `<div class="chips" role="group" aria-label="Which policy">${all.map((e) => `<a class="chip" href="/?item=${esc(item.id)}&amp;policy=${esc(keyOf(e))}#item"${e === entry ? ' aria-current="true"' : ""}>${esc(e.region)}</a>`).join("")}</div>` : "";
  const from = mine?.source.url || (known || !payload.url ? entry.policies[0].url : payload.url);
  const pages = [...entry.policies.map((p) => [p.url, p.title]), ...(known || !payload.url ? [] : [[payload.url, "The page they sent"]])];
  return `${intro}<section class="edit"><h3>Change our entry</h3>${hidden("policy", key)}${hidden("policy_version", entry.hash)}${chips}
<p class="muted">Open what is wrong and correct it. Only what you change is published. For each change, give the first words of the passage, so that people can find it: eight words at most.</p>
<label>The changes come from<select name="from_url">${pages.map(([url, title]) => `<option value="${esc(url)}"${url === from ? " selected" : ""}>${esc(title)}</option>`).join("")}</select></label>
${known || !payload.url ? "" : `<div class="passage two">${box("from_title", mine?.source.title, "Title of the page they sent", 120)}${box("from_version", mine?.source.version, "Its date or version", 120)}</div><p class="muted">A page that is new to the entry costs this policy its Bronze medal, until it has been read twice. People’s reviews stop counting with any change.</p>`}
${entry.statements.map((s) => `<details class="change"${own(mine?.wording, s.id) ? " open" : ""}><summary>${esc(s.label)}<span class="sub">${esc(said(s.current))}</span></summary>${boxes({ id: s.id, proposed: s.current }, mine?.wording)}${where(s.id, own(mine?.evidence, s.id))}</details>`).join("")}</section>`;
}

async function itemArticle(env, user, d, data, asked) {
  const { item, payload, work, result } = d;
  const [kind, colour] = kindOf(item, data, payload);
  const [no, notes, history, checks] = await Promise.all([
    whyBlocked(env, user, d),
    env.DB.prepare("SELECT r.*, p.name FROM recommendations r JOIN people p ON p.id = r.person_id WHERE r.item_id = ? ORDER BY r.at").bind(item.id).all(),
    env.DB.prepare("SELECT d.*, p.name FROM decisions d LEFT JOIN people p ON p.id = d.person_id WHERE d.item_id = ? ORDER BY d.at DESC LIMIT 20").bind(item.id).all(),
    item.kind === "first_pr" && !payload.proposal ? checksOf(payload) : null,
  ]);
  const open = ["new", "preparing", "needs_decision", "failed"].includes(item.state);
  const others = item.claimed_by && item.claimed_by !== user.id && item.lease_until > Date.now() && (item.claimed_role !== "helper" || user.role === "helper");
  const can = open && !no && !others;
  const decides = user.role !== "helper";
  const used = notes.results.filter((r) => r.version === item.version && r.wording).at(-1);
  const wording = used ? parse(used.wording) : null;
  const wantsWording = ["dispute", "comment", "changed_answer", "overruled"].includes(item.kind);
  let middle = "";
  if (work?.statements.length) middle = `<section><h3>Claude’s analysis</h3><p>${esc(work.summary)}</p></section>${work.statements.map((s) => statementBlock(s, d, can && wantsWording, wording)).join("")}`;
  else if (work) middle = `<section><h3>Claude’s analysis</h3><p>${esc(work.summary)}</p></section>`;
  if (wantsWording && !work?.statements.length && can) {
    const list = editable(d);
    middle += `<section class="edit"><h3>Wording to publish</h3><p class="muted">${work ? "Claude suggests no change." : "There is no analysis yet. You can settle it without one: read the policy, then change what is wrong."}</p>${PLACE}${list.map((s) => `<fieldset><legend>${esc(s.label)}</legend>${boxes(s, wording)}${where(s.id, placeOf(s, d, wording))}${isHttps(d.entry.statements.find((x) => x.id === s.id)?.source) ? link(d.entry.statements.find((x) => x.id === s.id).source, "Open the policy") : ""}</fieldset>`).join("")}</section>`;
  }
  if (item.kind === "new_entry") middle = d.entry ? changeEntry(d, data, can, asked, wording?.edit) : newEntry(d, data, can, wording?.draft);
  if (item.kind === "first_pr") middle = `<section><h3>${esc(payload.title)}</h3><p>From ${link(`https://github.com/${payload.login}`, payload.login)}. ${link(`https://github.com/${REPO}/pull/${Number(payload.pr)}/files`, `Read pull request #${Number(payload.pr)}`)}</p>
${payload.files ? `<ul class="files">${payload.files.map((f) => `<li><code>${esc(f)}</code></li>`).join("")}</ul>` : "<p><strong>GitHub didn’t say which files it changes.</strong> Look there first.</p>"}</section>${open ? readiness(d, checks) : ""}`;
  if (payload.proposal) middle = `<section><h3>${esc(payload.title)}</h3><p>From ${link(`https://github.com/${payload.login}`, payload.login)}. It changes how the project works, so it isn’t decided here: answer, merge or close it on GitHub. Once it’s closed or merged there, it leaves this list by itself.</p>
<p><a class="btn go" href="https://github.com/${REPO}/pull/${Number(payload.pr)}" target="_blank" rel="noopener noreferrer">Open #${Number(payload.pr)} on GitHub</a></p><details><summary>${many(payload.files.length, "file", "files")} it changes</summary><ul class="files">${payload.files.map((f) => `<li><code>${esc(f)}</code></li>`).join("")}</ul></details></section>`;
  if (item.kind === "servers" && d.entry) middle = `<section><div class="sides">${["regions", "transfers"].map((id) => d.entry.statements.find((s) => s.id === id)).filter(Boolean).map((s) => `<div class="side-box policy"><h4>${esc(s.label)}</h4><p>${esc(said(s.current))}</p>${link(s.source, "Open the policy")}</div>`).join("")}</div>
<p>${link(`https://github.com/${REPO}/blob/main/kb/endpoints/${baseDomain(item.domain)}.yaml`, "The servers in the code, with file and line")}</p><p class="muted">An address shows where a connection goes, not where data is kept. It may be there for other regions.</p>
${item.first_by ? `<p><strong>${esc(item.first_name)}</strong> says it doesn’t fit: ${esc(result.first_reason)}</p>` : ""}</section>`;

  const github = item.source === "issue" || item.source === "pull" || /^github:#/.test(d.review?.ref || "");
  const act = possible(d, user);
  const claudeOff = await whyOff(env);
  const noText = claudeOff || whyNoText(d);
  const kind_ = kindFor(d);
  const off = (a) => a === "accept" && wantsWording && !d.current;
  const published = isOwn(item.domain) && item.kind === "dispute";
  const tells = github && decides ? act.map((a) => told(d, a)).filter(Boolean) : [];
  const [nos, yeses] = [tells.some(isNo), tells.some((t) => !isNo(t))];
  const form = can && payload.proposal ? (decides ? `<section class="decide"><div class="btns">${button("It’s dealt with", { value: "handled" })}</div><p class="muted">Takes it off this list. Nothing changes on GitHub.</p></section>` : "") : can ? `<section class="decide">${area("reason", "", published ? "Your reason (published if you reject it)" : "Your reason (for the team only)", MAX_REASON)}
${hint("reason", decides ? `Needed for every decision. ${published ? "With Reject, it’s published on our entry." : "It stays in our history and is never posted."}` : "Shown to the editor who decides.")}
${writers("reason", [["reason", "Generate me a reason"]], item, noText)}
${tells.length ? `${area("reply", "", "Message to the sender (public)", 1000)}
${hint("reply", nos && yeses ? "With a no, say why: it’s needed. With a yes, a few words are optional." : nos ? "Say why: it’s needed with a no." : "Optional: a few words that go after the thank-you.")}
${writers("reply", [...(yeses ? [["thanks", "Generate me a thank-you"]] : []), ...(nos ? [["reply", "Generate me an explanation"]] : [])], item, noText)}` : ""}
<div class="btns">${decides ? act.map((a, i) => (a === "reject" && item.source === "review"
    ? `<button type="button" class="btn" popovertarget="sure" data-sure>Reject…</button><div popover id="sure" class="sure" role="dialog" aria-labelledby="sure-title"><h3 id="sure-title">Reject this review?</h3><p>It’s deleted for good. This can’t be undone.</p><div class="pair">${button(published ? "Reject and publish my reason" : "Yes, reject it", { value: a, cls: "no" })}<button type="button" class="btn" popovertarget="sure" popovertargetaction="hide">Cancel</button></div></div>`
    : button(sayAction(a, kind_), { value: a, cls: i ? "" : "go", off: off(a) }))).join("")
    : act.map((a) => `<button class="btn" formaction="/items/${esc(item.id)}/recommend" name="recommend" value="${a}">Recommend: ${esc(sayAction(a, kind_))}</button>`).join("")}</div>
${!decides ? "" : github ? onGithub(d, act) : item.source === "review" && act.includes("reject") ? `<p class="told">The sender won’t hear about this. ${/^github:/.test(d.review?.ref || "") ? "They sent a review file, and we can’t reply to those from here yet: write to them on their pull request." : "They reviewed by email, and we don’t keep the address."}</p>` : ""}<p class="muted">${decides ? esc(effect(d)) : "An editor decides. Your recommendation and any wording you changed are shown to them."}</p></section>` : "";
  const why = no || (others ? `${item.claimed_name} has this one.` : "");
  const small = (path, text) => `<form method="post" action="/items/${esc(item.id)}/${path}"><button class="btn plain">${text}</button></form>`;
  return `<article class="item" id="item"><p class="back"><a href="/">Back to the queue</a></p><header><div><p class="kind ${colour}">${esc(kind)}</p><h2>${esc(nameOf(item, data))}</h2>
<p class="muted">${esc(d.entry?.region ? `${d.entry.region} policy. ` : "")}Here since ${esc(when(item.created_at))}</p></div><div class="claim">${open && !item.claimed_by && !no ? small("claim", "Claim it") : item.claimed_by === user.id ? small("pass", "Pass to someone else") : ""}</div></header>
${item.problem ? `<p class="note bad"><strong>It came back:</strong> ${esc(item.problem)}</p>` : ""}${why && open ? `<p class="note">${esc(why)}</p>` : ""}
${item.state === "approved" && result.action !== "reject" ? `<form method="post" action="/items/${esc(item.id)}/decide" class="note"><p>Decided. It’s published at the next run.</p>${decides && !no ? button("Undo", { value: "undo" }) : ""}</form>` : ""}
<form method="post" action="/items/${esc(item.id)}/decide" data-once>${hidden("version", item.version)}${hidden("written", d.written)}${open ? guidanceBlock(d, claudeOff) : ""}${reviewFacts(d)}${middle}${form}</form>
<section><h3>Notes</h3>${notes.results.map((r) => `<div class="said"><p><strong>${esc(r.name)}</strong> <span class="muted">${esc(when(r.at))}</span>${r.action ? ` recommends <strong>${esc(sayAction(r.action, kind_))}</strong>` : ""}</p><p class="pre">${esc(r.text)}</p>${r === used ? '<p class="muted">Their wording is in the boxes above.</p>' : ""}</div>`).join("") || '<p class="muted">None yet.</p>'}
${open ? `<form method="post" action="/items/${esc(item.id)}/note" class="inline">${area("text", "", "Add a note for the team", 2000)}${no ? "" : writers("note", [["note", "Generate me a note for the team"]], item, noText)}${button("Add note")}</form>` : ""}</section>
${history.results.length ? `<details><summary>What happened so far</summary>${historyList(history.results, data)}</details>` : ""}</article>`;
}

function newEntry(d, data, can, suggested) {
  const { payload, result, item } = d;
  const x = suggested || result.draft || {};
  const url = x.policy?.url || payload.url || "";
  const differ = new Set(result.agreement?.differ || []);
  const ev = (id) => { const e = own(x.evidence, id) || {}; return `<div class="passage">${box(`d:${id}.section`, e.section, "Heading", 120)}${box(`d:${id}.from`, e.from, "First words of the passage")}${box(`d:${id}.to`, e.to, "Last words")}</div>`; };
  const second = (id) => {
    if (!differ.has(id)) return "";
    const s = result.second || {};
    const v = id.startsWith("answers.") ? own(s.answers, id.slice(8)) : s[id];
    return `<p class="differs"><strong>The second reading differs:</strong> ${esc(Array.isArray(v) ? v.map(said).join("; ") : v ? said(v) : "nothing")}</p>`;
  };
  const kinds = answerKinds(data.questions);
  const pad = (list, min) => [...(list || []), ...Array(Math.max(1, min - (list || []).length)).fill({})];
  const fields = data.questions.map((q) => {
    const id = q.field;
    let inner;
    if (id === "controllers") inner = pad(x.controllers, 1).slice(0, 4).map((c, i) => `<div class="passage">${box(`d:controllers.${i}.name`, c.name, "Company")}${box(`d:controllers.${i}.country`, c.country, "Country code")}${box(`d:controllers.${i}.role`, c.role, "Role")}</div>${ev(`controllers.${i}`)}`).join("");
    else if (id === "retention") inner = pad(x.retention, 1).slice(0, 8).map((r, i) => `<div class="passage two">${box(`d:retention.${i}.data`, r.data, "What", 300)}${box(`d:retention.${i}.period`, r.period, "How long", 300)}</div>${ev(`retention.${i}`)}`).join("");
    else {
      const key = id.startsWith("answers.") ? id.slice(8) : null;
      const v = (key ? own(x.answers, key) : x[id]) || {};
      inner = `${key && kinds[key] === "standard" ? choose(`d:${id}.answer`, v.answer, "Answer") : ""}${area(`d:${id}`, v.statement, "In our own words")}${ev(id)}`;
    }
    return `<fieldset${differ.has(id) ? ' class="look"' : ""}><legend>${q.n}. ${esc(q.question)}</legend>${second(id)}${inner}</fieldset>`;
  }).join("");
  const intro = `<section><p>${payload.issue ? `Asked for in ${link(`https://github.com/${REPO}/issues/${Number(payload.issue)}`, `issue #${Number(payload.issue)}`)}. ` : item.source === "request" ? "Asked for on the website. " : "A link to its policy was sent through the website. "}${url ? link(url, "Open the policy") : "Nobody has given a link to its policy yet."}</p>
${result.agreement ? `<p><strong>Claude read it twice.</strong> The two readings agree on ${result.agreement.agree} of ${result.agreement.of} questions. Check those marked in colour first.</p>${result.problems?.length ? `<p class="note bad">To fix: ${esc(result.problems.join(". "))}</p>` : ""}` : url ? '<p class="muted">Not read yet. You can fill it in yourself.</p>' : ""}</section>`;
  if (!can) return intro;
  return `${intro}<div class="link-row">${box("url", url, "Link to the privacy policy", 300)}<button class="btn" formaction="/items/${esc(item.id)}/policy">Save the link</button></div>
<details class="entry"${result.draft || suggested ? " open" : ""}><summary>The entry</summary><p class="muted">Read the whole policy first. Where it is silent, write exactly “${NOT_STATED}”.</p>
<div class="passage two">${hidden("d:policy.url", url)}${box("d:policy.title", x.policy?.title, "Title of the policy", 120)}${box("d:policy.version", x.policy?.version, "Its date or version", 120)}${box("d:vendor", x.vendor, "Who runs the service", 120)}${box("d:about_source", x.about_source, "Link to the integration’s documentation", 300)}</div>
<label>Which region is this policy for?<select name="d:scope">${[["global", "Worldwide"], ["EU", "EU/EEA"], ["GB", "UK"], ["US", "US"], ["CA", "Canada"], ["AU", "Australia"]].map(([v, t]) => `<option value="${v}"${v === x.scope ? " selected" : ""}>${t}</option>`).join("")}</select></label>
${area("d:about", x.about, "What the integration does, in a sentence or two", 600)}${fields}</details>`;
}

// ---------------------------------------------------------------- history
const DID = {
  claimed: "claimed", passed_on: "passed on", accept: "accepted", release: "released", reject: "rejected", dismiss: "dismissed the comment on", undone: "took back the decision on", recommended: "made a recommendation on", noted: "added a note to", asked_reason: "asked Claude for a reason for", asked_note: "asked Claude for a note on", asked_reply: "asked Claude for an explanation for the sender of", asked_thanks: "asked Claude for a thank-you for the sender of",
  approve: "approved", handled: "dealt with", fits: "said the servers fit for", cant_tell: "couldn’t tell about the servers of", doesnt_fit: "agreed the servers don’t fit for", doesnt_fit_first: "said the servers don’t fit for",
  overruled: "overruled the owner on", published: "Published", prepared: "Claude prepared", trusted_reviewer: "Approved, from a trusted reviewer:", policy_link: "added the policy’s link for",
  invited: "invited", new_link: "sent a new link to", joined: "joined", set_up: "set up this dashboard", passkey_added: "added a passkey", passkey_removed: "removed one of their passkeys", totp_added: "added an authenticator app", totp_removed: "removed their authenticator app", role: "changed the role of", removed: "removed", company_added: "added a company for", company_removed: "removed a company for", identity_added: "added an address or account of their own",
  trusted: "trusted reviewer", untrusted: "stopped trusting reviewer", settings: "changed the settings",
  seen: "saw", close_asked: "asked to close on GitHub:", closed: "Closed on GitHub:", close_failed: "Couldn’t be closed on GitHub:",
};
function historyList(rows, data, names = {}, user = null) {
  return `<ol class="history">${rows.map((r) => {
    const detail = parse(r.detail);
    const what = ["team", "reviewer", "settings"].includes(r.kind) ? [own(names, detail.who) || detail.login || "", detail.role ? `(${ROLE[detail.role] || ""})` : "", r.kind === "settings" ? detail.what || "" : ""].filter(Boolean).join(" ")
      : `${nameOf({ domain: r.domain, payload: "{}" }, data)}${r.domain ? "" : " item"} (${(KIND[r.kind]?.[0] || r.kind).toLowerCase()})`;
    const over = user?.role === "editor" && r.kind === "dispute" && r.action === "reject" && r.role === "owner" && isOwn(r.domain)
      ? `<details><summary>Overrule…</summary><form method="post" action="/decisions/${esc(r.id)}/overrule">${area("reason", "", "Your reason (published beside the owner’s)", MAX_REASON)}${button("Look at it again", { cls: "go" })}</form></details>` : "";
    return `<li><span class="time">${esc(when(r.at))}</span><div>${r.name ? `<strong>${esc(r.name)}</strong> ` : ""}${esc(DID[r.action] || r.action)} ${esc(what)}${r.reason ? `<span class="sub">“${esc(r.reason)}”</span>` : ""}${over}</div></li>`;
  }).join("")}</ol>`;
}

// ---------------------------------------------------------------- Knowledge base
const MEDAL = { gold: "Gold", silver: "Silver", bronze: "Bronze", disputed: "Disputed", none: "No medal yet" };
const MEDAL_RANK = ["none", "bronze", "silver", "gold"];
export async function knowledge(env, user, url) {
  const data = await kbData(env);
  const medals = (await siteJson(env, "/api/medals"))?.entries || null;
  const { results: work } = await env.DB.prepare(`SELECT domain, kind, id FROM work_items WHERE ${OPEN}`).all();
  const byDomain = {};
  for (const [key, e] of Object.entries(data.entries)) {
    const row = (byDomain[e.domain] ||= { domain: e.domain, name: e.name, installs: e.installs, policies: 0, asked: 0, gaps: [], incomplete: e.status === "incomplete", medal: "none", where: "", work: [] });
    row.policies += 1;
    if (e.asked) row.asked += 1;
    row.gaps.push(...e.gaps);
    const m = medals && own(medals, key);
    if (m?.disputed) row.medal = "disputed";
    else if (m && row.medal !== "disputed" && MEDAL_RANK.indexOf(m.medal) > MEDAL_RANK.indexOf(row.medal)) { row.medal = m.medal; row.where = e.region; }
  }
  for (const w of work) own(byDomain, baseDomain(w.domain))?.work.push(w);
  const all = Object.values(byDomain).sort((a, b) => (b.installs || 0) - (a.installs || 0) || a.name.localeCompare(b.name));
  const top = all.slice(0, 20);
  const has = (r) => MEDAL_RANK.indexOf(r.medal) > 1; // checked by a person: Bronze is AI alone
  const state = (r) => (has(r) ? "m" : r.asked === r.policies ? "r" : "t");
  const n = { m: 0, r: 0, t: 0 };
  top.forEach((r) => { n[state(r)] += 1; });
  const FILTER = {
    used: ["Most used", () => true], unasked: ["Not asked yet", (r) => r.asked < r.policies], asked: ["Asked", (r) => r.asked === r.policies], gaps: ["Couldn’t check", (r) => r.gaps.length || r.incomplete],
    changed: ["Answer changed", (r) => r.work.some((w) => w.kind === "changed_answer")], disputed: ["Disputed", (r) => r.medal === "disputed"], medal: ["Checked by a person", has],
  };
  const f = own(FILTER, url.searchParams.get("f")) ? url.searchParams.get("f") : "used";
  const q = (url.searchParams.get("q") || "").trim().slice(0, 60);
  const match = all.filter(FILTER[f][1]).filter((r) => !q || `${r.name} ${r.domain}`.toLowerCase().includes(q.toLowerCase()));
  const shown = url.searchParams.get("all") ? match : match.slice(0, 25);
  const query = (more) => `/kb?${new URLSearchParams({ ...(q ? { q } : {}), ...more })}`;
  const house = (r) => `<svg class="house ${state(r)}" viewBox="0 0 146 180" aria-hidden="true"><path d="M73 6 138 78V166A8 8 0 0 1 130 174H16A8 8 0 0 1 8 166V78ZM53 174V120A20 20 0 0 1 93 120V174Z" fill-rule="evenodd" stroke-width="8"/></svg>`;
  return `<header class="top"><h1>${medals ? `${n.m} of the top 20 ${n.m === 1 ? "has" : "have"} been checked by a person` : "Knowledge base"}</h1></header>${medals ? "" : '<p class="note bad">The website didn’t answer, so medals can’t be shown right now.</p>'}
<section class="card" aria-label="Top 20 progress"><div class="houses" role="img" aria-label="One house for each of the 20 most used integrations">${top.map(house).join("")}</div>
<ul class="key"><li><i class="m"></i>${n.m} ${n.m === 1 ? "has" : "have"} been checked by a person</li><li><i class="r"></i>${n.r} asked every question, waiting for a reviewer</li><li><i class="t"></i>${n.t} still to ask</li></ul></section>
<form class="find" method="get" action="/kb"><label>Find an integration<input type="search" name="q" value="${esc(q)}" maxlength="60"></label>${hidden("f", f)}<button class="btn">Find</button></form>
<div class="chips" role="group" aria-label="Show">${Object.entries(FILTER).map(([k, [t]]) => `<a class="chip" href="${esc(query({ f: k }))}"${k === f ? ' aria-current="true"' : ""}>${t}</a>`).join("")}</div>
<div class="scroll"><table class="wide"><thead><tr><th scope="col">Integration</th><th scope="col">Installs</th><th scope="col">Policies</th><th scope="col">21 questions</th><th scope="col">Couldn’t check</th><th scope="col">In the queue</th><th scope="col">Medal</th></tr></thead><tbody>
${shown.map((r) => `<tr><th scope="row"><a href="${esc(env.SITE_ORIGIN)}/kb/${esc(r.domain)}/" target="_blank" rel="noopener">${esc(r.name)}</a></th><td>${r.installs == null ? "Unknown" : num(r.installs)}</td><td>${r.policies}</td><td>${r.asked === r.policies ? "Asked" : r.asked ? `${r.asked} of ${r.policies}` : '<span class="muted">Not yet</span>'}</td>
<td>${r.incomplete ? '<strong class="red">Policy not read</strong>' : r.gaps.length ? `<details><summary>${many(r.gaps.length, "thing", "things")}</summary><ul>${r.gaps.map((g) => `<li>${esc(g)}</li>`).join("")}</ul></details>` : ""}</td>
<td>${r.work.length ? `<a href="/?item=${esc(r.work[0].id)}">${many(r.work.length, "item", "items")}</a>` : ""}</td><td class="medal ${r.medal}">${medals ? `${MEDAL[r.medal]}${has(r) && r.policies > 1 ? `, ${esc(r.where)}` : ""}` : "Unknown"}</td></tr>`).join("") || '<tr><td colspan="7">Nothing matches.</td></tr>'}</tbody></table></div>
${shown.length < match.length ? `<p><a class="more" href="${esc(query({ f, all: "1" }))}">Show all ${num(match.length)} integrations</a></p>` : ""}`;
}

// ---------------------------------------------------------------- Reviewers
export async function reviewers(env, user) {
  const { DB } = env;
  const [seen, trusted, mail] = await Promise.all([
    DB.prepare(`SELECT reviewer_hash AS hash, ref, answers, status, confirmed_at FROM reviews WHERE source = 'github' AND status IN ('confirmed', 'held') ORDER BY confirmed_at`).all(),
    DB.prepare("SELECT t.*, p.name FROM trusted_reviewers t LEFT JOIN people p ON p.id = t.trusted_by").all(),
    DB.prepare("SELECT COUNT(DISTINCT reviewer_hash) AS people, COUNT(*) AS n FROM reviews WHERE source = 'email' AND status = 'confirmed'").first(),
  ]);
  const by = {};
  const get = (hash) => (by[hash] ||= { hash, login: "", reviews: 0, disputes: 0, fixed: 0, last: 0, trust: null });
  for (const r of seen.results) {
    const x = get(r.hash);
    x.login ||= /^github:reviews\/.*\/([a-z0-9-]+)\.yaml$/.exec(r.ref || "")?.[1] || "";
    x.reviews += 1;
    x.last = Math.max(x.last, r.confirmed_at);
    const answers = parse(r.answers);
    if (disputed(answers).length) x.disputes += 1;
    if (Object.values(answers).includes("fixed")) x.fixed += 1;
  }
  for (const t of trusted.results) Object.assign(get(t.hash), { login: t.login, trust: t });
  const rows = Object.values(by).sort((a, b) => Boolean(b.trust) - Boolean(a.trust) || b.reviews - a.reviews);
  const decides = user.role !== "helper";
  const records = Object.fromEntries(await Promise.all(rows.map(async (r) => [r.hash, await recordOf(env, r.hash)])));
  const goAhead = (await setting(env, "trusted_go_ahead", "off")) === "on";
  return `<header class="top"><h1>Reviewers</h1></header><p class="lede">People who review on GitHub. ${goAhead ? "A trusted person’s review files are merged without waiting for us, once every check has passed." : "Everyone’s pull requests are looked at first, trusted or not. The owner can change that on the Health page."} You can trust someone after ${TRUST_AFTER} accepted reviews, with none turned down. It never makes their reviews count for more.</p>
<div class="scroll"><table class="wide"><thead><tr><th scope="col">Reviewer</th><th scope="col">Reviews</th><th scope="col">Led to a correction</th><th scope="col">Open disputes</th><th scope="col">Rejected</th><th scope="col">Last review</th><th scope="col">Trusted</th></tr></thead><tbody>
${rows.map((r) => `<tr><th scope="row">${r.login ? link(`https://github.com/${r.login}`, r.login) : '<span class="muted">Reviewed by issue: see GitHub</span>'}</th><td>${r.reviews}</td><td>${r.fixed}</td><td>${r.disputes}</td><td>${records[r.hash].rejected}</td><td>${esc(ago(r.last))}</td>
<td>${r.trust ? `Yes, by ${esc(r.trust.name || "someone who left")}` : "No"}${decides && r.login && (r.trust || records[r.hash].enough) ? `<details><summary>${r.trust ? "Stop" : "Trust"}…</summary><form method="post" action="/reviewers/${r.trust ? "untrust" : "trust"}">${hidden("hash", r.hash)}${hidden("login", r.login)}${area("reason", "", "Your reason", MAX_REASON)}${button(r.trust ? "Stop trusting" : "Trust them", { cls: r.trust ? "no" : "go" })}</form></details>` : ""}</td></tr>`).join("") || '<tr><td colspan="7">Nobody has reviewed on GitHub yet.</td></tr>'}</tbody></table></div>
<p>Another ${many(mail.people, "person has", "people have")} sent ${many(mail.n, "review", "reviews")} by email. We don’t know who they are, so they can’t be trusted or listed.</p>`;
}

// ---------------------------------------------------------------- Requests
export async function requests(env) {
  const data = await kbData(env);
  const [asked, links, items] = await Promise.all([
    env.DB.prepare("SELECT * FROM requests ORDER BY count DESC, last_at DESC LIMIT 200").all(),
    env.DB.prepare("SELECT domain, url, MIN(created_at) AS at FROM policy_submissions GROUP BY domain, url ORDER BY at DESC LIMIT 100").all(),
    env.DB.prepare("SELECT id, source, ref, state FROM work_items WHERE kind = 'new_entry'").all(),
  ]);
  const item = Object.fromEntries(items.results.map((i) => [`${i.source}|${i.ref}`, i]));
  const at = (i) => (!i ? '<span class="muted">Tonight</span>' : i.state === "done" ? "Settled" : `<a href="/?item=${esc(i.id)}">In the queue</a>`);
  const name = (d) => own(data.names, d)?.[0] || d;
  return `<header class="top"><h1>Requests</h1></header><section><h2>Integrations people asked for</h2><div class="scroll"><table class="wide"><thead><tr><th scope="col">Integration</th><th scope="col">Asked by</th><th scope="col">Installs</th><th scope="col">Last asked</th><th scope="col">Where it is</th></tr></thead><tbody>
${asked.results.map((r) => `<tr><th scope="row">${esc(name(r.domain))}</th><td>${many(r.count, "network", "networks")}</td><td>${num(own(data.names, r.domain)?.[1])}</td><td>${esc(ago(r.last_at))}</td><td>${own(data.entries, r.domain) ? "Published" : at(item[`request|${r.domain}`])}</td></tr>`).join("") || '<tr><td colspan="5">None.</td></tr>'}</tbody></table></div></section>
<section><h2>Links to policies we couldn’t find</h2><p class="muted">Anyone can send these. Check where a link goes before you open it.</p><div class="scroll"><table class="wide"><thead><tr><th scope="col">Integration</th><th scope="col">Link</th><th scope="col">Sent</th></tr></thead><tbody>
${links.results.map((l) => `<tr><th scope="row">${esc(name(l.domain))}</th><td class="url">${link(l.url, l.url)}</td><td>${esc(ago(l.at))}</td></tr>`).join("") || '<tr><td colspan="3">None.</td></tr>'}</tbody></table></div></section>`;
}

// ---------------------------------------------------------------- Health
const dayOf = (ms) => new Date(ms).toISOString().slice(0, 10);
export const weekOf = (ms) => dayOf(ms - ((new Date(ms).getUTCDay() + 6) % 7) * DAY); // Monday, as in site/worker/share.js
const REVEAL_AT = 10; // as in site/worker/share.js
export async function health(env, user, now = Date.now()) {
  const { DB } = env;
  const data = await kbData(env);
  const [live, medals, work, reviews, ran, ai, spent] = await Promise.all([
    siteJson(env, "/data/kb.json"), siteJson(env, "/api/medals"),
    DB.prepare("SELECT state, COUNT(*) AS n, MIN(created_at) AS oldest FROM work_items GROUP BY state").all(),
    DB.prepare("SELECT COUNT(*) AS n, COALESCE(SUM(confirmed_at > ?), 0) AS recent FROM reviews WHERE status = 'confirmed'").bind(now - 7 * DAY).first(),
    DB.prepare("SELECT key, value FROM settings WHERE key LIKE 'ran_%'").all(), aiSettings(env),
    DB.prepare("SELECT COALESCE(SUM(cost), 0) AS cost, COUNT(*) AS n FROM ai_usage WHERE month = ?").bind(new Date(now).toISOString().slice(0, 7)).first(),
  ]);
  const state = Object.fromEntries(work.results.map((w) => [w.state, w]));
  const open = ["new", "preparing", "needs_decision", "failed"].reduce((a, s) => a + (state[s]?.n || 0), 0);
  const oldest = Math.min(...["new", "preparing", "needs_decision", "failed"].map((s) => state[s]?.oldest || now));
  const last = Object.fromEntries(ran.results.map((r) => [r.key, Number(r.value)]));
  const behind = live ? Object.keys(data.entries).filter((k) => own(live, k)?.hash !== data.entries[k].hash).length + Object.keys(live).filter((k) => !own(data.entries, k)).length : null;
  const m = medals && Object.values(medals.entries);
  const fig = (label, value, sub, warn = false) => `<div class="fig"><dt>${esc(label)}</dt><dd${warn ? ' class="red"' : ""}>${esc(value)}</dd><p>${esc(sub)}</p></div>`;
  const ranFig = (key, label, late) => fig(label, last[key] ? ago(last[key], now) : "Never", last[key] ? when(last[key]) : "It hasn’t run yet", !last[key] || now - last[key] > late);
  const figs = [
    fig("Waiting for a decision", num(open), open ? `The oldest came ${ago(oldest, now).toLowerCase()}` : "Nothing"), fig("Waiting to be published", num((state.approved?.n || 0) + (state.publishing?.n || 0)), "GitHub fetches these every hour"),
    fig("Couldn’t be published", num(state.failed?.n), "Three tries, then a person looks", state.failed?.n > 0), fig("Reviews counted", num(reviews.n), `${num(reviews.recent)} in the last 7 days`),
    fig("Policies checked by a person", m ? num(m.filter((e) => ["gold", "silver"].includes(e.medal)).length) : "Unknown", m ? `of ${num(m.length)}; ${num(m.filter((e) => e.disputed).length)} disputed` : "The website didn’t answer"),
    fig("Entries that differ from the website", behind === null ? "Unknown" : num(behind), behind ? "Those can’t be changed until both are up to date" : behind === 0 ? "Both show the same versions" : "The website didn’t answer", behind !== 0),
    ranFig("ran_tick", "Ten-minute job", 60 * 60000), ranFig("ran_nightly", "Nightly check", 2 * DAY), ranFig("ran_publish", "GitHub asked for work", 6 * 60 * 60000), ranFig("ran_webhook", "GitHub sent a message", 90 * DAY),
    fig("Claude", ai.provider === "none" ? "Off" : `$${(spent.cost / 1e6).toFixed(2)}`, ai.provider === "none" ? "People do every job" : `of $${(ai.limit / 1e6).toFixed(2)} this month, ${num(spent.n)} questions`),
  ];
  return `<header class="top"><h1>Health</h1></header><dl class="figs">${figs.join("")}</dl>${user.role === "owner" ? await ownerOnly(env, ai, fig, now) : ""}`;
}

// With few homes these totals nearly describe single ones. Never shown to anyone but the owner, never published.
async function ownerOnly(env, ai, fig, now) {
  const [totals, answers, go] = await Promise.all([
    env.DB.prepare("SELECT week, field, value, n FROM share_totals WHERE field = 'homes' OR (field = 'reading' AND week = ?)").bind(weekOf(now - 7 * DAY)).all(),
    env.DB.prepare("SELECT COUNT(*) AS different, COALESCE(MAX(n), 0) AS most FROM (SELECT COUNT(*) AS n FROM share_answers WHERE day > ? GROUP BY hash)").bind(dayOf(now - 100 * DAY)).first(),
    setting(env, "trusted_go_ahead", "off"),
  ]);
  const homes = (back) => totals.results.find((t) => t.field === "homes" && t.week === weekOf(now - back * 7 * DAY))?.n || 0;
  const readings = totals.results.filter((t) => t.field === "reading");
  const sum = (l) => l.reduce((a, r) => a + r.n, 0);
  return `<section class="card private"><h2>Only you see this</h2><p class="muted">With few homes sharing, these nearly describe single homes. Don’t pass them on.</p><dl class="figs">${fig("Homes sharing, last full week", num(homes(1)), `${num(homes(2))} the week before; ${num(homes(0))} so far this week`)}
${fig("Homes whose DNS lookups worked", readings.length ? `${num(sum(readings.filter((r) => r.value.endsWith(": ok"))))} of ${num(sum(readings))}` : "None yet", "Last full week")}${fig("Shared address answers", num(answers.different), answers.different ? `The most common is from ${num(answers.most)} of the ${REVEAL_AT} homes needed` : `Each needs ${REVEAL_AT} homes to agree`)}</dl></section>
<section class="card"><h2>Settings</h2><form method="post" action="/settings" class="stack"><label>Claude prepares work<select name="ai_provider"><option value="none"${ai.provider === "none" ? " selected" : ""}>Off: people do every job</option><option value="claude"${ai.provider === "claude" ? " selected" : ""}>On</option></select></label>
${env.ANTHROPIC_API_KEY ? "" : '<p class="muted">There is no API key yet, so this stays off whatever you choose: see docs/MANAGE.md.</p>'}
<label>Model<select name="ai_model">${Object.entries(MODELS).map(([id, [i, o]]) => `<option value="${id}"${id === ai.model ? " selected" : ""}>${id} ($${i} in, $${o} out per million tokens)</option>`).join("")}</select></label>
<label>Most it can cost in a month, in US dollars<input name="ai_monthly_limit" type="number" min="0" max="1000" step="1" value="${esc(ai.limit / 1e6)}" required></label>
<label>Trusted reviewers’ files<select name="trusted_go_ahead"><option value="off"${go === "off" ? " selected" : ""}>A person looks first</option><option value="on"${go === "on" ? " selected" : ""}>Merge once every check has passed</option></select></label>${button("Save", { cls: "go" })}</form></section>`;
}

// ---------------------------------------------------------------- Team
const CAN = [
  ["See the queue, claim items, add notes and recommend", "Yes", "Yes", "Yes"], ["Settle disputes and changed answers", "No", "Yes", "Yes"], ["Approve first pull requests. Trust reviewers with a good record", "No", "Yes", "Yes"],
  ["Say that servers don’t fit a policy", "No", "With a second person", "With a second person"], ["Decide disputes about our own policy", "No", "Yes", "Only if there’s no editor"], ["Overrule the owner on our own policy", "No", "Yes", "No"],
  ["See how many homes share data", "No", "No", "Yes"], ["Manage the team and settings", "No", "No", "Yes"],
];
const roleSelect = (value) => `<label>Role<select name="role">${Object.entries(ROLE).map(([v, t]) => `<option value="${v}"${v === value ? " selected" : ""}>${t}</option>`).join("")}</select></label>`;
export async function team(env, user, now = Date.now()) {
  const data = await kbData(env);
  const owner = user.role === "owner";
  const [people, companies, log] = await Promise.all([
    env.DB.prepare(`SELECT p.*, (SELECT COUNT(DISTINCT item_id) FROM decisions d WHERE d.person_id = p.id AND d.at > ?1 AND d.kind NOT IN ('team', 'settings', 'accepted') AND d.action NOT IN ('claimed', 'passed_on', 'noted', 'recommended', 'policy_link')) AS decided,
      (SELECT COUNT(DISTINCT item_id) FROM decisions d WHERE d.person_id = p.id AND d.at > ?1 AND d.action = 'recommended') AS prepared, (SELECT MAX(expires_at) FROM invitations i WHERE i.person_id = p.id) AS invite,
      (SELECT COUNT(*) FROM passkeys k WHERE k.person_id = p.id) AS keys, (SELECT COUNT(*) FROM totp t WHERE t.person_id = p.id) AS app, (SELECT COUNT(*) FROM signins s WHERE s.person_id = p.id AND s.how = 'code_refused' AND s.at > ?1) AS refused
      FROM people p WHERE p.status <> 'removed' ORDER BY CASE p.role WHEN 'owner' THEN 0 WHEN 'editor' THEN 1 ELSE 2 END, p.created_at`).bind(now - 30 * DAY).all(),
    owner ? env.DB.prepare("SELECT * FROM person_conflicts ORDER BY company").all() : { results: [] },
    env.DB.prepare(`SELECT d.*, p.name, p.role FROM decisions d LEFT JOIN people p ON p.id = d.person_id ${owner ? "" : "WHERE d.kind <> 'settings' AND d.action NOT LIKE 'company_%'"} ORDER BY d.at DESC, d.id LIMIT 60`).all(),
  ]);
  const { results: names } = await env.DB.prepare("SELECT id, name FROM people").all();
  const works = (id) => companies.results.filter((c) => c.person_id === id);
  const manage = (p) => !user.change ? "" : `<details><summary>Change or remove</summary><div class="stack">
<form method="post" action="/team/${esc(p.id)}/role">${roleSelect(p.role)}${button("Change role")}</form>
<form method="post" action="/team/${esc(p.id)}/company">${box("company", "", "Works for (a company’s name)", 100)}${button("Add", { value: "add", name: "do" })}</form>
${works(p.id).map((c) => `<form method="post" action="/team/${esc(p.id)}/company">${hidden("company", c.company)}${button(`Take ${c.company} off the list`, { value: "remove", name: "do" })}</form>`).join("")}
<form method="post" action="/team/${esc(p.id)}/link">${box("email", "", "Lost their way in? Email address", 254)}${button("Send a new link")}</form>
<form method="post" action="/team/${esc(p.id)}/remove">${p.id === user.id ? "" : button(`Remove ${p.name} now`, { cls: "no" })}</form></div></details>`;
  return `<header class="top"><h1>Team</h1></header>${owner && !user.change ? '<p><a class="btn" href="/signin?again=/team">Invite, change or remove people</a></p>' : owner ? `<details class="card invite"><summary class="btn go">Invite someone</summary><form method="post" action="/team/invite" class="stack">${box("name", "", "Their name, as the team will see it", 60)}<label>Email address<input name="email" type="email" maxlength="254" required></label>${roleSelect("helper")}
<p class="muted">They get a link that works once, for three days. We keep the address encrypted, and only they can see it afterwards.</p>${button("Send the invitation", { cls: "go" })}</form></details>` : ""}
<div class="scroll"><table class="wide"><thead><tr><th scope="col">Person</th><th scope="col">Role</th><th scope="col">Last active</th>${owner ? '<th scope="col">Signs in with</th>' : ""}<th scope="col">Decisions, 30 days</th>${owner ? '<th scope="col">Works for</th><th scope="col">Access</th>' : ""}</tr></thead><tbody>
${people.results.map((p) => `<tr><th scope="row">${esc(p.name)}</th><td>${ROLE[p.role]}</td><td>${p.status === "invited" ? (p.invite > now ? "Invited, not signed in" : "Invitation expired") : p.id === user.id ? "Now" : esc(ago(p.last_at, now))}</td>${owner ? `<td>${[p.keys ? many(p.keys, "passkey", "passkeys") : "", p.app ? "app" : ""].filter(Boolean).join(", ") || "Nothing yet"}${p.refused ? `<br><strong class="red">${many(p.refused, "wrong code", "wrong codes")}, 30 days</strong>` : ""}</td>` : ""}<td>${p.role === "helper" ? `Prepared ${p.prepared}` : p.decided}</td>${owner ? `<td>${works(p.id).map((c) => esc(c.company)).join(", ") || '<span class="muted">None given</span>'}</td><td>${manage(p)}</td>` : ""}</tr>`).join("")}</tbody></table></div>
<section><h2>What each role can do</h2><div class="scroll"><table class="wide"><thead><tr><th scope="col">Task</th><th scope="col">Helper</th><th scope="col">Editor</th><th scope="col">Owner</th></tr></thead><tbody>${CAN.map(([t, ...c]) => `<tr><th scope="row">${esc(t)}</th>${c.map((x) => `<td${x === "No" ? ' class="muted"' : ""}>${esc(x)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
<p>Nobody decides on their own review, or on a company they work for.</p></section>
<section><h2>History</h2>${historyList(log.results, data, Object.fromEntries(names.map((n) => [n.id, n.name])), user)}</section>`;
}

const HOW = { passkey: "With a passkey", code: "With an emailed code and the app", code_refused: "Refused: a wrong code from the app" };
export async function account(env, user, codes = false, waiting = null) {
  const [keys, app, signins, others, ids, companies] = await Promise.all([
    env.DB.prepare("SELECT id, created_at, used_at FROM passkeys WHERE person_id = ? ORDER BY created_at").bind(user.id).all(),
    env.DB.prepare("SELECT created_at, used_at FROM totp WHERE person_id = ?").bind(user.id).first(),
    env.DB.prepare("SELECT at, how FROM signins WHERE person_id = ? ORDER BY at DESC LIMIT 10").bind(user.id).all(),
    env.DB.prepare("SELECT COUNT(*) AS n FROM sessions WHERE person_id = ? AND hash <> ? AND seen_at > ?").bind(user.id, user.session, Date.now() - 3600000).first(),
    env.DB.prepare("SELECT hash, kind, shown FROM person_identities WHERE person_id = ? ORDER BY kind, hash").bind(user.id).all(),
    env.DB.prepare("SELECT company FROM person_conflicts WHERE person_id = ? ORDER BY company").bind(user.id).all(),
  ]);
  const mine = (await Promise.all(ids.results.map(async (i) => ({ kind: i.kind, text: await readShown(env, user.id, i) })))).sort((a, b) => a.kind.localeCompare(b.kind) || (a.text || "~").localeCompare(b.text || "~"));
  const list = (kind, title, old) => `<h3>${title}</h3><ul class="ways">${mine.filter((i) => i.kind === kind).map((i) => `<li>${i.text ? esc(i.text) : `<span class="muted">${old}</span>`}</li>`).join("") || "<li>None yet.</li>"}</ul>`;
  const many2 = keys.results.length + (app ? 1 : 0) > 1;
  const again = (text) => `<a class="btn" href="/signin?again=/account">${text}</a>`;
  return `<header class="top"><h1>You</h1></header><section class="card"><h2>How you sign in</h2><p>You always need two things. Keep at least two ways in, so that losing one doesn’t lock you out.</p>
<h3>Passkeys</h3><ul class="ways">${keys.results.map((k) => `<li><span>Made ${esc(when(k.created_at))}${k.used_at ? `, last used ${esc(when(k.used_at))}` : ""}</span>${many2 ? `<form method="post" action="/account/passkey/remove">${hidden("key", k.id)}${button("Remove", { cls: "no" })}</form>` : ""}</li>`).join("") || "<li>None yet.</li>"}</ul>
${user.change ? '<button class="btn" data-passkey="register">Add a passkey</button>' : again("Add a passkey")}
${codes || app ? `<h3>Authenticator app</h3><ul class="ways"><li><span>${app ? `Set up ${esc(when(app.created_at))}${app.used_at ? `, last used ${esc(when(app.used_at))}` : ""}` : "None yet."}</span>${app && many2 ? `<form method="post" action="/account/app/remove">${button("Remove", { cls: "no" })}</form>` : ""}</li></ul>
${!codes ? "" : user.change ? `<form data-enrol-mail class="stack">${box("email", "", "The address your sign-in codes should go to", 254)}<button class="btn">${app ? "Replace my app" : "Add an authenticator app"}</button></form><p class="muted">We email it a code now, to check that it’s yours.</p>${appSetup(true)}` : again(app ? "Replace my app" : "Add an authenticator app")}` : ""}
${app && !keys.results.length ? "<p><strong>Add a passkey as well.</strong> Someone who reads your email could keep your codes from working. A passkey always does.</p>" : ""}
<p class="note bad" id="problem" role="alert" hidden></p></section>
<section class="card"><h2>Your last sign-ins</h2><ul class="ways">${signins.results.map((x) => `<li${x.how === "code_refused" ? ' class="red"' : ""}>${esc(when(x.at))}: ${HOW[x.how]}</li>`).join("") || "<li>None yet.</li>"}</ul>
<p class="muted">Something you don’t recognise? Remove that way in, and tell the owner.</p>${others.n ? `<form method="post" action="/account/signout-others">${button(`Sign out ${many(others.n, "other browser", "other browsers")}`)}</form>` : ""}</section>
<section class="card"><h2>Your own reviews</h2><p>You can’t decide on reviews you sent. Add every email address and GitHub account you review with. Only you can see this list.</p>
${list("email", "Email addresses", "One you added before we could show it. Add it again to see it here.")}${list("github", "GitHub accounts", "One you added before we could show it. Add it again to see it here.")}
${codes ? `<form data-code="address" class="stack"${waiting ? "" : " hidden"}>${waiting ? `<p role="status">We emailed a code to ${waiting.to ? `<strong>${esc(waiting.to)}</strong>` : "the address you gave"}. It works until ${esc(when(waiting.until))}.</p>` : ""}${eight}<button class="btn go">Add this address</button></form>
<form data-prove class="stack">${box("email", "", waiting ? "Another email address, or a new code" : "An email address you review with", 254)}<button class="btn">Email me a code</button></form>` : ""}
<form method="post" action="/account/identity" class="stack">${box("who", "", "Your GitHub user name", 40)}${button("Add")}</form></section>
<section class="card"><h2>Companies you work for</h2><p>${companies.results.map((c) => esc(c.company)).join(", ") || "None given."}</p><form method="post" action="/account/company" class="stack">${box("company", "", "A company’s name", 100)}${button("Add")}</form><p class="muted">You won’t be able to decide about it. Only the owner can take one off the list.</p></section>`;
}
