// The rules an analysis or a new entry has to meet, whoever wrote it. The same as scripts/disputes.py check(), which
// runs again before anything is published, with scripts/build_kb.py.
import { isHttps, own, same } from "./util.js";

export const NOT_STATED = "Not stated in the policy.";
export const VIEWS = ["reviewer_right", "partly", "entry_right", "cant_tell"];
export const SURE = ["high", "medium", "low"];
export const FOUND = ["page", "elsewhere", "not_found", "none"];
export const ANSWERS = ["yes", "no", "some", "not_stated", "not_checked", "not_applicable"];
const NO_PASSAGE = ["not_stated", "not_checked", "not_applicable"];
const MAX_STATEMENT = 400;

export class Invalid extends Error {}
const stop = (message) => { throw new Invalid(message); };
const text = (v) => typeof v === "string" && v.trim() !== "";

export const partsOf = (statement) => Object.keys(statement.current || { statement: "" });

// As in scripts/disputes.py: text without the differences that copying and pasting makes.
export const squash = (t) => String(t).normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
export function findQuote(page, quote) {
  const whole = squash(page);
  const pieces = String(quote).split(/\.{3,}|…|\[[^\]]*\]/).map(squash).filter(Boolean);
  return pieces.length > 0 && pieces.every((p) => whole.includes(p));
}

// One statement's new wording: the right parts, none empty, none too long.
export function checkFields(id, fields, parts) {
  if (!fields || typeof fields !== "object" || !same(Object.keys(fields).sort(), [...parts].sort())) stop(`${id}: needs ${parts.join(", ")}`);
  for (const p of parts) {
    if (!text(fields[p])) stop(`${id}: ${p} is empty`);
    if (fields[p].length > MAX_STATEMENT) stop(`${id}: ${p} is longer than ${MAX_STATEMENT} characters`);
  }
  if (parts.includes("answer")) {
    if (!ANSWERS.includes(fields.answer) || (fields.answer === "not_applicable" && id !== "answers.ai_opt_out")) stop(`${id}: not one of the answers`);
    if ((fields.answer === "not_stated") !== (fields.statement.trim() === NOT_STATED)) stop(`${id}: "not_stated" and "${NOT_STATED}" go together`);
  }
}

const NEW_ID = /^(controllers|retention|user_controls)\.new\d*$/;
const NEW_PARTS = { controllers: ["name", "country", "role"], retention: ["data", "period"], user_controls: ["statement"] };

// `analysis` is as in docs/DISPUTES.md. `entry` is from data.json. `pages` maps each source we opened to its text.
export function checkAnalysis(analysis, { entry, answers, reviewHash, pages }) {
  if (!analysis || !text(analysis.summary) || !Array.isArray(analysis.statements)) stop("no summary or statements");
  if (analysis.entry_hash !== entry.hash) stop("the entry has changed");
  const byId = Object.fromEntries(entry.statements.map((s) => [s.id, s]));
  const seen = new Set();
  const corrected = reviewHash !== entry.hash;
  for (const s of analysis.statements) {
    if (seen.has(s.id)) stop(`${s.id}: appears twice`);
    seen.add(s.id);
    const now = own(byId, s.id);
    const parts = now ? partsOf(now) : NEW_ID.test(s.id) ? NEW_PARTS[s.id.split(".")[0]] : stop(`${s.id}: not a statement`);
    if (!VIEWS.includes(s.view) || !SURE.includes(s.sure) || !FOUND.includes(s.quote_found)) stop(`${s.id}: unknown view, certainty or quote_found`);
    for (const need of ["label", "reviewer", "reason", "against"]) if (!text(s[need])) stop(`${s.id}: ${need} is missing`);
    if (s.view !== "cant_tell") {
      if (!text(s.policy)) stop(`${s.id}: a view needs the policy's own words`);
      if (!isHttps(s.policy_url) || !own(pages, s.policy_url)) stop(`${s.id}: the policy link isn't a page we opened`);
      if (!findQuote(pages[s.policy_url], s.policy)) stop(`${s.id}: those words aren't on the page`);
    } else if (s.policy_url && !own(pages, s.policy_url)) stop(`${s.id}: the policy link isn't a page we opened`);
    if (!same(s.current, now ? now.current : null)) stop(`${s.id}: current isn't what the entry says`);
    checkFields(s.id, s.proposed, parts);
    const right = s.view === "reviewer_right" || s.view === "partly";
    if (right && same(s.proposed, s.current) && !corrected) stop(`${s.id}: the reviewer has a point, so new wording is needed`);
    if (!right && s.current && !same(s.proposed, s.current)) stop(`${s.id}: proposes a change without saying the entry is wrong`);
  }
  const wanted = Object.keys(answers).filter((id) => (answers[id] === "no" || answers[id] === "missing") && own(byId, id));
  for (const id of wanted) if (!seen.has(id)) stop(`no view on ${id}`);
  if (Object.values(answers).some((a) => a === "no" || a === "missing") && !analysis.statements.length) stop("nothing was analysed");
  return analysis;
}

