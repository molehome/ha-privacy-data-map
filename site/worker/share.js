// What Home Assistant installs send when their owner turned on DNS community sharing (off by
// default, and only offered with DNS lookups on; see sharing.py in the integration).
//
// Privacy design:
// - A health report is never stored. It adds one to a few weekly totals.
// - An answer is a hash of a domain and an integration. The fingerprint that stops a
//   home counting twice is keyed with the answer itself, so two answers from one home
//   have unrelated fingerprints and can't be linked. Days are stored, never times.
// - Names are accepted only for a hash that REVEAL_AT networks have already sent.
// - Nothing here is published but names that passed that mark. Requests aren't logged.

const DAY_MS = 24 * 60 * 60 * 1000;
export const REVEAL_AT = 10;
export const CONFIRM_AT = 50;
const MAX_BODY = 2048;
const MAX_PER_NET_PER_DAY = 40; // all kinds together
const ANSWER_DAYS = 100;
const SEEN_DAYS = 8;
const TOTALS_DAYS = 400;
const HASH_SALT = "privacydatamap.org/share/v1";
const HASH_ROUNDS = 100000;

const BAND = new Set(["0", "1-5", "6-20", "21-50", "51+"]);
const one = (...values) => { const set = new Set(values); return (v) => set.has(v); };
const band = (v) => BAND.has(v);
// Exactly these fields, with these values: nothing else is accepted.
export const HEALTH = {
  pdm: (v) => v === "other" || (typeof v === "string" && /^\d{1,3}\.\d{1,3}\.\d{1,3}((a|b|rc|\.dev)\d{1,3})?$/.test(v)),
  dns: one("telltale", "adguard", "pihole"),
  reading: one("waiting", "ok", "cannot_connect", "invalid_url", "not_local", "invalid_auth", "bad_certificate", "redirected",
    "missing_permission", "names_hidden", "log_off", "clients_hidden", "pihole_hidden", "app_password_needed", "too_many_sessions", "no_lookups"),
  unidentified: (v) => v === "learning" || band(v),
  reload_right: band, reload_wrong: band,
};
// The totals a report adds to. Each answers one question, so nothing is counted that doesn't:
// which servers fail, and in which version; are addresses left that nothing identifies; is learning from reloads right?
const TOTALS = {
  homes: () => "all",
  reading: (r) => `${r.pdm}, ${r.dns}: ${r.reading}`,
  unidentified: (r) => r.unidentified,
  reload_right_wrong: (r) => `${r.reload_right} / ${r.reload_wrong}`,
};
const HASH_RE = /^[0-9a-f]{64}$/;
const HOST_RE = /^(?=.{4,253}$)[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63})+$/;

const day = (ms) => new Date(ms).toISOString().slice(0, 10);
export function weekOf(ms) {
  const d = new Date(ms);
  return day(ms - ((d.getUTCDay() + 6) % 7) * DAY_MS);
}

