// The site's side of the management dashboard: off by default, and never in a reviewer's way.
import { test } from "node:test";
import assert from "node:assert/strict";
import { makeFingerprint, withManage } from "../worker/manage-hook.js";

const setup = (vars, { fail = false } = {}) => {
  const [told, waiting] = [[], []];
  const env = { ...vars, PEPPER: "p", DB: { prepare: () => ({ bind: () => ({ all: async () => { if (fail) throw new Error("down"); return { results: [{ id: "r1" }] }; } }) }) } };
  if (vars.bound) env.MANAGE = { fetch: async (_, { body }) => { told.push(JSON.parse(body)); return new Response(); } };
  return { env, told, ctx: { waitUntil: (p) => waiting.push(p) }, done: () => Promise.all(waiting) };
};
const answer = async () => new Response("reviewer's answer");

test("off unless both the binding and the variable are there", async () => {
  for (const vars of [{}, { bound: 1 }, { MANAGE_HOOK: "on" }, { bound: 1, MANAGE_HOOK: "off" }]) {
    const s = setup(vars);
    assert.equal(await (await withManage(null, s.env, s.ctx, answer)).text(), "reviewer's answer");
    await s.done();
    assert.deepEqual(s.told, []);
  }
});

test("on: says which review, and nothing about it", async () => {
  const s = setup({ bound: 1, MANAGE_HOOK: "on" });
  await withManage(null, s.env, s.ctx, answer);
  await s.done();
  assert.deepEqual(s.told, [{ review: "r1" }]);
});

test("a failure there never reaches the reviewer", async () => {
  console.warn = () => {};
  const s = setup({ bound: 1, MANAGE_HOOK: "on" }, { fail: true });
  assert.equal((await withManage(null, s.env, s.ctx, answer)).status, 200);
  await s.done();
});

test("fingerprints: only when on, and only of an address or an account", async () => {
  const f = makeFingerprint(async (secret, text) => `${secret}:${text}`);
  const ask = async (body, env = { PEPPER: "p", MANAGE_HOOK: "on" }) => f.fetch(new Request("https://site.internal/", { method: "POST", body }), env);
  assert.equal(await (await ask("email:a@example.com")).text(), "p:email:a@example.com");
  assert.equal((await ask("github:12")).status, 200);
  assert.equal((await ask("email:a@example.com", { PEPPER: "p" })).status, 503);
  for (const bad of ["ip:203.0.113.1", "net:203.0.113.0/24", "github:x", "", "email:", `email:${"a".repeat(300)}@x.com`]) assert.equal((await ask(bad)).status, 400, bad);
});
