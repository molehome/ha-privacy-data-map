// Work Claude can do ahead of a person. One interface, three providers: "claude", "none" (the default) and "fake" for tests.
// To use another company's model, add a provider with the same ask(). Everything it returns is checked by check.js, the
// same rules as for a person's work, and a person decides. With "none", people do every job from the same pages.
import { readText } from "../../site/worker/index.js";
import { ANSWERS, answerKinds, checkAnalysis, compareDrafts, draftProblems, findQuote, FOUND, Invalid, partsOf, SURE, VIEWS } from "./check.js";
import { kindFor, loadItem, MAX_REASON, possible, whyBlocked } from "./decide.js";
import { checksOf, filesOf, inTheWay, proposalOf, reviewOf, SAY_CHECK } from "./github.js";
import { isNo, told } from "./publish.js";
import { aiFailed, leaseForAi, leaseForGuidance } from "./queue.js";
import { assetText, isHttps, kbData, line, logStatement, newId, parse, Refused, setting } from "./util.js";

// Millionths of a US dollar per token, in and out. A model that isn't here is refused, because its cost couldn't be limited.
// From platform.claude.com/docs/en/models/overview, 30 December 2026. Check them when choosing a model.
export const MODELS = { "claude-opus-5-6": [4, 20], "claude-sonnet-5-6": [2, 10] };
export const DEFAULT_MODEL = "claude-sonnet-5-6";
const MAX_OUT = 16000;
const MAX_PAGE = 2 * 1024 * 1024;
const MAX_TEXT = 200000; // characters of page text in one question
const JOBS = ["dispute", "comment", "changed_answer", "overruled", "new_entry"];

export class AiError extends Error {
  constructor(message, giveUp = false) {
    super(message);
    this.giveUp = giveUp;
  }
}

export async function aiSettings(env) {
  const provider = await setting(env, "ai_provider", "none");
  const model = await setting(env, "ai_model", DEFAULT_MODEL);
  return { provider, model, limit: Number(await setting(env, "ai_monthly_limit", "0")) * 1e6 };
}

// ---------------------------------------------------------------- providers
const providers = {
  // POST /v1/messages: platform.claude.com/docs/en/api/messages/create, with output_config from
  // .../build-with-claude/structured-outputs. Read on 30 December 2026, and never yet run against the real service.
  claude: {
    ready: (env) => Boolean(env.ANTHROPIC_API_KEY),
    async ask(env, { model, system, message, schema, out }) {
      const res = await fetch("https://api.anthropic.com/v1/messages", {
        method: "POST", signal: AbortSignal.timeout(5 * 60 * 1000),
        headers: { "content-type": "application/json", authorization: `Bearer ${env.ANTHROPIC_API_KEY}`, "anthropic-version": "2026-10-21" },
        body: JSON.stringify({ model, max_tokens: out, system, messages: [{ role: "user", content: message }], output_config: { format: { type: "json_schema", schema } } }),
      });
      if (!res.ok) {
        const err = new AiError(`Claude's service answered ${res.status}`, res.status === 400 || res.status === 401 || res.status === 403);
        err.free = res.status < 500; // refused before any work was done
        throw err;
      }
      const body = await res.json();
      const u = body.usage || {};
      const usage = { in: (u.input_tokens || 0) + (u.cache_creation_input_tokens || 0) + (u.cache_read_input_tokens || 0), out: u.output_tokens || 0 };
      // A refusal or a cut-off answer isn't an answer, whatever it looks like.
      if (body.stop_reason !== "end_turn") return { usage, text: null };
      return { usage, text: (body.content || []).filter((c) => c.type === "text").map((c) => c.text).join("") };
    },
  },
  fake: { ready: (env) => typeof env.FAKE_AI === "function", ask: (env, question) => env.FAKE_AI(question) },
};

// Why Claude can't be asked now, in words for the page, or "".
export async function whyOff(env) {
  const { provider, limit } = await aiSettings(env);
  if (provider !== "fake" && !providers.claude.ready(env)) return "Claude isn’t connected yet.";
  if (!Object.hasOwn(providers, provider) || !providers[provider].ready(env)) return "Claude is switched off. An owner can turn it on under Health.";
  return limit > 0 ? "" : "Claude’s monthly limit is $0. An owner can change it under Health.";
}

