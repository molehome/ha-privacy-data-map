// The dashboard on this computer, with made-up reviews, people and requests. Nothing leaves it, and nothing is kept.
//
//   python3 manage/build_data.py && node manage/dev.mjs      then open http://localhost:8788/dev
//
// Guidance is there for everything that doesn't wait for an analysis, with AI=1.
//
// The entries are the real ones, because they are public. /dev signs in as anyone: it exists only in this file.
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import worker, { nightly } from "./worker/index.js";
import { guideOne } from "./worker/ai.js";
import { addPerson, addReview, DAY, finger, insert, makeEnv, uuid } from "./test/fakes.mjs";

const PORT = Number(process.env.PORT || 8788);
const env = makeEnv({ ORIGIN: `http://localhost:${PORT}`, realFiles: true, BOOTSTRAP_TOKEN: "only-for-this-computer-and-not-a-secret" });
env.data = JSON.parse(readFileSync(new URL("./dist/data.json", import.meta.url)));
env.EMAIL.send = async (m) => console.log(`\nEmail to ${m.to}\n${m.text}`);
// AI=1: as if Claude were on, with an invented answer. Work without an analysis then opens the real policy's page.
if (process.env.AI) {
  for (const [key, value] of [["ai_provider", "fake"], ["ai_monthly_limit", "50"]]) insert(env, "settings", { key, value });
  env.FAKE_AI = async ({ schema }) => ({ usage: { in: 1000, out: 100 }, text: JSON.stringify(schema.properties.about ? {
    about: "Invented guidance. The page names a company that measures adverts. Our entry doesn’t list it.", decision: schema.properties.decision.enum[0], sure: "medium", case_for: "An omission counts, even when everything on our list is true.",
    case_against: "The page may mean the company’s own website, not the service that Home Assistant uses.", unchecked: ["Whether this is the policy for the right country."],
  } : { text: "Invented: the policy names a company that measures adverts, and our entry leaves it out.", for: schema.properties.for?.enum[0] }) });
}
const { entries } = env.data;
const now = Date.now();
const entry = (key) => entries[key];
const answers = (key, off = {}) => JSON.stringify({ ...Object.fromEntries(entry(key).statements.map((s) => [s.id, "yes"])), ...off });
const review = (key, more) => addReview(env, { domain: key, entry_hash: entry(key).hash, answers: answers(key), ...more });

const people = {
  owner: await addPerson(env, "owner", "Olive Owner"), editor: await addPerson(env, "editor", "Eddie Editor"), helper: await addPerson(env, "helper", "Hetty Helper"),
};
insert(env, "people", { id: uuid(), name: "Ned Newcomer", role: "helper", status: "invited", created_at: now });
insert(env, "invitations", { token_hash: "x", person_id: env.DB.raw.prepare("SELECT id FROM people WHERE status = 'invited'").get().id, replaces: 0, login_hash: "x", created_at: now, expires_at: now + 2 * DAY });
insert(env, "person_conflicts", { person_id: people.editor.id, company: "Example Lighting Ltd", added_at: now });

const keys = Object.keys(entries).filter((k) => entry(k).statements.some((s) => s.id === "recipients") && k !== "privacy_data_map");
const [a, b, c, d] = ["discord", "ring", "spotify", "smartthings"].map((k, i) => (keys.includes(k) ? k : keys[i]));
const statement = (key, id) => entry(key).statements.find((s) => s.id === id);

// A dispute with an analysis, one without, a held one, a comment, servers, and one about our own policy.
const disputed = review(a, { answers: answers(a, { recipients: "no" }), comment: "Invented for this demo: the page also names a company that measures adverts.\n\nIt is near the end.", quotes: JSON.stringify({ recipients: "Invented quote: we also share usage data with our measurement partner." }), confirmed_at: now - 3 * DAY });
const s = statement(a, "recipients");
insert(env, "dispute_analysis", { review_id: disputed, review_at: now - 3 * DAY, entry_hash: entry(a).hash, written_at: now - DAY, analysis: JSON.stringify({
  summary: "Invented analysis. The reviewer has found a recipient that our entry leaves out. It matters, because readers would want to know who measures adverts.",
  statements: [{ id: "recipients", label: s.label, reviewer: "Our list leaves out a company that measures adverts.", quote_found: "page", policy: "Invented: we also share usage data with our measurement partner", policy_url: s.source, view: "reviewer_right", sure: "medium",
    reason: "The page says so under “Partners”. An omission counts, even when everything on our list is true.", against: "The page may mean its own website only, not the service that Home Assistant uses.", current: s.current, proposed: { statement: "Service providers and, for usage data, a company that measures adverts. (Invented.)" } }] }) });