export async function pairHash(domain, integration) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(`${domain}|${integration}`), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: enc.encode(HASH_SALT), iterations: HASH_ROUNDS }, key, 256);
  return [...new Uint8Array(bits)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const exactly = (body, fields) => {
  const keys = Object.keys(body);
  return keys.length === fields.length && fields.every((f) => Object.hasOwn(body, f)) && body.v === 2;
};

// tools: { json, hmac, parseObject, readText, networkPrefix, connectionKey, integrations } from index.js
export async function share(kind, request, env, tools, now = Date.now()) {
  const { json, hmac, parseObject, readText, networkPrefix, connectionKey } = tools;
  if (!(request.headers.get("content-type") || "").startsWith("application/json")) return json(415, { error: "Send JSON." });
  const raw = await readText(request, MAX_BODY);
  if (raw === null) return json(413, { error: "Too long." });
  const body = parseObject(raw);
  if (!body) return json(400, { error: "Not readable." });
  const ip = request.headers.get("cf-connecting-ip") || "";
  const net = networkPrefix(ip);
  if (!net) return json(400, { error: "No network address." });

  const allowed = async () => {
    const res = await env.DB.prepare(
      `INSERT INTO share_rate (net_hash, day, n) VALUES (?1, ?2, 1)
       ON CONFLICT (net_hash) DO UPDATE SET n = n + 1 WHERE n < ?3`,
    ).bind(await hmac(env.PEPPER, `share-rate:${day(now)}:${net}`), day(now), MAX_PER_NET_PER_DAY).run();
    return res.meta.changes > 0;
  };
  const slowDown = () => json(429, { error: "Too much from your network today." });

  if (kind === "health") {
    const fields = Object.keys(HEALTH);
    if (!exactly(body, ["v", ...fields]) || !fields.every((f) => HEALTH[f](body[f]))) return json(400, { error: "Not a health report." });
    if (!(await allowed())) return slowDown();
    const week = weekOf(now);
    const seen = await env.DB.prepare("INSERT OR IGNORE INTO share_seen (home_hash, day) VALUES (?, ?)")
      .bind(await hmac(env.PEPPER, `share-home:${week}:${connectionKey(ip)}`), day(now)).run();
    const limit = "A coded fingerprint of your network, for today's limit: up to 2 days";
    if (!seen.meta.changes) return json(200, { ok: true, kept: ["Nothing from this report: your home already counted this week", limit] });
    const values = Object.entries(TOTALS).map(([field, value]) => [field, value(body)]);
    await env.DB.batch(values.map(([field, value]) => env.DB.prepare(
        `INSERT INTO share_totals (week, field, value, n) VALUES (?, ?, ?, 1)
         ON CONFLICT (week, field, value) DO UPDATE SET n = n + 1`,
      ).bind(week, field, value)));
    // Told to the sender, who can see it in Home Assistant next to what was sent.
    return json(200, { ok: true, kept: [
      ...values.map(([field, value]) => `Added 1 to this week's total for ${field} = ${value}`),
      "A coded fingerprint of your connection, so it counts once this week: 8 days", limit] });
  }

  if (kind === "answer") {
    if (!exactly(body, ["v", "hash"]) || !HASH_RE.test(body.hash))
      return json(400, { error: "Not an answer." });
    if (!(await allowed())) return slowDown();
    await env.DB.prepare(
      `INSERT INTO share_answers (hash, home_hash, day) VALUES (?, ?, ?)
       ON CONFLICT (hash, home_hash) DO UPDATE SET day = excluded.day`,
    ).bind(body.hash, await hmac(env.PEPPER, `share-answer:${body.hash}:${net}`), day(now)).run();
    const named = await env.DB.prepare("SELECT 1 FROM share_names WHERE hash = ?").bind(body.hash).first();
    return json(200, { ok: true, ask: !named && (await homes(env, body.hash, now)) >= REVEAL_AT, kept: [
      `The hash and today's date: ${ANSWER_DAYS} days`,
      `A coded fingerprint of your network, made for this answer only: ${ANSWER_DAYS} days`,
      "A coded fingerprint of your network, for today's limit: up to 2 days"] });
  }

  // A name, from one home, for a hash that enough homes already sent.
  if (!exactly(body, ["v", "domain", "integration"]) || typeof body.domain !== "string" || !HOST_RE.test(body.domain)
    || typeof body.integration !== "string" || !Object.hasOwn(await tools.integrations(), body.integration))
    return json(400, { error: "Not a name." });
  if (!(await allowed())) return slowDown();
  const hash = await pairHash(body.domain, body.integration);
  if ((await homes(env, hash, now)) < REVEAL_AT) return json(409, { error: "Not enough homes yet." });
  await env.DB.prepare("INSERT OR IGNORE INTO share_names (hash, domain, integration, day) VALUES (?, ?, ?, ?)")
    .bind(hash, body.domain, body.integration, day(now)).run();
  return json(200, { ok: true, kept: ["The domain, the integration and the date of the first home to name them, without saying which home",
    "A coded fingerprint of your network, for today's limit: up to 2 days"] });
}

async function homes(env, hash, now) {
  const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM share_answers WHERE hash = ? AND day > ?")
    .bind(hash, day(now - ANSWER_DAYS * DAY_MS)).first();
  return row.n;
}

// Names that passed the mark, for the leads workflow and the weekly summary.
export async function leads(env, now = Date.now()) {
  const { results } = await env.DB.prepare(
    `SELECT n.domain, n.integration, n.day AS since, (SELECT COUNT(*) FROM share_answers a WHERE a.hash = n.hash AND a.day > ?) AS homes
     FROM share_names n ORDER BY n.domain, n.integration`,
  ).bind(day(now - ANSWER_DAYS * DAY_MS)).all();
  const perDomain = {};
  for (const r of results) perDomain[r.domain] = (perDomain[r.domain] || 0) + 1;
  return results.map((r) => ({
    ...r, status: perDomain[r.domain] > 1 ? "disputed" : r.homes >= CONFIRM_AT ? "confirmed" : "lead",
  }));
}

// Plain-text summary of one week, for the maintainer only. Null when nobody reported.
export async function summary(env, now = Date.now()) {
  const [week, before] = [weekOf(now - 7 * DAY_MS), weekOf(now - 14 * DAY_MS)];
  const { results } = await env.DB.prepare("SELECT week, field, value, n FROM share_totals WHERE week IN (?, ?) ORDER BY field, n DESC, value")
    .bind(week, before).all();
  const old = new Map(results.filter((r) => r.week === before).map((r) => [`${r.field}|${r.value}`, r.n]));
  // Totals that are no longer collected stay out.
  const rows = results.filter((r) => r.week === week && Object.hasOwn(TOTALS, r.field));
  const waiting = await env.DB.prepare(
    `SELECT COUNT(*) AS hashes, COALESCE(MAX(n), 0) AS most FROM (SELECT COUNT(*) AS n FROM share_answers WHERE day > ? GROUP BY hash)`,
  ).bind(day(now - ANSWER_DAYS * DAY_MS)).first();
  const named = await leads(env, now);
  if (!rows.length && !waiting.hashes) return null;
  const count = (rows.find((r) => r.field === "homes") || { n: 0 }).n;
  const lines = [`Week of ${week}: ${count} ${count === 1 ? "home" : "homes"} reported (${old.get("homes|all") || 0} the week before).`, ""];
  let field = null;
  for (const r of rows.filter((x) => x.field !== "homes")) {
    if (r.field !== field) lines.push(`${(field = r.field)}:`);
    lines.push(`  ${r.value}: ${r.n} (was ${old.get(`${r.field}|${r.value}`) || 0})`);
  }
  lines.push("", `Learned answers: ${waiting.hashes} different, the most common from ${waiting.most} of the ${REVEAL_AT} homes needed for a name.`);
  for (const l of named) lines.push(`  ${l.domain} used by ${l.integration}: ${l.homes} homes, ${l.status}`);
  if (count > 0 && count < 5) lines.push("", "With this few homes, these totals nearly describe single homes. Don't publish them.");
  return { week, count, text: lines.join("\n") };
}

export function cleanupStatements(env, now = Date.now()) {
  const drop = (table, days) => env.DB.prepare(`DELETE FROM ${table} WHERE day < ?`).bind(day(now - days * DAY_MS));
  return [
    drop("share_rate", 1), drop("share_seen", SEEN_DAYS), drop("share_answers", ANSWER_DAYS),
    env.DB.prepare("DELETE FROM share_totals WHERE week < ?").bind(day(now - TOTALS_DAYS * DAY_MS)),
  ];
}