// Asks once. The most it can cost is set aside first, in one statement, so two at once can't go over the limit together.
export async function ask(env, { job, item, system, message, schema, out = MAX_OUT }, now = Date.now()) {
  const { provider, model, limit } = await aiSettings(env);
  const p = Object.hasOwn(providers, provider) ? providers[provider] : null;
  if (!p || !p.ready(env)) throw new AiError("Claude is off", true);
  if (!Object.hasOwn(MODELS, model)) throw new AiError("That model has no price here", true);
  const [priceIn, priceOut] = MODELS[model];
  // A token is rarely less than two bytes. The schema is sent too.
  const bytes = new TextEncoder().encode(system + message + JSON.stringify(schema)).length;
  const most = Math.ceil(bytes / 2 + 2000) * priceIn + out * priceOut;
  const id = newId();
  const month = new Date(now).toISOString().slice(0, 7);
  const kept = await env.DB.prepare(`INSERT INTO ai_usage (id, at, month, item_id, job, provider, model, cost)
    SELECT ?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8 WHERE (SELECT COALESCE(SUM(cost), 0) FROM ai_usage WHERE month = ?3) + ?8 <= ?9`)
    .bind(id, now, month, item, job, provider, model, most, limit).run();
  if (!kept.meta.changes) {
    const err = new AiError("This month's limit for Claude is used up");
    err.limit = true;
    throw err;
  }
  const save = (cost, usage, ok) => env.DB.prepare("UPDATE ai_usage SET cost = ?2, tokens_in = ?3, tokens_out = ?4, ok = ?5 WHERE id = ?1").bind(id, cost, usage?.in ?? null, usage?.out ?? null, ok).run();
  let answer;
  try {
    answer = await p.ask(env, { model, system, message, schema, out });
  } catch (err) {
    // If we can't know what it cost, count the most it could have.
    await save(err.free ? 0 : most, null, 0);
    throw err instanceof AiError ? err : new AiError("Claude's service didn't answer");
  }
  const { usage, text } = answer;
  await save(usage.in * priceIn + usage.out * priceOut, usage, text ? 1 : 0);
  const value = parse(text, null);
  if (!value || typeof value !== "object") throw new AiError("Claude's answer was cut off or couldn't be read");
  return value;
}

// ---------------------------------------------------------------- pages
const publicHost = (host) => /^[a-z0-9.-]+\.[a-z]{2,}$/i.test(host) && !/(^|\.)(localhost|local|internal|test|invalid|example)$/i.test(host);

// Goes through the page once, so a hostile one can't make it slow: patterns with "anything up to" start again at every "<".
const SKIP = new Set(["script", "style", "noscript", "svg", "template", "head"]);
const BREAK = /^(br|p|div|li|h[1-6]|tr|section|article|td|th)$/;
function withoutTags(html) {
  const out = [];
  const missing = new Set(); // an end that isn't there after one place isn't there after a later one
  let at = 0;
  for (;;) {
    const open = html.indexOf("<", at);
    if (open < 0) break;
    out.push(html.slice(at, open));
    if (html.startsWith("<!--", open) && !missing.has("--")) {
      const empty = /^<!---?>/.exec(html.slice(open, open + 6)); // browsers take these for a whole comment
      if (empty) { out.push(" "); at = open + empty[0].length; continue; }
      const end = html.indexOf("-->", open + 4);
      if (end >= 0) { out.push(" "); at = end + 3; continue; }
      missing.add("--");
    }
    const name = /^<([a-z][a-z0-9]*)(?=[\s/>])/i.exec(html.slice(open, open + 24))?.[1].toLowerCase();
    if (SKIP.has(name) && !missing.has(name)) {
      const close = new RegExp(`</${name}\\s{0,20}>`, "gi");
      close.lastIndex = open;
      if (close.exec(html)) { out.push(" "); at = close.lastIndex; continue; }
      missing.add(name);
    }
    const end = html.indexOf(">", open);
    if (end < 0) { at = open; break; } // no tag ends after this: the rest is text
    out.push(BREAK.test(name || "") ? "\n" : " ");
    at = end + 1;
  }
  out.push(html.slice(at));
  return out.join("");
}

export function pageText(html) {
  return withoutTags(html)
    .replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&(?:apos|rsquo|lsquo);/g, "'").replace(/&[lr]dquo;/g, '"')
    .replace(/&#(x[0-9a-f]+|\d+);/gi, (m, n) => { const c = n[0] === "x" || n[0] === "X" ? parseInt(n.slice(1), 16) : Number(n); return c > 0 && c < 0x110000 ? String.fromCodePoint(c) : " "; })
    .replace(/&amp;/g, "&").replace(/[ \t\r\f\v]+/g, " ").replace(/ *\n\s*/g, "\n").trim();
}

