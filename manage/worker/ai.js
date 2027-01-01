// Work Claude can do ahead of a person. One interface, three providers: "claude", "none" (the default) and "fake" for tests.
// To use another company's model, add a provider with the same ask(). Everything it returns is checked by check.js, the
// same rules as for a person's work, and a person decides. With "none", people do every job from the same pages.
import { ANSWERS, answerKinds, checkAnalysis, compareDrafts, draftProblems, findQuote, FOUND, Invalid, partsOf, SURE, VIEWS } from "./check.js";
import { loadItem, MAX_REASON, possible, whyBlocked } from "./decide.js";
import { aiFailed, leaseForAi } from "./queue.js";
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

// One public page, as text. Only https, only public names, three redirects at most, and nothing is run or signed in to.
export async function readPage(url, get = fetch) {
  let at = url;
  for (let hop = 0; hop < 4; hop += 1) {
    if (!isHttps(at) || !publicHost(new URL(at).hostname) || new URL(at).port) throw new AiError("The page's address can't be used", true);
    const res = await get(at, { redirect: "manual", signal: AbortSignal.timeout(20000), headers: { accept: "text/html, text/plain", "user-agent": "privacydatamap.org policy reader" } });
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

const analyse = async (env, d, read, now) => {
  const { entry, item, review, answers } = d;
  if (!entry || !d.current) throw new AiError("The website shows another version of this entry than we have here");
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

// ---------------------------------------------------------------- a reason or a note, when someone asks for one
// It only fills a box on the page. The person edits it and presses the button, as with their own words.
const MAX_SUGGEST_OUT = 4000;
const MAX_NOTE = 2000; // as in decide.js, recommend()
const OPEN = ["new", "preparing", "needs_decision", "failed"];

// Why there can't be one for this item, in words for the page, or "".
export function whyNoText(d) {
  if (d.item.kind === "first_pr") return "Claude can’t read pull requests here.";
  if (d.work || d.result.draft) return ""; // read already
  if (d.item.kind === "new_entry" ? !d.payload.url : !d.entry) return "There is no policy to read yet.";
  // Written down by whoever tried last. We never look for another way into a page that refuses (AI-REVIEW.md).
  return d.entry?.gaps.some((g) => /allow automated readers/i.test(g)) ? "This company’s site doesn’t allow automated readers, so a person has to read the policy." : "";
}

export async function suggest(env, user, id, what, read = readPage, now = Date.now()) {
  if (!["reason", "note"].includes(what)) throw new Refused("That can’t be written here.");
  const off = await whyOff(env);
  if (off) throw new Refused(off, 409);
  const d = await loadItem(env, id);
  if (!d || !OPEN.includes(d.item.state)) throw new Refused("That isn’t in the queue any more.", 404);
  const no = await whyBlocked(env, user, d);
  if (no) throw new Refused(no, 403);
  const not = whyNoText(d);
  if (not) throw new Refused(not, 409);
  const { item, entry, review, work, result, payload } = d;
  const choices = possible(d, user);
  const open = (url) => read(url).catch((err) => { throw err instanceof AiError ? err : new AiError("The policy's page didn't open"); });
  try {
    const parts = [];
    // An analysis or a draft is based on the pages already, so they aren't read and paid for again.
    if (work) parts.push(["An earlier analysis of this", JSON.stringify(work, null, 1)]);
    else if (result.draft) parts.push(["A draft of the entry, and where a second reading differs", JSON.stringify({ draft: result.draft, second: result.second, agreement: result.agreement, problems: result.problems }, null, 1)]);
    else for (const url of item.kind === "new_entry" ? [payload.url] : policyPages(d)) parts.push([`The page ${url}`, await open(url)]);
    if (item.kind !== "new_entry") parts.push(["What the reviewer said", JSON.stringify({ ...whatWasSaid(d), ...(review?.servers ? { servers: parse(review.servers) } : {}), ...(review?.held_reason ? { held_because: review.held_reason } : {}) }, null, 1)]);
    if (entry) parts.push(ourEntry(entry));
    const raw = await ask(env, {
      job: what, item: item.id, out: MAX_SUGGEST_OUT, schema: obj({ text: str, for: pick(what === "reason" ? choices : [""]) }),
      system: `${await assetText(env, "/prompts/suggest.md")}\n\n${await assetText(env, "/prompts/reading-policies.md")}`,
      message: `Write a ${what}.\nThe kind of work: ${item.kind}.${item.kind === "new_entry" && entry ? " Someone sent a link to a policy for an entry we have already. Nothing new can be published from here: compare the policy with our entry, and say what should change, if anything." : ""}\nThe possible decisions: ${choices.join(", ")}.\n\n${untrusted(parts)}`,
    }, now);
    const text = what === "reason" ? line(raw.text, MAX_REASON) : String(raw.text ?? "").trim().slice(0, MAX_NOTE);
    if (typeof raw.text !== "string" || !text || (what === "reason" && !choices.includes(raw.for))) throw new AiError("Claude's answer couldn't be used");
    await logStatement(env, { person: user.id, item: item.id, kind: item.kind, domain: item.domain, action: `asked_${what}`, at: now }).run();
    return { text, action: what === "reason" ? raw.for : null, kind: item.kind };
  } catch (err) {
    if (err instanceof AiError) throw new Refused(`${err.message}.`, 502);
    throw err;
  }
}

// One piece of work, if there is any and Claude is on. Called every ten minutes.
export async function runOne(env, read = readPage, now = Date.now()) {
  if (await whyOff(env)) return "off";
  const item = await leaseForAi(env, JOBS, now);
  if (!item) return "nothing";
  const { DB } = env;
  const mine = "EXISTS (SELECT 1 FROM work_items WHERE id = ?1 AND lease = ?2 AND state = 'preparing')";
  try {
    const d = await loadItem(env, item.id);
    const ready = (result) => DB.prepare("UPDATE work_items SET state = 'needs_decision', result = COALESCE(?3, result), lease = NULL, lease_until = NULL, attempts = 0, problem = NULL, updated_at = ?4 WHERE id = ?1 AND lease = ?2 AND state = 'preparing'")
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
