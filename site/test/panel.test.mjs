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
const { kbCell } = await import(`data:text/javascript;base64,${Buffer.from(`${source}\nexport { kbCell };`).toString("base64")}`);
const kb = { vendor: "Acme", last_checked: "2026-06-01", policy: { url: "https://acme.example/privacy" }, review_url: "https://privacydatamap.org/review/acme/" };

test("every entry has a visible link to its review form, beside its policy", () => {
  for (const medal of ["none", "bronze", "disputed"])
    assert.match(kbCell({ ...kb, medal }), /href="https:\/\/acme\.example\/privacy"[^>]*>Policy<\/a> · <a href="https:\/\/privacydatamap\.org\/review\/acme\/"[^>]*>Review this<\/a>/);
  assert.doesNotMatch(kbCell({ ...kb, review_url: null }), /Review this/);
});

test("only our own entry says it is ours", () => {
  assert.match(kbCell({ ...kb, own: true }), /This is us:/);
  assert.doesNotMatch(kbCell(kb), /This is us/);
});