// Whether a site's robots.txt lets a program open this address: the longest rule that fits wins, and "allow" wins a tie.
const AGENT = "privacydatamap";
export function robotsAllow(text, url) {
  const groups = [];
  let open = false; // names that follow each other share their rules
  for (const raw of String(text).split(/\r?\n/)) {
    const [, key, value] = /^\s*([a-z-]+)\s*:\s*(.*?)\s*$/i.exec(raw.split("#")[0]) || [];
    if (!key) continue;
    if (/^user-agent$/i.test(key)) {
      if (!open) groups.push({ names: [], rules: [] });
      groups.at(-1).names.push(value.toLowerCase());
      open = true;
    } else {
      open = false;
      if (/^(dis)?allow$/i.test(key) && value && groups.length) groups.at(-1).rules.push({ allow: /^allow$/i.test(key), path: value });
    }
  }
  const named = groups.filter((g) => g.names.some((n) => n !== "*" && n.split("/")[0] === AGENT));
  const rules = (named.length ? named : groups.filter((g) => g.names.includes("*"))).flatMap((g) => g.rules);
  const { pathname, search } = new URL(url);
  const at = pathname + search;
  const fits = (rule) => {
    const end = rule.endsWith("$");
    const [first, ...rest] = (end ? rule.slice(0, -1) : rule).split("*");
    if (!at.startsWith(first)) return false;
    let from = first.length;
    for (const [i, piece] of rest.entries()) {
      const last = end && i === rest.length - 1;
      const found = last ? Math.max(from, at.length - piece.length) : at.indexOf(piece, from);
      if (found < 0 || (last && !at.startsWith(piece, found))) return false;
      from = found + piece.length;
    }
    return !end || from === at.length;
  };
  const best = rules.filter((r) => fits(r.path)).sort((a, b) => b.path.length - a.path.length || b.allow - a.allow)[0];
  return !best || best.allow;
}

// Asked at every address on the way, because a page can send its visitors through one that is closed.
async function mayOpen(url, get) {
  let at = new URL("/robots.txt", url).toString();
  for (let hop = 0; hop < 4; hop += 1) {
    if (!isHttps(at) || !publicHost(new URL(at).hostname) || new URL(at).port) break;
    const res = await get(at, { redirect: "manual", signal: AbortSignal.timeout(20000), headers: { "user-agent": `${AGENT} policy reader` } });
    if (res.status >= 300 && res.status < 400 && res.headers.get("location")) { at = new URL(res.headers.get("location"), at).toString(); continue; }
    if (res.status >= 400 && res.status < 500) return; // there are no rules
    if (!res.ok) break;
    const text = await readText(res, 512 * 1024);
    if (text === null) break;
    if (!robotsAllow(text, url)) throw new AiError(CLOSED, true);
    return;
  }
  throw new AiError("The site's rules for programs (robots.txt) couldn't be read");
}

// One public page, as text. Only https, only public names, three redirects at most, and nothing is run or signed in to.
export async function readPage(url, get = fetch) {
  let at = url;
  for (let hop = 0; hop < 4; hop += 1) {
    if (!isHttps(at) || !publicHost(new URL(at).hostname) || new URL(at).port) throw new AiError("The page's address can't be used", true);
    await mayOpen(at, get);
    const res = await get(at, { redirect: "manual", signal: AbortSignal.timeout(20000), headers: { accept: "text/html, text/plain", "user-agent": `${AGENT} policy reader` } });
    if (res.status >= 300 && res.status < 400 && res.headers.get("location")) {
      at = new URL(res.headers.get("location"), at).toString();
      continue;
    }
    if (!res.ok) throw new AiError(`The policy's page answered ${res.status}`);
    if (!/^text\/(html|plain)/i.test(res.headers.get("content-type") || "")) throw new AiError("The policy isn't a web page, so a person has to read it", true);
    const chunks = [];
    let size = 0;
    for await (const chunk of res.body) {
      size += chunk.byteLength;
      if (size > MAX_PAGE) throw new AiError("The policy's page is too long, so a person has to read it", true);
      chunks.push(chunk);
    }
    const text = pageText(await new Blob(chunks).text());
    if (text.length < 1000) throw new AiError("The policy's page has almost no text, so a person has to read it", true);
    if (text.length > MAX_TEXT) throw new AiError("The policy is too long to read in one go, so a person has to read it", true);
    return text;
  }
  throw new AiError("The policy's page keeps redirecting", true);
}

// Text we don't control, between markers it can't guess.
function untrusted(parts) {
  const mark = `=====${newId()}=====`;
  return parts.map(([title, text]) => `${title}\n${mark}\n${text}\n${mark}`).join("\n\n");
}