// ---------------------------------------------------------------- a new entry
const FACTS = ["stated_data", "recipients", "regions", "transfers"];
const PASSAGE_WORDS = 8;

// Which fields a draft has, from kb/_questions.yaml: {id: "facts" | "standard"} for those in "answers".
export const answerKinds = (questions) => Object.fromEntries(questions.filter((q) => q.field.startsWith("answers.")).map((q) => [q.field.slice(8), q.kind]));

// A draft: {policy, controllers, stated_data..., retention, answers, evidence}. Returns every problem, so a person can fix them all.
export function draftProblems(draft, questions, pages = null) {
  const out = [];
  const say = (field, message) => out.push(`${field}: ${message}`);
  if (!draft || typeof draft !== "object") return ["empty"];
  if (!isHttps(draft.policy?.url)) say("policy", "needs an https link");
  for (const k of ["title", "version"]) if (!text(draft.policy?.[k])) say("policy", `${k} is missing`);
  const statement = (field, item) => {
    if (!text(item?.statement)) say(field, "is missing");
    else if (item.statement.length > MAX_STATEMENT) say(field, `is longer than ${MAX_STATEMENT} characters`);
  };
  const need = [];
  if (!Array.isArray(draft.controllers) || !draft.controllers.length) say("controllers", "is missing");
  else draft.controllers.forEach((c, i) => { if (![c.name, c.country, c.role].every(text)) say(`controllers.${i}`, "needs a name, country and role"); need.push(`controllers.${i}`); });
  for (const f of FACTS) { statement(f, draft[f]); if (draft[f]?.statement !== NOT_STATED) need.push(f); }
  if (!Array.isArray(draft.retention) || !draft.retention.length) say("retention", "is missing");
  else draft.retention.forEach((r, i) => { if (![r.data, r.period].every(text)) say(`retention.${i}`, "needs data and period"); if (r.period !== NOT_STATED) need.push(`retention.${i}`); });
  const answers = draft.answers || {};
  for (const [id, kind] of Object.entries(answerKinds(questions))) {
    const a = own(answers, id);
    statement(`answers.${id}`, a);
    if (!a) continue;
    if (kind === "standard") {
      if (!ANSWERS.includes(a.answer) || (a.answer === "not_applicable" && id !== "ai_opt_out")) say(`answers.${id}`, "choose an answer");
      else if ((a.answer === "not_stated") !== (a.statement === NOT_STATED)) say(`answers.${id}`, `"not stated" and "${NOT_STATED}" go together`);
    }
    if (!NO_PASSAGE.includes(a.answer) && a.statement !== NOT_STATED) need.push(`answers.${id}`);
  }
  if (own(answers, "ai_opt_out")?.answer === "not_applicable" && ["ai_training", "ai_processing", "ai_companies"].some((k) => own(answers, k)?.answer !== "no"))
    say("answers.ai_opt_out", "applies unless the policy rules out all AI use");
  for (const id of need) {
    const e = own(draft.evidence, id);
    if (!text(e?.from)) { say(id, "say where the policy says it: the first few words of the passage"); continue; }
    for (const end of ["from", "to"]) if (String(e[end] || "").trim().split(/\s+/).length > PASSAGE_WORDS) say(id, `at most ${PASSAGE_WORDS} words at each end`);
    if (pages && !(findQuote(pages, e.from) && (!text(e.to) || findQuote(pages, e.to)))) say(id, "that passage isn't on the page");
  }
  return out;
}

// Where two separate readings of a policy differ. Fixed answers have to match; for the rest, that both found something or
// neither did, and that they name the same companies. The words are for a person to compare.
export function compareDrafts(a, b, questions) {
  const kinds = answerKinds(questions);
  const out = {};
  const silent = (s) => !s || s === NOT_STATED;
  const names = (d) => [...new Set((d.controllers || []).map((c) => squash(c.name)))].sort();
  out.controllers = same(names(a), names(b));
  for (const f of FACTS) out[f] = silent(a[f]?.statement) === silent(b[f]?.statement);
  out.retention = silent(a.retention?.[0]?.period) === silent(b.retention?.[0]?.period);
  for (const [id, kind] of Object.entries(kinds)) {
    const [x, y] = [own(a.answers, id), own(b.answers, id)];
    out[`answers.${id}`] = kind === "standard" ? x?.answer === y?.answer : silent(x?.statement) === silent(y?.statement);
  }
  const fields = Object.keys(out);
  return { agree: fields.filter((f) => out[f]).length, of: fields.length, differ: fields.filter((f) => !out[f]) };
}
