// node --test site/test
import { test } from "node:test";
import assert from "node:assert/strict";
import { verifyGithubToken, normaliseEmail, medalFor, networkPrefix, HELD_TOKEN, requestDomain, signedMedals, policyUrl, POLICY_TOKEN } from "../worker/index.js";

const enc = new TextEncoder();
const b64url = (buf) => Buffer.from(buf).toString("base64url");

async function keypair(kid) {
  const { publicKey, privateKey } = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
  const jwk = await crypto.subtle.exportKey("jwk", publicKey);
  return { privateKey, jwk: { ...jwk, kid } };
}

async function sign(privateKey, kid, claims) {
  const head = b64url(enc.encode(JSON.stringify({ alg: "RS256", typ: "JWT", kid })));
  const body = b64url(enc.encode(JSON.stringify(claims)));
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", privateKey, enc.encode(`${head}.${body}`));
  return `${head}.${body}.${b64url(sig)}`;
}

const AUD = "https://privacydatamap.org";
const now = Math.floor(Date.now() / 1000);
const good = {
  iss: "https://token.actions.githubusercontent.com", aud: AUD, exp: now + 300, nbf: now - 5,
  repository: "molehome/ha-privacy-data-map", ref: "refs/heads/main", event_name: "issues",
  job_workflow_ref: "molehome/ha-privacy-data-map/.github/workflows/kb-review.yml@refs/heads/main",
};

const real = await keypair("k1");
const forger = await keypair("k1"); // same kid, different key
globalThis.fetch = async () => new Response(JSON.stringify({ keys: [real.jwk] }));

test("accepts a token from the review workflow", async () => {
  const claims = await verifyGithubToken(await sign(real.privateKey, "k1", good), AUD);
  assert.equal(claims.repository, "molehome/ha-privacy-data-map");
});

for (const [name, change] of [
  ["another repository", { repository: "someone/fork" }],
  ["another branch", { ref: "refs/heads/feature" }],
  ["another workflow", { job_workflow_ref: "molehome/ha-privacy-data-map/.github/workflows/evil.yml@refs/heads/main" }],
  ["another event", { event_name: "workflow_dispatch" }],
  ["another audience", { aud: "https://example.com" }],
  ["an expired token", { exp: now - 1 }],
  ["another issuer", { iss: "https://evil.example" }],
]) {
  test(`rejects ${name}`, async () => {
    await assert.rejects(verifyGithubToken(await sign(real.privateKey, "k1", { ...good, ...change }), AUD));
  });
}

test("rejects a token signed with another key", async () => {
  await assert.rejects(verifyGithubToken(await sign(forger.privateKey, "k1", good), AUD), /bad signature/);
});

test("rejects garbage", async () => {
  await assert.rejects(verifyGithubToken("not.a.token", AUD));
  await assert.rejects(verifyGithubToken("", AUD));
});

test("normalises email addresses for duplicate checks", () => {
  assert.equal(normaliseEmail("Alice.Smith+x@GoogleMail.com").normalised, "alicesmith@gmail.com");
  assert.equal(normaliseEmail("bob+tag@outlook.com").normalised, "bob@outlook.com");
  assert.equal(normaliseEmail("Bob@Outlook.com").address, "Bob@outlook.com");
  assert.equal(normaliseEmail("not an email"), null);
});

test("medal thresholds", () => {
  assert.deepEqual([0, 1, 2, 4, 5, 9].map((p) => medalFor(p, false)), ["none", "silver", "silver", "silver", "gold", "gold"]);
  assert.deepEqual([0, 1, 5].map((p) => medalFor(p, false, true, true)), ["bronze", "silver", "gold"]);
  assert.equal(medalFor(5, false, false, true), "silver");
  assert.equal(medalFor(0, true, true, true), "disputed");
  assert.equal(medalFor(7, true), "disputed");
});

const held = { ...good, event_name: "schedule", job_workflow_ref: HELD_TOKEN.workflow };