// ---------------------------------------------------------------- shapes
const str = { type: "string" };
const pick = (list) => ({ type: "string", enum: list });
const obj = (properties, optional = []) => ({ type: "object", properties, required: Object.keys(properties).filter((k) => !optional.includes(k)), additionalProperties: false });
const list = (items) => ({ type: "array", items });
const FIELDS = obj({ statement: str, name: str, country: str, role: str, data: str, period: str, answer: str }, ["statement", "name", "country", "role", "data", "period", "answer"]);
export const ANALYSIS_SCHEMA = obj({
  summary: str,
  statements: list(obj({ id: str, reviewer: str, quote_found: pick(FOUND), policy: str, policy_url: str, view: pick(VIEWS), sure: pick(SURE), reason: str, against: str, proposed: FIELDS })),
});
export function draftSchema(questions) {
  const answers = Object.fromEntries(Object.entries(answerKinds(questions)).map(([id, kind]) => [id, kind === "standard" ? obj({ answer: pick(ANSWERS), statement: str }) : obj({ statement: str })]));
  const said = obj({ statement: str });
  return obj({
    policy: obj({ title: str, version: str }), vendor: str, controllers: list(obj({ name: str, country: str, role: str })), stated_data: said, recipients: said, regions: said, transfers: said,
    retention: list(obj({ data: str, period: str })), answers: obj(answers), evidence: list(obj({ id: str, section: str, from: str, to: str })),
  });
}

// ---------------------------------------------------------------- jobs
const policyPages = ({ entry, answers }) => [...new Set([...entry.policies.map((p) => p.url), ...entry.statements.filter((s) => ["no", "missing"].includes(answers[s.id])).map((s) => s.source)])].slice(0, 4);
const whatWasSaid = ({ entry, review, answers, payload }) => (review
  ? { answers, comment: review.comment, pasted: parse(review.quotes), reviewed_version: review.entry_hash === entry?.hash ? "the current one" : "an older one" }
  : { statements_in_question: payload.statements || [], note: payload.note || "Someone asked for these to be looked at again." });
const ourEntry = (entry) => [`Our entry, ${entry.name} (${entry.region})`, JSON.stringify(entry.statements.map(({ id, label, source, current }) => ({ id, label, source, current })), null, 1)];

// kb/_pages.yaml marks the pages that only a person may open, and an entry can say it in its gaps. We never look for
// another way into a page that refuses (docs/COLLECTING-POLICIES.md).
const hostOf = (url) => (URL.canParse(url) ? new URL(url).hostname : "");
const family = (url) => hostOf(url).split(".").slice(-2).join(".");
const refuses = ({ entry, person }, url) => person.some((p) => hostOf(p) === hostOf(url))
  || Boolean(entry?.gaps.some((g) => /allow automated readers/i.test(g)) && entry.policies.some((p) => family(p.url) === family(url)));
const CLOSED = "This site doesn't allow automated readers, so a person has to read the policy";

const analyse = async (env, d, read, now) => {
  const { entry, item, review, answers } = d;
  if (!entry || !d.current) throw new AiError("The website shows another version of this entry than we have here");
  if (policyPages(d).some((url) => refuses(d, url))) throw new AiError(CLOSED, true);
  const pages = {};
  for (const url of policyPages(d)) pages[url] = await read(url);
  const quotes = parse(review?.quotes);
  const raw = await ask(env, {
    job: "analysis", item: item.id, schema: ANALYSIS_SCHEMA,
    system: `${await assetText(env, "/prompts/analysis.md")}\n\n${await assetText(env, "/prompts/reading-policies.md")}`,
    message: untrusted([
      ...Object.entries(pages).map(([url, text]) => [`The page ${url}`, text]),
      ["What the reviewer said", JSON.stringify(whatWasSaid(d), null, 1)],
      ourEntry(entry),
    ]),
  }, now);
  const byId = Object.fromEntries(entry.statements.map((s) => [s.id, s]));
  // What we know ourselves is filled in here, not taken from the answer.
  const statements = (Array.isArray(raw.statements) ? raw.statements : []).map((s) => {
    const mine = Object.hasOwn(byId, s.id) ? byId[s.id] : null;
    const quote = typeof quotes[s.id] === "string" ? quotes[s.id] : "";
    const parts = mine ? partsOf(mine) : Object.keys(s.proposed || {});
    return {
      ...s, label: mine?.label || (String(s.id).startsWith("retention") ? "How long it is kept" : "Your controls"), current: mine ? mine.current : null,
      quote_found: quote ? (Object.values(pages).some((p) => findQuote(p, quote)) ? "page" : "not_found") : "none",
      proposed: Object.fromEntries(parts.map((p) => [p, s.proposed?.[p]])),
    };
  });
  return checkAnalysis({ key: item.domain, entry_hash: entry.hash, review_hash: review?.entry_hash || entry.hash, answers, summary: raw.summary, statements }, { entry, answers, reviewHash: review?.entry_hash || entry.hash, pages });
};

