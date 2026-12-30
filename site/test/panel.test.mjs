// The end-of-learning card in Home Assistant's Privacy panel, drawn without a browser. node --test site/test
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

let Panel;
globalThis.HTMLElement = class {};
globalThis.customElements = { define: (_name, cls) => (Panel = cls) };
const source = readFileSync(new URL("../../custom_components/privacy_data_map/www/privacy-data-map-panel.js", import.meta.url), "utf8");
await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

const learning = { done_on: "2026-06-15", days: 0, days_needed: 14 };
const row = (domain, confidence, owners, more = {}) => ({
  key: domain, domain, confidence, owners, says_local: false, choice: null, first: "2026-06-02", last: "2026-06-14", ...more,
});
const draw = (rows, open = []) => {
  const html = Panel.prototype._renderDnsSummary.call({ _open: new Set(open) }, learning, rows);
  return html.replace(/<[^>]+>/g, "").replace(/\s+/g, " ");
};

test("every finding is named, once, under one heading", () => {
  const rows = [
    row("cam.example", "matched", ["Camera"], { says_local: true }),
    row("mystery.example", "not_identified", []),
    row("old-tv.example", "not_set_up", ["TV One"], { removed_on: "2026-06-14", quiet: true }),
    row("never.example", "not_set_up", ["TV Two"], { removed_on: null, quiet: false }),
    row("likely.example", "likely", ["Weather"]),
    row("maybe.example", "possibly", ["Solar"]),
    row("a.example", "matched", ["Heating"]),
    row("b.example", "matched", ["Heating"]),
  ];
  const text = draw(rows, ["dns-learned-known"]);
  for (const r of rows) assert.equal(text.split(r.domain).length, 2, r.domain);
  assert.match(text, /looked up 8 domains/);
  assert.match(text, /looked up the internet \(1\).*cam\.example: Camera/);
  assert.match(text, /no longer have installed \(1\).*TV One: old-tv\.example\. You removed it on .*stopped the same day/);
  assert.match(text, /that isn't installed \(1\).*TV Two: never\.example\. Last looked up/);
  assert.match(text, /best guess \(2\).*maybe\.example: possibly Solar.*likely\.example: Weather/);
  assert.match(text, /Heating: a\.example, b\.example/);
  assert.doesNotMatch(text, /None was left unexplained/);
});

test("empty headings are left out, and later lookups aren't called learned", () => {
  const text = draw([row("a.example", "matched", ["Heating"]), row("later.example", "not_identified", [], { first: "2026-06-16" })]);
  assert.match(text, /looked up 1 domain\. /);
  assert.match(text, /None was left unexplained/);
  assert.doesNotMatch(text, /later\.example|Nothing explains these|best guess|no longer have installed|isn't installed/);
  assert.match(text, /Matched \(1\).*Show/);
});

test("names are escaped", () => {
  const html = Panel.prototype._renderDnsSummary.call({ _open: new Set() }, learning, [row("<b>.example", "likely", ["<i>"])]);
  assert.doesNotMatch(html, /<b>|<i>/);
});

// kbCell isn't exported, so load the file again with it exported.
const { kbCell, kbAnswers, QUESTIONS } = await import(`data:text/javascript;base64,${Buffer.from(`${source}\nexport { kbCell, kbAnswers, QUESTIONS };`).toString("base64")}`);
const kb = { vendor: "Acme", last_checked: "2026-06-01", policy: { url: "https://acme.example/privacy" }, review_url: "https://privacydatamap.org/review/acme/" };

test("every entry has a visible link to its review form, beside its policy", () => {
  for (const medal of ["none", "bronze", "disputed"])
    assert.match(kbCell({ ...kb, medal }), /href="https:\/\/acme\.example\/privacy"[^>]*>Policy<\/a> · <a href="https:\/\/privacydatamap\.org\/review\/acme\/"[^>]*>Review this<\/a>/);
  assert.doesNotMatch(kbCell({ ...kb, review_url: null }), /Review this/);
});

test("a medal from AI never says that people checked it", () => {
  assert.match(kbCell({ ...kb, medal: "bronze" }), /Read twice by AI.*No person has checked it yet\. Not a guarantee\./);
  assert.doesNotMatch(kbCell({ ...kb, medal: "bronze" }), /Checked by people/);
  assert.match(kbCell({ ...kb, medal: "silver" }), /Checked by people against the sources\. Not a guarantee\./);
  assert.match(kbCell({ ...kb, medal: "none" }), /No medal yet/);
});

test("only our own entry says it is ours", () => {
  assert.match(kbCell({ ...kb, own: true }), /This is us:/);
  assert.doesNotMatch(kbCell(kb), /This is us/);
});

const plain = (html) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("the panel asks in the words of the fixed questions", () => {
  const list = readFileSync(new URL("../../kb/_questions.yaml", import.meta.url), "utf8");
  for (const [, questions] of QUESTIONS)
    for (const [id, question] of questions) assert.match(list, new RegExp(`field: answers\\.${id},.*question: "${question.replace("?", "\\?")}"`), id);
});

test("answers are shown plainly, escaped, and never as none when not asked", () => {
  const answers = {
    sold: { answer: "no", statement: "It says it doesn't <b>sell</b>.", source: "https://acme.example/privacy" },
    deletion: { answer: "not_stated", statement: "Not stated in the policy.", source: null },
  };
  const html = kbAnswers({ ...kb, answers });
  assert.doesNotMatch(html, /<b>/);
  const text = plain(html);
  assert.match(text, /Is your data sold\? No\. It says/);
  assert.match(text, /Can you delete it\? Not stated in the policy\./);
  assert.match(text, /AI Not yet asked Your rights/, "a whole group");
  assert.match(text, /Not yet asked Can you see or get a copy/);
  assert.equal(plain(kbAnswers(kb)).split("Not yet asked").length, 4, "an entry without answers");
  assert.match(plain(kbAnswers({ ...kb, answers: { ai_training: { answer: null, statement: "Not used." } } })), /train AI models\? Not used\./);
});

test("the review card names integrations, links to their forms and can be closed", () => {
  const rows = Array.from({ length: 8 }, (_, i) => ({ domain: `d${i}`, name: `Thing ${i}<i>`, url: `https://privacydatamap.org/review/d${i}/` }));
  const card = (list, open = []) => Panel.prototype._renderNeedsReview.call({ _open: new Set(open) }, list);
  assert.equal(card([]), "");
  assert.match(plain(card(rows)), /8 integrations you use haven't been checked by a person .*Show all 8/);
  assert.equal(card(rows).split("<li>").length, 7);
  assert.equal(card(rows, ["needs-review"]).split("<li>").length, 9);
  assert.match(plain(card(rows.slice(0, 1))), /1 integration you use hasn't been checked by a person/);
  assert.match(card(rows), /href="https:\/\/privacydatamap\.org\/review\/d0\/".*data-action|close-needs-review/s);
  assert.doesNotMatch(card(rows), /<i>/);
});