review(b, { answers: answers(b, { recipients: "missing" }), status: "held", held_reason: "quick", confirmed_at: now - 2 * DAY, source: "github", ref: "github:#101", comment: "Invented: I looked and can’t find this." });
review(c, { comment: "Invented: all correct, but the policy has a new address since last week.", confirmed_at: now - DAY });
review(d, { status: "held", held_reason: "servers", source: "github", ref: `github:reviews/${d}/main/rita-reviewer.yaml`, reviewer_hash: finger("github:4242"), confirmed_at: now - DAY / 2, servers: JSON.stringify({ verdict: "doesnt_fit", version: "0".repeat(16), note: "Invented: one server’s name suggests another region." }) });
review("privacy_data_map", { answers: answers("privacy_data_map", { [entry("privacy_data_map").statements[0].id]: "no" }), comment: "Invented: this could be clearer.", confirmed_at: now - DAY / 3 });
for (let i = 0; i < 4; i += 1) review(keys[i + 10], { source: "github", ref: `github:reviews/${keys[i + 10]}/main/rita-reviewer.yaml`, reviewer_hash: finger("github:4242"), confirmed_at: now - (i + 5) * DAY });
for (let i = 0; i < 6; i += 1) review(keys[i + 20], { confirmed_at: now - (i + 2) * DAY });

const names = Object.entries(env.data.names).filter(([k]) => !entries[k]);
for (const [i, [domain]] of names.slice(40, 46).entries()) insert(env, "requests", { domain, count: 7 - i, first_at: now - 9 * DAY, last_at: now - i * DAY });
insert(env, "policy_submissions", { domain: "radio_browser", url: "https://example.com/an-invented-privacy-policy", created_at: now - 2 * DAY });
insert(env, "policy_submissions", { domain: "ariston", url: "https://example.com/another-invented-policy", created_at: now - DAY });
await nightly(env, now);
insert(env, "work_items", { id: uuid(), kind: "first_pr", source: "pull", ref: "102", version: 1, domain: b, state: "new", created_at: now - DAY / 4, updated_at: now, subject_hash: finger("github:4343"),
  payload: JSON.stringify({ pr: 102, title: `Review of ${entry(b).name}`, login: "new-reviewer", head: "c".repeat(40), files: [`reviews/${b}/main/new-reviewer.yaml`] }) });

insert(env, "work_items", { id: uuid(), kind: "first_pr", source: "pull", ref: "103", version: 1, domain: "", state: "new", created_at: now - DAY / 5, updated_at: now, claimed_by: people.owner.id, lease_until: now + 9999 * DAY, subject_hash: finger("github:4343"),
  payload: JSON.stringify({ pr: 103, title: "Invented: ask reviewers one more question", login: "new-reviewer", head: "d".repeat(40), files: ["docs/DECISIONS.md", "reviews/PROMPT.md"], proposal: true }),
  result: JSON.stringify({ guidance: { about: "Invented: it adds a step to the instructions for reviewers.", case_for: "Reviews would say more about what the code sends.", case_against: "A review would take longer, and some people would stop half-way.", reply: "Thank you for the worked example. I like that it shows the line that sends the data.\n\nHow long did the extra step take you?\n\n[your decision]", unchecked: ["Whether the new step fits with the limit on notes"], decision: "unsure", sure: "low", entry_hash: null, at: now } }) });

// A draft that two readings didn't quite agree on.
const silent = "Not stated in the policy.";
const reading = (sold) => ({ policy: { url: "https://example.com/an-invented-privacy-policy", title: "Privacy policy", version: "Last updated 1 December 2026" }, vendor: "Example Lighting Ltd", controllers: [{ name: "Example Lighting Ltd", country: "GB", role: "Controller" }],
  stated_data: { statement: "Email address, name of each light and when it is used." }, recipients: { statement: "Its hosting company." }, regions: { statement: silent }, transfers: { statement: silent }, retention: [{ data: "Account", period: "Until it is deleted" }],
  answers: Object.fromEntries(env.data.questions.filter((q) => q.field.startsWith("answers.")).map((q) => [q.field.slice(8), q.field === "answers.sold" ? sold : q.kind === "facts" ? { statement: "By email." } : { answer: "not_stated", statement: silent }])),
  evidence: { "controllers.0": { section: "Who we are", from: "Example Lighting Ltd is the" }, recipients: { section: "Sharing", from: "We use a hosting", to: "to run it" } } });