const draft = async (env, d, read, now) => {
  // A link to a policy of an entry we have: a person looks at it, and nothing is spent on a new entry.
  if (d.entry) throw new AiError("There is an entry for this already", true);
  const { questions } = await kbData(env);
  const url = d.payload.url;
  if (refuses(d, url)) throw new AiError(CLOSED, true);
  const page = await read(url);
  const question = {
    job: "new_entry", item: d.item.id, schema: draftSchema(questions),
    system: `${await assetText(env, "/prompts/new-entry.md")}\n\n${await assetText(env, "/prompts/reading-policies.md")}\n\nThe questions:\n${questions.map((q) => `${q.n}. ${q.field}: ${q.question}`).join("\n")}`,
    message: untrusted([[`The page ${url}`, page]]),
  };
  // Two readings that know nothing of each other.
  const readings = [];
  for (let i = 0; i < 2; i += 1) {
    const raw = await ask(env, question, now);
    readings.push({ ...raw, policy: { ...raw.policy, url }, evidence: Object.fromEntries((raw.evidence || []).map(({ id, section, from, to }) => [id, { section, from, to }])) });
  }
  const problems = draftProblems(readings[0], questions, page);
  if (problems.length > 8) throw new Invalid(problems.slice(0, 3).join("; "));
  return { draft: readings[0], second: readings[1], agreement: compareDrafts(readings[0], readings[1], questions), problems };
};

// ---------------------------------------------------------------- guidance, and a reason or a note
const MAX_ADVICE_OUT = 4000;
const MAX_NOTE = 2000; // as in decide.js, recommend()
const OPEN = ["new", "preparing", "needs_decision", "failed"];
const SENT_BECAUSE = {
  network: "another review of this version already counts from the same network", burst: "several reviews came from one connection close together", quick: "it was sent less than a minute after the form was opened",
  no_sources: "it was sent without opening any source link", disputes: "this reviewer or network already has five disputes counted in a day", servers: "the reviewer says the servers don't fit the policy",
};
// Guidance is about one version of an entry.
export const guidanceOf = (d) => (d.result.guidance && d.result.guidance.entry_hash === (d.entry?.hash || null) ? d.result.guidance : null);

// Everything there is to know about one item, as text for a question. `missing`: what couldn't be had, in words.
async function material(env, d, read) {
  const { item, entry, review, work, result, payload } = d;
  const { entries, names } = await kbData(env);
  const [parts, missing] = [[], []];
  if (work) parts.push(["An earlier analysis of this", JSON.stringify(work, null, 1)]);
  else if (result.draft) parts.push(["A draft of the entry, and where a second reading differs", JSON.stringify({ draft: result.draft, second: result.second, agreement: result.agreement, problems: result.problems }, null, 1)]);
  else if (payload.proposal) {
    const said = await proposalOf(payload);
    if (!said) throw new AiError("GitHub didn't give us the proposal");
    parts.push(["The proposal, as it is on GitHub: its title, its description and the lines it changes", said.text]);
    if (said.cut) missing.push("It is long, so only the first part was read.");
  } else if (item.kind === "first_pr") {
    const [files, checks] = await Promise.all([payload.files ? filesOf(payload) : [], checksOf(payload)]);
    const blocking = inTheWay(payload, checks);
    parts.push(["The state of the pull request right now, from GitHub", JSON.stringify({ files_it_changes: payload.files?.length ?? null, only_the_senders_own_review_files: payload.files ? payload.files.every((f) => reviewOf(f, payload.login)) : null,
      checks: checks?.map((c) => `${c.name} ${SAY_CHECK[c.state]}`) ?? "GitHub didn’t say", ready_to_approve: !blocking.length, in_the_way: blocking }, null, 1)]);
    for (const f of files) f.text === null ? missing.push(`GitHub didn’t give us ${f.path}.`) : parts.push([`The file ${f.path}`, f.text]);
    if (!payload.files) missing.push("GitHub didn’t say which files it changes.");
    else if (payload.files.length > files.length) missing.push(`${payload.files.length - files.length} of its files weren’t read.`);
    missing.push("The policy itself wasn’t opened. An answer that differs from our entry becomes a dispute of its own once this is merged.");
    for (const key of (payload.domains || []).slice(0, 3)) if (Object.hasOwn(entries, key)) parts.push(ourEntry(entries[key]));
  } else {
    // An analysis or a draft is based on the pages already, so they are read, and paid for, only without one.
    for (const url of item.kind === "new_entry" ? [payload.url].filter(Boolean) : entry ? policyPages(d) : []) {
      if (refuses(d, url)) { missing.push("This company’s site doesn’t allow automated readers, so the policy wasn’t opened. Read it yourself."); continue; }
      try { parts.push([`The page ${url}`, await read(url)]); } catch (err) { missing.push(`The policy couldn’t be opened (${err instanceof AiError ? err.message : "it didn't answer"}): ${url}`); }
    }
    if (item.kind === "new_entry" && !payload.url) missing.push("Nobody has sent a link to its privacy policy yet.");
  }
  if (item.kind === "new_entry" && !entry) {
    const asked = item.source === "request" ? await env.DB.prepare("SELECT count FROM requests WHERE domain = ?").bind(item.ref).first() : null;
    parts.push(["The integration", JSON.stringify({ domain: item.domain, name: Object.hasOwn(names, item.domain) ? names[item.domain][0] : null, homes_counted: Object.hasOwn(names, item.domain) ? names[item.domain][1] : null, asked_for: asked?.count || 1, title: payload.title })]);
  }
  if (!["new_entry", "first_pr"].includes(item.kind)) {
    parts.push(["What the reviewer said", JSON.stringify({ ...whatWasSaid(d), ...(review?.servers ? { servers: parse(review.servers) } : {}), ...(review?.held_reason ? { held_back_because: SENT_BECAUSE[review.held_reason] || review.held_reason } : {}) }, null, 1)]);
    if (item.kind === "servers" && entry) parts.push(["The servers in the integration's code. An address shows where a connection goes, not where data is kept", JSON.stringify(entry.servers || [])]);
  }
  if (entry && item.kind !== "first_pr") parts.push(ourEntry(entry));
  return { parts, missing };
}

