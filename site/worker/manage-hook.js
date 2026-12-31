// The site's side of the management dashboard (manage/, docs/MANAGE.md). It tells the dashboard nothing until the site's
// Worker has both the binding MANAGE and the variable MANAGE_HOOK set to "on". The fingerprints need only the variable.

const isOn = (env) => env.MANAGE_HOOK === "on";

// Runs a handler, then tells the dashboard which reviews were confirmed or changed meanwhile, and only which. It never holds
// up or fails the reviewer's request: the dashboard finds anything it missed at night, withdrawn reviews included.
export async function withManage(request, env, ctx, run) {
  const since = Date.now();
  const res = await run(request, env);
  if (isOn(env) && env.MANAGE) ctx.waitUntil(tell(env, since).catch((err) => console.warn("manage hook", err && err.message)));
  return res;
}

async function tell(env, since) {
  const { results } = await env.DB.prepare("SELECT id FROM reviews WHERE confirmed_at >= ? LIMIT 5").bind(since).all();
  for (const r of results) await env.MANAGE.fetch("https://manage.internal/intake", { method: "POST", body: JSON.stringify({ review: r.id }) });
}

// Makes the fingerprint of a team member's own address or account, so that PEPPER never leaves this Worker. A named
// entrypoint: only a Worker of the same account with a service binding can reach it, never a visitor.
export const makeFingerprint = (hmac) => ({
  async fetch(request, env) {
    if (!isOn(env)) return new Response(null, { status: 503 });
    const text = await request.text();
    if (text.length > 300 || !/^((?:email|login):[^\s@]+@[^\s@]+|github:[1-9]\d{0,15})$/.test(text)) return new Response(null, { status: 400 });
    return new Response(await hmac(env.PEPPER, text));
  },
});