test("held-reviews endpoint accepts only the held-reviews workflow", async () => {
  await verifyGithubToken(await sign(real.privateKey, "k1", held), AUD, Date.now(), HELD_TOKEN);
  await assert.rejects(verifyGithubToken(await sign(real.privateKey, "k1", good), AUD, Date.now(), HELD_TOKEN));
  await assert.rejects(verifyGithubToken(await sign(real.privateKey, "k1", held), AUD));
});

test("Gold needs breadth: three networks or a GitHub review", () => {
  assert.equal(medalFor(5, false, false), "silver");
  assert.equal(medalFor(5, false, true), "gold");
});

test("network prefixes keep only the block, never the address", () => {
  assert.equal(networkPrefix("203.0.113.77"), "203.0.113.0/24");
  assert.equal(networkPrefix("2001:db8:abcd:12::1"), "2001:db8:abcd::/48");
  assert.equal(networkPrefix("2001:db8::1"), "2001:db8:0::/48");
  assert.equal(networkPrefix("::1"), "0:0:0::/48");
  assert.equal(networkPrefix(""), null);
  assert.equal(networkPrefix("not.an.ip.x"), null);
});

test("requests accept only plain integration domains", () => {
  assert.equal(requestDomain(" LG_ThinQ "), "lg_thinq");
  assert.equal(requestDomain("tibber"), "tibber");
  for (const bad of ["", "a b", "<script>", "x".repeat(65), "ring.com", "../etc", null, 42]) {
    assert.equal(requestDomain(bad), bad === 42 ? "42" : null, String(bad));
  }
});

test("live medals are signed, stable and carry medal levels only", async () => {
  const { privateKey, publicKey } = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
  const levels = { hive: "gold", ring: "none", nest: "disputed", tado: "bronze" };
  const a = await signedMedals(levels, privateKey, new Date("2026-12-21T03:00:00Z"));
  const b = await signedMedals(levels, privateKey, new Date("2026-12-22T03:00:00Z"));
  assert.equal(a.etag, b.etag, "ETag depends on medals, not the time");
  const env = JSON.parse(a.body);
  assert.deepEqual(Object.keys(env).sort(), ["payload", "sig", "v"]);
  const payload = Buffer.from(env.payload, "base64");
  assert.ok(await crypto.subtle.verify("Ed25519", publicKey, Buffer.from(env.sig, "base64"), payload));
  const data = JSON.parse(payload.toString());
  assert.deepEqual(data.entries, { hive: { medal: "gold" }, nest: { medal: "disputed" } });
  assert.equal(data.as_of, "2026-12-21T03:00:00.000Z");
  const tampered = Buffer.from(JSON.stringify({ ...data, entries: { hive: { medal: "bronze" } } }));
  assert.equal(await crypto.subtle.verify("Ed25519", publicKey, Buffer.from(env.sig, "base64"), tampered), false);
  const c = await signedMedals({ ...levels, ring: "silver" }, privateKey);
  assert.notEqual(a.etag, c.etag);
});

test("policy links must be plain public https URLs", () => {
  assert.equal(policyUrl(" https://example.com/privacy#top "), "https://example.com/privacy");
  for (const bad of ["http://example.com/privacy", "javascript:alert(1)", "https://user:pw@example.com/", "https://localhost/x",
    "https://192.168.1.1/", "ftp://example.com", "not a url", "https://" + "a".repeat(300) + ".com"]) {
    assert.equal(policyUrl(bad), null, bad);
  }
});

test("policy list endpoint accepts only its own workflow", async () => {
  const pol = { ...good, event_name: "schedule", job_workflow_ref: POLICY_TOKEN.workflow };
  await verifyGithubToken(await sign(real.privateKey, "k1", pol), AUD, Date.now(), POLICY_TOKEN);
  await assert.rejects(verifyGithubToken(await sign(real.privateKey, "k1", held), AUD, Date.now(), POLICY_TOKEN));
});