const WORK = {
  dispute: "A review disagrees with our entry. accept: our wording is corrected, and the review counts. release: a review that was held back counts, and the entry shows Disputed. reject: the review is deleted for good.",
  comment: "A review agrees with the entry but left a comment. accept: our wording changes. dismiss: nothing changes, and the review stays.",
  held: "A review was held back by an automatic check. accept: it counts. reject: it is deleted for good. Nothing about the answers themselves is in question.",
  servers: "A reviewer says that the servers in the code don't fit the policy. fits, doesnt_fit or cant_tell. The review counts whatever is decided. doesnt_fit needs a second person.",
  first_pr: "Someone sent a review as a file on GitHub. approve: it is merged and counts, if it changes only their own review files and every check passed. reject: it is closed. An answer that differs from our entry is not a reason to reject it.",
  changed_answer: "The policy may say something else than our entry now. accept: our wording changes. reject: it stays.",
  overruled: "An editor wants a dispute about our own policy looked at again. accept: the wording changes. reject: it stays.",
  new_entry: "An integration without an entry. accept: a new entry is published, which a person checks first. reject: no entry.",
  entry_link: "Someone sent a link to a policy for an entry that we have. accept: single statements of our entry are changed. reject: nothing changes. Say first whether it is the right policy: the same company, service and region. Then which statements should change, and to what.",
};
const PROPOSAL = "Someone proposes a change to the project on GitHub. It isn't decided in this queue: the owner answers there.";
const workText = (d, choices) => `The kind of work: ${WORK[kindFor(d)] || PROPOSAL}${d.item.domain === "privacy_data_map" ? " It is about our own policy." : ""}\nThe possible decisions: ${choices.join(", ")}.`;