const wanted = env.DB.raw.prepare("SELECT id FROM work_items WHERE source = 'request' ORDER BY created_at LIMIT 1").get();
env.DB.raw.prepare("UPDATE work_items SET state = 'needs_decision', payload = ?, result = ? WHERE id = ?").run(JSON.stringify({ url: "https://example.com/an-invented-privacy-policy" }),
  JSON.stringify({ draft: reading({ answer: "no", statement: "It says it doesn’t sell data." }), second: reading({ answer: "some", statement: "Not for money, but shared for adverts." }), agreement: { agree: 20, of: 21, differ: ["answers.sold"] }, problems: [] }), wanted.id);
const item = env.DB.raw.prepare("SELECT id FROM work_items WHERE ref = ?").get(disputed).id;
insert(env, "recommendations", { id: uuid(), item_id: item, version: now - 3 * DAY, person_id: people.helper.id, action: "accept", text: "I read the section on partners. The reviewer is right.", wording: null, at: now - DAY / 2 });
for (const [who, action, reason, back, domain] of [["helper", "recommended", "", 0.5, a], ["editor", "accept", "The policy names it in section 4", 1.2, c], ["owner", "claimed", "", 0.1, b]])
  insert(env, "decisions", { id: uuid(), at: now - back * DAY, person_id: people[who].id, item_id: item, kind: "dispute", domain, action, reason });
insert(env, "decisions", { id: uuid(), at: now - 2 * DAY, person_id: people.owner.id, kind: "team", action: "invited", detail: JSON.stringify({ who: people.helper.id, role: "helper" }) });
for (const [i, ref] of ["github:#19", `github:reviews/${b}/main/rita-reviewer.yaml`].entries()) addReview(env, { domain: names[30 + i][0], source: "github", ref, answers: JSON.stringify({ recipients: "yes" }), confirmed_at: now - (i + 1) * DAY });
insert(env, "trusted_reviewers", { hash: finger("github:4242"), login: "rita-reviewer", trusted_by: people.editor.id, at: now - DAY });
env.medals = Object.fromEntries(Object.keys(entries).map((k, i) => [k, { medal: k === a ? "disputed" : i % 9 === 4 ? "bronze" : i % 31 === 7 ? "silver" : "none", disputed: k === a }]));
const monday = new Date(now - 7 * DAY - ((new Date(now).getUTCDay() + 6) % 7) * DAY).toISOString().slice(0, 10);
insert(env, "share_totals", { week: monday, field: "homes", value: "", n: 3 });

if (process.env.AI) while ((await guideOne(env, async () => "Invented page. ".repeat(100))) === "done");

createServer(async (req, res) => {
  const url = new URL(req.url, env.ORIGIN);
  const as = /^\/dev\/(owner|editor|helper)$/.exec(url.pathname)?.[1];
  if (as) return res.writeHead(303, { location: "/", "set-cookie": people[as].cookie.split("; ").map((c) => `${c}; Path=/; HttpOnly; Secure; SameSite=Strict`) }).end();
  if (url.pathname === "/dev") return res.writeHead(200, { "content-type": "text/html" }).end(["owner", "editor", "helper"].map((r) => `<p><a href="/dev/${r}">Sign in as the ${r}</a></p>`).join(""));
  const chunks = [];
  for await (const x of req) chunks.push(x);
  const out = await worker.fetch(new Request(url, { method: req.method, headers: req.headers, ...(req.method === "POST" ? { body: Buffer.concat(chunks) } : {}) }), env, { waitUntil: () => {} });
  res.writeHead(out.status, [...out.headers].filter(([k]) => k !== "set-cookie").concat(out.headers.getSetCookie().map((v) => ["set-cookie", v])).flat());
  res.end(Buffer.from(await out.arrayBuffer()));
}).listen(PORT, "127.0.0.1", () => console.log(`http://localhost:${PORT}/dev`));