// Guidance for one item that has none, if Claude is on. A page that can't be opened is no reason to say nothing: then it says so.
export async function guideOne(env, read = readPage, now = Date.now()) {
  if (await whyOff(env)) return "off";
  const { entries } = await kbData(env);
  const item = await leaseForGuidance(env, JOBS, Object.keys(entries), now);
  if (!item) return "nothing";
  const until = parse(item.result).guiding;
  const mine = "id = ?1 AND json_extract(result, '$.guiding') = ?2 AND state IN ('new', 'preparing', 'needs_decision', 'failed')";
  try {
    const d = await loadItem(env, item.id);
    const choices = possible(d, { id: null });
    const { parts, missing } = await material(env, d, read);
    const proposal = d.payload.proposal;
    const raw = await ask(env, proposal ? {
      job: "guidance", item: item.id, out: MAX_ADVICE_OUT, schema: obj({ about: str, case_for: str, case_against: str, reply: str, unchecked: list(str) }),
      system: await assetText(env, "/prompts/proposal.md"), message: `${PROPOSAL}\n${missing.length ? `Not available to you: ${missing.join(" ")}\n` : ""}\n${untrusted(parts)}`,
    } : {
      job: "guidance", item: item.id, out: MAX_ADVICE_OUT,
      schema: obj({ about: str, decision: pick([...choices, "unsure"]), sure: pick(SURE), case_for: str, case_against: str, unchecked: list(str) }),
      system: `${await assetText(env, "/prompts/guidance.md")}\n\n${await assetText(env, "/prompts/reading-policies.md")}`,
      message: `${workText(d, choices)}\n${missing.length ? `Not available to you: ${missing.join(" ")}\n` : ""}\n${untrusted(parts)}`,
    }, now);
    if (proposal) Object.assign(raw, { decision: "unsure", sure: "low" }); // never a verdict
    const reply = proposal ? String(raw.reply ?? "").trim().slice(0, MAX_NOTE) : null;
    if (reply === "") throw new AiError("Claude's answer couldn't be used");
    const said = Object.fromEntries(["about", "case_for", "case_against"].map((k) => [k, typeof raw[k] === "string" ? line(raw[k], 1200) : ""]));
    if (Object.values(said).includes("") || ![...choices, "unsure"].includes(raw.decision) || !SURE.includes(raw.sure) || !Array.isArray(raw.unchecked)) throw new AiError("Claude's answer couldn't be used");
    // What we know we didn't give it comes from here, not from the answer.
    const guidance = { ...said, ...(reply ? { reply } : {}), decision: raw.decision, sure: raw.sure, unchecked: [...missing, ...raw.unchecked.filter((u) => typeof u === "string" && u.trim()).slice(0, 5).map((u) => line(u, 300))], entry_hash: d.entry?.hash || null, at: now };
    await env.DB.prepare(`UPDATE work_items SET result = json_remove(json_set(result, '$.guidance', json(?3)), '$.guiding', '$.guide_tries') WHERE ${mine}`).bind(item.id, until, JSON.stringify(guidance)).run();
    return "done";
  } catch (err) {
    // No money left isn't this item's fault.
    await env.DB.prepare(`UPDATE work_items SET result = json_set(json_remove(result, '$.guiding'), '$.guide_tries', json_extract(result, '$.guide_tries') - ?3) WHERE ${mine}`).bind(item.id, until, err.limit ? 1 : 0).run();
    if (err.limit) return "limit";
    console.error("guidance failed", item.kind, err && err.message);
    return "failed";
  }
}

// Why there can't be a text for this item, in words for the page, or "".
export function whyNoText(d) {
  if (d.work || d.result.draft || guidanceOf(d) || d.item.kind === "first_pr") return ""; // there is something to write from
  if (d.item.kind === "new_entry" ? !d.payload.url : !d.entry) return "There is no policy to read yet.";
  const pages = d.item.kind === "new_entry" ? [d.payload.url] : policyPages(d);
  return pages.some((url) => refuses(d, url)) ? "This company’s site doesn’t allow automated readers, so a person has to read the policy." : "";
}

// A reason or a note, when someone asks for one. It only fills a box on the page: the person edits it and presses the
// button, as with their own words.
// "reply" explains a no to the sender. `reason`: what the person has typed as their own reason, which that should build on.
export async function suggest(env, user, id, what, { reason = "", read = readPage, now = Date.now() } = {}) {
  if (!["reason", "note", "reply", "thanks"].includes(what)) throw new Refused("That can’t be written here.");
  const off = await whyOff(env);
  if (off) throw new Refused(off, 409);
  const d = await loadItem(env, id);
  if (!d || !OPEN.includes(d.item.state)) throw new Refused("That isn’t in the queue any more.", 404);
  const no = await whyBlocked(env, user, d);
  if (no) throw new Refused(no, 403);
  const not = whyNoText(d);
  if (not) throw new Refused(not, 409);
  const { item } = d;
  const choices = possible(d, user);
  const guidance = guidanceOf(d);
  const no_ = what === "reply" && choices.find((a) => isNo(told(d, a)));
  const yes = what === "thanks" && choices.find((a) => told(d, a) && !isNo(told(d, a)));
  if ((what === "reply" && !no_) || (what === "thanks" && !yes)) throw new Refused("There is nobody to write to.", 409);
  const own = what === "reply" ? line(reason, MAX_REASON) : "";
  try {
    const { parts, missing } = await material(env, d, read);
    // Without guidance that says what couldn't be read, a text about a policy nobody opened would only mislead.
    if (!guidance && !d.work && !d.result.draft && item.kind !== "first_pr" && !parts.some(([title]) => title.startsWith("The page "))) throw new AiError("The policy's page didn't open");
    if (guidance) parts.push(["The guidance that the person has read already", JSON.stringify(guidance, null, 1)]);
    if (own) parts.push(["Why the person on the team decides this, in their words, for the team only", own]);
    const raw = await ask(env, {
      job: what, item: item.id, out: MAX_ADVICE_OUT, schema: obj({ text: str, for: pick(what === "reason" ? choices : [""]) }),
      system: `${await assetText(env, "/prompts/suggest.md")}\n\n${await assetText(env, "/prompts/reading-policies.md")}`,
      message: `Write a ${what}.${no_ || yes ? ` The decision is ${no_ || yes}.` : ""}\n${workText(d, choices)}\n${missing.length ? `Not available to you: ${missing.join(" ")}\n` : ""}\n${untrusted(parts)}`,
    }, now);
    const text = what !== "note" ? line(raw.text, MAX_REASON) : String(raw.text ?? "").trim().slice(0, MAX_NOTE);
    if (typeof raw.text !== "string" || !text || (what === "reason" && !choices.includes(raw.for))) throw new AiError("Claude's answer couldn't be used");
    await logStatement(env, { person: user.id, item: item.id, kind: item.kind, domain: item.domain, action: `asked_${what}`, at: now }).run();
    return { text, action: what === "reason" ? raw.for : null, kind: kindFor(d) };
  } catch (err) {
    if (err instanceof AiError) throw new Refused(`${err.message}.`, 502);
    throw err;
  }
}

// One piece of work, if there is any and Claude is on. Called every ten minutes.
export async function runOne(env, read = readPage, now = Date.now()) {
  if (await whyOff(env)) return "off";
  const item = await leaseForAi(env, JOBS, Object.keys((await kbData(env)).entries), now);
  if (!item) return "nothing";
  const { DB } = env;
  const mine = "EXISTS (SELECT 1 FROM work_items WHERE id = ?1 AND lease = ?2 AND state = 'preparing')";
  try {
    const d = await loadItem(env, item.id);
    const ready = (result) => DB.prepare("UPDATE work_items SET state = 'needs_decision', result = COALESCE(?3, json_remove(result, '$.guidance', '$.guide_tries')), lease = NULL, lease_until = NULL, attempts = 0, problem = NULL, updated_at = ?4 WHERE id = ?1 AND lease = ?2 AND state = 'preparing'")
      .bind(item.id, item.lease, result && JSON.stringify(result), now);
    const log = logStatement(env, { item: item.id, kind: item.kind, domain: item.domain, action: "prepared", at: now });
    if (item.kind === "new_entry") await DB.batch([ready(await draft(env, d, read, now)), log]);
    else if (d.work) await ready(null).run(); // written already, for example by the scheduled task this replaces
    else {
      const analysis = await analyse(env, d, read, now);
      if (item.source !== "review") await DB.batch([ready({ analysis }), log]);
      else {
        await DB.batch([
          // Never over wording that was accepted meanwhile.
          DB.prepare(`INSERT INTO dispute_analysis (review_id, review_at, entry_hash, analysis, written_at) SELECT ?3, ?4, ?5, ?6, ?7 WHERE ${mine}
            ON CONFLICT(review_id) DO UPDATE SET review_at = excluded.review_at, entry_hash = excluded.entry_hash, analysis = excluded.analysis, written_at = excluded.written_at, problem = NULL, settled_at = NULL
            WHERE dispute_analysis.accepted_at IS NULL`).bind(item.id, item.lease, item.ref, item.version, analysis.entry_hash, JSON.stringify(analysis), now),
          ready(null), log,
        ]);
      }
    }
    return "done";
  } catch (err) {
    if (err.limit) {
      // Not this item's fault: put it back untouched. People can still settle it.
      await DB.prepare("UPDATE work_items SET state = 'new', attempts = attempts - 1, lease = NULL, lease_until = NULL WHERE id = ? AND lease = ? AND state = 'preparing'").bind(item.id, item.lease).run();
      return "limit";
    }
    const known = err instanceof AiError || err instanceof Invalid;
    if (!known) console.error("ai job failed", item.kind, err && err.message);
    const why = err instanceof AiError ? `${err.message}.` : err instanceof Invalid ? "Claude's work didn't pass the checks." : "Something went wrong while Claude worked on this.";
    await aiFailed(env, item, why, err.giveUp === true, now);
    return "failed";
  }
}
