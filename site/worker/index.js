// privacydatamap.org Worker: serves the static site and runs the review API.
//
// Privacy design: the reviewer's email address is used to send one confirmation
// message and is never written to our database. Cloudflare's delivery log keeps
// it for 31 days. Only a keyed one-way fingerprint
// (HMAC-SHA-256) is stored, to stop duplicate reviews.

import { cleanupStatements, leads, share, summary } from "./share.js";
import { makeFingerprint, withManage } from "./manage-hook.js"; // off by default: docs/MANAGE.md

const CONFIRM_WINDOW_MS = 30 * 60 * 1000;
const PENDING_TTL_MS = 24 * 60 * 60 * 1000;
const IP_TTL_MS = 30 * 24 * 60 * 60 * 1000;
const NET_TTL_MS = 90 * 24 * 60 * 60 * 1000;
const MAX_PER_ADDRESS_PER_DAY = 3; // unclicked confirmation links to one address
const MAX_EMAILS_PER_DAY = 150; // site-wide, below Cloudflare's 200/day allowance
const MIN_REVIEW_MS = 60 * 1000;
const GOLD_MIN_NETWORKS = 3;
const MAX_BODY = 128 * 1024; // about 30 statements, each with MAX_QUOTE of pasted text
const MAX_COMMENT = 5000; // Also in site/build.py.
const MAX_QUOTE = 2000; // Also in site/build.py.
const MAX_PER_IP_PER_HOUR = 10;
const MAX_EMAILS_PER_NET_PER_DAY = 20; // so one network can't use up the site-wide allowance
const MAX_DISPUTES_PER_DAY = 5; // per reviewer or network; the rest are held for a person
const WITHDRAWN_TTL_MS = 365 * 24 * 60 * 60 * 1000;
const BURST_WINDOW_MS = 10 * 60 * 1000;
const BURST_LIMIT = 3;
const POINTS = { email: 1, github: 2 };
const REQUESTS_PER_NET_PER_HOUR = 10;
const REQUEST_LOG_TTL_MS = 30 * 24 * 60 * 60 * 1000;
const LIVE_MEDALS_TTL_S = 3600;
const PUBLIC_LIST_TTL_S = 60;
export const DOMAIN_RE = /^[a-z0-9_]{1,64}$/;
const ANSWERS = new Set(["yes", "no", "missing"]);
// "fixed": the reviewer disputed the statement, and the entry was corrected because of it. Nobody can send it.
const AGREES = new Set(["yes", "fixed"]);

const API_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store, no-transform",
  "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "strict-transport-security": "max-age=31536000; includeSubDomains",
  "cross-origin-resource-policy": "same-origin",
};

const PAGE_HEADERS = {
  "content-type": "text/html; charset=utf-8",
  "cache-control": "no-store, no-transform",
  "content-security-policy":
    "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
  "x-content-type-options": "nosniff",
  // Not no-referrer: under that policy browsers send "Origin: null" with the
  // confirm form, which the origin check below then rejects.
  "referrer-policy": "same-origin",
  "strict-transport-security": "max-age=31536000; includeSubDomains",
  "x-robots-tag": "noindex",
  "x-frame-options": "DENY",
};

const json = (status, body, extra = {}) =>
  new Response(JSON.stringify(body), { status, headers: { ...API_HEADERS, ...extra } });

// ---------------------------------------------------------------- helpers
const enc = new TextEncoder();
const b64url = (bytes) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");

// The block of addresses a connection belongs to: IPv4 /24 or IPv6 /48.
// Only a keyed hash of this is stored; the address itself never is.
export function networkPrefix(ip) {
  const addr = String(ip || "").trim();
  if (!addr) return null;
  if (addr.includes(":")) {
    const [head, tail = ""] = addr.split("::");
    const h = head ? head.split(":") : [];
    const t = addr.includes("::") && tail ? tail.split(":") : [];
    const groups = addr.includes("::") ? [...h, ...Array(8 - h.length - t.length).fill("0"), ...t] : h;
    if (groups.length !== 8) return null;
    return `${groups.slice(0, 3).map((g) => parseInt(g || "0", 16).toString(16)).join(":")}::/48`;
  }
  const p = addr.split(".");
  if (p.length !== 4 || p.some((x) => !/^\d{1,3}$/.test(x))) return null;
  return `${p[0]}.${p[1]}.${p[2]}.0/24`;
}

// What "one connection" means for the hourly limit: an IPv4 address, or an IPv6 /64.
// A home gets at least a whole /64, so limiting single IPv6 addresses limits nothing.
export function connectionKey(ip) {
  const addr = String(ip || "").trim();
  if (!addr.includes(":")) return addr || null;
  const [head, tail = ""] = addr.split("::");
  const h = head ? head.split(":") : [];
  const t = addr.includes("::") && tail ? tail.split(":") : [];
  const groups = addr.includes("::") ? [...h, ...Array(Math.max(0, 8 - h.length - t.length)).fill("0"), ...t] : h;
  if (groups.length !== 8) return addr;
  return `${groups.slice(0, 4).map((g) => parseInt(g || "0", 16).toString(16)).join(":")}::/64`;
}

// Look up a name someone sent, ignoring what every object inherits ("constructor").
const own = (map, name) => (typeof name === "string" && Object.hasOwn(map, name) ? map[name] : undefined);

// A request body as text, or null once it is over max bytes. Stops reading there, so a huge
// one is never held in memory, whatever length it claims to have.
export async function readText(request, max) {
  if (Number(request.headers.get("content-length")) > max) return null;
  if (!request.body) return "";
  const reader = request.body.getReader();
  const decoder = new TextDecoder();
  let [text, size] = ["", 0];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return text + decoder.decode();
    size += value.byteLength;
    if (size > max) {
      await reader.cancel().catch(() => {});
      return null;
    }
    text += decoder.decode(value, { stream: true });
  }
}

// The JSON object in a request body, or null for anything else.
function parseObject(raw) {
  try {
    const value = JSON.parse(raw);
    return value && typeof value === "object" && !Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
}

const isUniqueError = (err) => /UNIQUE constraint failed/i.test(String(err && err.message));

async function sha256(text) {
  return hex(await crypto.subtle.digest("SHA-256", enc.encode(text)));
}

async function hmac(secret, text) {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", key, enc.encode(text)));
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// ---------------------------------------------------------------- email checks
const EMAIL_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$/;

export function normaliseEmail(raw) {
  const email = String(raw).trim().toLowerCase();
  if (email.length > 254 || !EMAIL_RE.test(email)) return null;
  let [local, domain] = email.split("@");
  if (domain === "googlemail.com") domain = "gmail.com";
  local = local.split("+")[0];
  if (domain === "gmail.com") local = local.replace(/\./g, "");
  if (!local) return null;
  const [origLocal] = String(raw).trim().split("@");
  return { address: `${origLocal}@${domain}`, normalised: `${local}@${domain}`, domain };
}

let disposable = null;
async function isDisposable(env, origin, domain) {
  if (!disposable) {
    const res = await env.ASSETS.fetch(new Request(`${origin}/data/disposable-domains.txt`));
    disposable = new Set((await res.text()).split("\n").filter(Boolean));
  }
  const parts = domain.split(".");
  for (let i = 0; i < parts.length - 1; i += 1) {
    if (disposable.has(parts.slice(i).join("."))) return true;
  }
  return false;
}

async function acceptsMail(domain) {
  try {
    const res = await fetch(`https://cloudflare-dns.com/dns-query?name=${encodeURIComponent(domain)}&type=MX`, {
      headers: { accept: "application/dns-json" },
    });
    if (!res.ok) return true; // don't reject people because DNS lookup failed
    const data = await res.json();
    const mx = (data.Answer || []).filter((a) => a.type === 15);
    if (mx.length) return !mx.every((a) => /\s\.$/.test(a.data) || a.data.trim() === "0 ."); // null MX
    // No MX: mail falls back to the A/AAAA record.
    const a = await fetch(`https://cloudflare-dns.com/dns-query?name=${encodeURIComponent(domain)}&type=A`, {
      headers: { accept: "application/dns-json" },
    });
    const ad = await a.json();
    return (ad.Answer || []).some((r) => r.type === 1);
  } catch {
    return true;
  }
}

async function verifyTurnstile(env, token, ip) {
  const form = new FormData();
  form.append("secret", env.TURNSTILE_SECRET);
  form.append("response", token);
  if (ip) form.append("remoteip", ip);
  const res = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", { method: "POST", body: form });
  const data = await res.json();
  return data.success === true && (!env.TURNSTILE_HOSTNAME || data.hostname === env.TURNSTILE_HOSTNAME);
}

// ---------------------------------------------------------------- knowledge base
let kbCache = null;
async function kb(env, origin) {
  if (!kbCache) {
    const res = await env.ASSETS.fetch(new Request(`${origin}/data/kb.json`));
    kbCache = await res.json();
  }
  return kbCache;
}

// Integrations people can ask for (built by scripts/build_integration_list.py).
let integrationsCache = null;
async function integrations(env, origin) {
  if (!integrationsCache) {
    const res = await env.ASSETS.fetch(new Request(`${origin}/data/integrations.json`));
    integrationsCache = await res.json();
  }
  return integrationsCache;
}

// ---------------------------------------------------------------- handlers
async function submitReview(request, env, ctx) {
  const url = new URL(env.SITE_ORIGIN);
  const origin = request.headers.get("origin");
  if (origin !== url.origin) return json(403, { error: "Reviews can only be sent from privacydatamap.org." });
  if (!(request.headers.get("content-type") || "").startsWith("application/json"))
    return json(415, { error: "Send the review as JSON." });
  const raw = await readText(request, MAX_BODY);
  if (raw === null) return json(413, { error: "That review is too long." });
  const body = parseObject(raw);
  if (!body) return json(400, { error: "That review couldn't be read." });

  const entries = await kb(env, url.origin);
  const entry = own(entries, body.domain);
  if (!entry) return json(404, { error: "That entry doesn't exist." });
  if (body.hash !== entry.hash)
    return json(409, { error: "This entry has changed since you opened it. Reload the page and review the new version." });

  const answers = body.answers && typeof body.answers === "object" ? body.answers : {};
  const keys = Object.keys(answers);
  if (keys.length !== entry.statements.length || !entry.statements.every((id) => ANSWERS.has(answers[id])))
    return json(400, { error: "Answer every statement before sending." });
  // Asked again here, not only by the page. Our word on "authors' reviews are worth nothing" depends on it.
  if (body.not_author !== true)
    return json(400, { error: "Tick the box to say you didn't write this entry or the policy it describes. If you don't see one, reload the page." });
  const comment = typeof body.comment === "string" ? body.comment.slice(0, MAX_COMMENT) : "";
  // The policy's own words, pasted under a disputed statement. Optional.
  const pasted = body.quotes && typeof body.quotes === "object" ? body.quotes : {};
  const quotes = {};
  for (const id of keys) {
    const text = answers[id] !== "yes" && own(pasted, id);
    if (typeof text === "string" && text.trim()) quotes[id] = text.trim().slice(0, MAX_QUOTE);
  }
  // Effort signals, reported by the page. They only decide whether a review is held for a person to look at.
  const elapsed = Number(body.elapsed_ms);
  const opened = Number(body.opened);
  let heldReason = null;
  if (!(elapsed >= MIN_REVIEW_MS)) heldReason = "quick";
  else if (!(opened >= 1)) heldReason = "no_sources";

  const ip = request.headers.get("cf-connecting-ip") || "";
  if (!body.turnstile || !(await verifyTurnstile(env, String(body.turnstile), ip)))
    return json(400, { error: "The bot check didn't pass. Reload the page and try again." });

  const email = normaliseEmail(body.email || "");
  if (!email) return json(400, { error: "That doesn't look like an email address." });
  if (await isDisposable(env, url.origin, email.domain))
    return json(400, { error: "Disposable email addresses can't be used. Use an address you'll keep." });
  if (!(await acceptsMail(email.domain)))
    return json(400, { error: `${email.domain} can't receive email. Check the address.` });

  const now = Date.now();
  const reviewer = await hmac(env.PEPPER, `email:${email.normalised}`);
  const connection = connectionKey(ip);
  const ipHash = connection ? await hmac(env.PEPPER, `ip:${connection}`) : null;
  const prefix = networkPrefix(ip);
  const netHash = prefix ? await hmac(env.PEPPER, `net:${prefix}`) : null;

  const day = now - 24 * 60 * 60 * 1000;
  const sentToday = await env.DB.prepare("SELECT COUNT(*) AS n FROM reviews WHERE source = 'email' AND created_at > ?").bind(day).first();
  if (sentToday.n >= MAX_EMAILS_PER_DAY) {
    console.warn("daily email cap reached");
    return json(503, { error: "We've sent as many confirmation emails as we can today. Please try again tomorrow." });
  }
  const toAddress = await env.DB.prepare("SELECT COUNT(*) AS n FROM reviews WHERE reviewer_hash = ? AND status = 'pending' AND created_at > ?").bind(reviewer, day).first();
  if (toAddress.n >= MAX_PER_ADDRESS_PER_DAY)
    return json(429, { error: "We've already sent several confirmation links to this address today. Use one of those, or try again tomorrow." });

  if (ipHash) {
    const recent = await env.DB.prepare("SELECT COUNT(*) AS n FROM reviews WHERE ip_hash = ? AND created_at > ?")
      .bind(ipHash, now - 60 * 60 * 1000).first();
    if (recent.n >= MAX_PER_IP_PER_HOUR)
      return json(429, { error: "Too many reviews from your network in the last hour. Try again later." });
  }
  if (netHash) {
    const fromNet = await env.DB.prepare("SELECT COUNT(*) AS n FROM reviews WHERE net_hash = ? AND source = 'email' AND created_at > ?")
      .bind(netHash, day).first();
    if (fromNet.n >= MAX_EMAILS_PER_NET_PER_DAY)
      return json(429, { error: "Too many reviews from your network today. Please try again tomorrow." });
  }
  const dup = await env.DB.prepare(
    "SELECT 1 FROM reviews WHERE domain = ? AND entry_hash = ? AND reviewer_hash = ? AND status IN ('confirmed','held') AND carried_from IS NULL",
  ).bind(body.domain, entry.hash, reviewer).first();
  if (dup) return json(409, { error: "That email address has already reviewed this version of the entry. Thank you." });

  const tokenBytes = crypto.getRandomValues(new Uint8Array(32));
  const token = b64url(tokenBytes);
  const id = crypto.randomUUID();
  // The limits again, inside the insert: requests sent at the same moment all pass the
  // checks above, but the database runs one statement at a time.
  const saved = await env.DB.prepare(
    `INSERT INTO reviews (id, domain, entry_hash, source, reviewer_hash, answers, comment, ip_hash, net_hash, held_reason, status, token_hash, created_at, quotes)
     SELECT ?1, ?2, ?3, 'email', ?4, ?5, ?6, ?7, ?8, ?9, 'pending', ?10, ?11, ?18
     WHERE (SELECT COUNT(*) FROM reviews WHERE source = 'email' AND created_at > ?12) < ?14
       AND (SELECT COUNT(*) FROM reviews WHERE reviewer_hash = ?4 AND status = 'pending' AND created_at > ?12) < ?15
       AND (SELECT COUNT(*) FROM reviews WHERE ip_hash = ?7 AND created_at > ?13) < ?16
       AND (SELECT COUNT(*) FROM reviews WHERE net_hash = ?8 AND source = 'email' AND created_at > ?12) < ?17`,
  ).bind(id, body.domain, entry.hash, reviewer, JSON.stringify(answers), comment, ipHash, netHash, heldReason, await sha256(token), now,
    day, now - 60 * 60 * 1000, MAX_EMAILS_PER_DAY, MAX_PER_ADDRESS_PER_DAY, MAX_PER_IP_PER_HOUR, MAX_EMAILS_PER_NET_PER_DAY,
    Object.keys(quotes).length ? JSON.stringify(quotes) : "").run();
  if (!saved.meta.changes) return json(429, { error: "Too many reviews at once. Please try again later." });

  const link = `${url.origin}/review/confirm?t=${token}`;
  try {
    await env.EMAIL.send({
      to: email.address,
      from: { email: env.FROM_ADDRESS, name: "Privacy Data Map" },
      subject: `Confirm your review of ${entry.name}`,
      text:
        `Thanks for reviewing ${entry.name} on Privacy Data Map.\n\n` +
        `Confirm your review here (the link works once, for 30 minutes):\n${link}\n\n` +
        `If you didn't send a review, ignore this email and nothing will be counted.\n\n` +
        `We never write your email address to our database. The email service's delivery log keeps it for 31 days.\nThis is the only message you'll get from us.\n` +
        `${url.origin}/privacy/\n`,
      html:
        `<p>Thanks for reviewing <strong>${escapeHtml(entry.name)}</strong> on Privacy Data Map.</p>` +
        `<p><a href="${link}">Confirm your review</a></p>` +
        `<p>The link works once, for 30 minutes. If you didn't send a review, ignore this email and nothing will be counted.</p>` +
        `<p style="color:#5a6780">We never write your email address to our database. The email service's delivery log keeps it for 31 days. This is the only message you'll get from us. ` +
        `<a href="${url.origin}/privacy/">Privacy notice</a></p>`,
    });
  } catch (err) {
    ctx.waitUntil(env.DB.prepare("DELETE FROM reviews WHERE id = ?").bind(id).run());
    console.error("email send failed", err && err.code);
    return json(502, { error: "We couldn't send the confirmation email. Check the address and try again." });
  }
  // email.address goes out of scope here; we never store it. Cloudflare's delivery log does, for 31 days.
  return json(202, { ok: true });
}

function confirmPage(token, origin) {
  const t = escapeHtml(token);
  return new Response(
    `<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Confirm your review | Privacy Data Map</title><link rel="stylesheet" href="/styles.css"><link rel="icon" href="/favicon.svg" type="image/svg+xml"></head>
<body><main id="main"><article class="wrap prose"><h1>Confirm your review</h1>
<p class="lede">One click and your review counts.</p>
<form method="post" action="/api/confirm"><input type="hidden" name="t" value="${t}">
<button class="btn primary" type="submit">Confirm my review</button></form>
<p class="fine">This extra step stops email security scanners confirming reviews by following the link.
<a href="${origin}/privacy/">Privacy notice</a></p></article></main></body></html>`,
    { status: 200, headers: PAGE_HEADERS },
  );
}

const DAY_MS = 24 * 60 * 60 * 1000;
// SQL: whether a review says a statement is wrong or missing. Answers are JSON, statement id to answer.
const isDispute = (table) => `(${table}.answers LIKE '%:"no"%' OR ${table}.answers LIKE '%:"missing"%')`;

async function confirmReview(request, env) {
  const url = new URL(env.SITE_ORIGIN);
  const origin = request.headers.get("origin");
  if (origin && origin !== url.origin) {
    console.warn("confirm rejected: origin", origin);
    return Response.redirect(`${url.origin}/review/expired/`, 303);
  }
  const token = new URLSearchParams((await readText(request, 1024)) || "").get("t") || "";
  if (!/^[A-Za-z0-9_-]{40,50}$/.test(token)) return Response.redirect(`${url.origin}/review/expired/`, 303);
  const row = await env.DB.prepare("SELECT * FROM reviews WHERE token_hash = ? AND status = 'pending'")
    .bind(await sha256(token)).first();
  const now = Date.now();
  if (!row || now - row.created_at > CONFIRM_WINDOW_MS) {
    console.warn("confirm rejected:", row ? "expired" : "unknown or used token");
    return Response.redirect(`${url.origin}/review/expired/`, 303);
  }

  const dup = await env.DB.prepare(
    "SELECT 1 FROM reviews WHERE domain = ? AND entry_hash = ? AND reviewer_hash = ? AND status IN ('confirmed','held') AND carried_from IS NULL",
  ).bind(row.domain, row.entry_hash, row.reviewer_hash).first();
  if (dup) {
    await env.DB.prepare("DELETE FROM reviews WHERE id = ?").bind(row.id).run();
    return Response.redirect(`${url.origin}/review/confirmed/`, 303);
  }
  // Decide and record in one transaction, so links confirmed at the same moment can't both count.
  try {
    await env.DB.batch([
      // This person's review of the old questions makes way for the one of the new questions, so that they never
      // count twice. First, because the unique index allows one, and so that it doesn't hold its own successor.
      env.DB.prepare(
        `DELETE FROM reviews WHERE domain = ?2 AND entry_hash = ?3 AND reviewer_hash = ?4 AND carried_from IS NOT NULL
           AND EXISTS (SELECT 1 FROM reviews p WHERE p.id = ?1 AND p.status = 'pending')`,
      ).bind(row.id, row.domain, row.entry_hash, row.reviewer_hash),
      // One counted review per network per entry version: a second (a partner, an office) waits for a person.
      // So do bursts, and more disputes in a day than one person is likely to find.
      env.DB.prepare(
        `UPDATE reviews SET held_reason = CASE
           WHEN net_hash IS NOT NULL AND EXISTS (SELECT 1 FROM reviews r WHERE r.domain = reviews.domain AND r.entry_hash = reviews.entry_hash
             AND r.net_hash = reviews.net_hash AND r.status = 'confirmed' AND r.id != reviews.id) THEN 'network'
           WHEN ip_hash IS NOT NULL AND (SELECT COUNT(*) FROM reviews r WHERE r.domain = reviews.domain AND r.ip_hash = reviews.ip_hash
             AND r.created_at > ?2 AND r.id != reviews.id) >= ?3 THEN 'burst'
           WHEN ${isDispute("reviews")} AND (SELECT COUNT(*) FROM reviews r WHERE (r.reviewer_hash = reviews.reviewer_hash
             OR r.net_hash = reviews.net_hash) AND r.status = 'confirmed' AND r.confirmed_at > ?4 AND ${isDispute("r")}
             AND r.id != reviews.id) >= ?5 THEN 'disputes'
           END
         WHERE id = ?1 AND status = 'pending' AND held_reason IS NULL`,
      ).bind(row.id, now - BURST_WINDOW_MS, BURST_LIMIT - 1, now - DAY_MS, MAX_DISPUTES_PER_DAY),
      env.DB.prepare(
        `UPDATE reviews SET status = CASE WHEN held_reason IS NULL THEN 'confirmed' ELSE 'held' END, confirmed_at = ?2, token_hash = NULL
         WHERE id = ?1 AND status = 'pending'`,
      ).bind(row.id, now),
    ]);
  } catch (err) {
    if (!isUniqueError(err)) throw err;
    // The same person's other link for this entry was confirmed first.
    await env.DB.prepare("DELETE FROM reviews WHERE id = ?").bind(row.id).run();
  }
  return Response.redirect(`${url.origin}/review/confirmed/`, 303);
}

// ---------------------------------------------------------------- GitHub reviews
// A workflow in this repository (.github/workflows/kb-review.yml) posts each review
// issue here with a GitHub Actions OIDC token. Only that workflow, on main, in
// this repository, can mint a token these checks accept, so no shared secret exists.
// .github/workflows/review-merged.yml does the same for merged review files (reviews/).
const GH_ISSUER = "https://token.actions.githubusercontent.com";
const GH_REPO = "molehome/ha-privacy-data-map";
const GH_WORKFLOW = `${GH_REPO}/.github/workflows/kb-review.yml@refs/heads/main`;
const MIN_ACCOUNT_AGE_DAYS = 30;
const OWN_DOMAIN = "privacy_data_map"; // this project's own entry; also in site/build.py

let jwks = null;
let jwksAt = 0;
async function githubKeys(force = false) {
  if (!jwks || force || Date.now() - jwksAt > 60 * 60 * 1000) {
    const res = await fetch(`${GH_ISSUER}/.well-known/jwks`, { headers: { "user-agent": "privacydatamap.org" } });
    if (!res.ok) throw new Error(`jwks ${res.status}`);
    jwks = (await res.json()).keys;
    jwksAt = Date.now();
  }
  return jwks;
}

const b64urlDecode = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));

export const POLICY_TOKEN = { events: ["schedule", "workflow_dispatch"], workflow: `${GH_REPO}/.github/workflows/policy-submissions.yml@refs/heads/main` };
export const LEADS_TOKEN = { events: ["schedule", "workflow_dispatch"], workflow: `${GH_REPO}/.github/workflows/share-leads.yml@refs/heads/main` };
export const FILES_TOKEN = { events: ["push"], workflow: `${GH_REPO}/.github/workflows/review-merged.yml@refs/heads/main` };
export const HELD_TOKEN = { events: ["schedule", "workflow_dispatch"], workflow: `${GH_REPO}/.github/workflows/held-reviews.yml@refs/heads/main` };

export async function verifyGithubToken(token, audience, now = Date.now(), expect = { events: ["issues"], workflow: GH_WORKFLOW }) {
  const parts = String(token).split(".");
  if (parts.length !== 3) throw new Error("malformed token");
  const header = JSON.parse(new TextDecoder().decode(b64urlDecode(parts[0])));
  const claims = JSON.parse(new TextDecoder().decode(b64urlDecode(parts[1])));
  if (header.alg !== "RS256") throw new Error("unexpected alg");
  let jwk = (await githubKeys()).find((k) => k.kid === header.kid);
  if (!jwk) jwk = (await githubKeys(true)).find((k) => k.kid === header.kid);
  if (!jwk) throw new Error("unknown key");
  const key = await crypto.subtle.importKey("jwk", { kty: jwk.kty, n: jwk.n, e: jwk.e, alg: "RS256", ext: true },
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64urlDecode(parts[2]), enc.encode(`${parts[0]}.${parts[1]}`));
  if (!ok) throw new Error("bad signature");
  const t = Math.floor(now / 1000);
  if (claims.iss !== GH_ISSUER) throw new Error("issuer");
  if (claims.aud !== audience) throw new Error("audience");
  if (!(claims.exp > t) || (claims.nbf && claims.nbf > t + 60)) throw new Error("expired");
  if (claims.repository !== GH_REPO) throw new Error("repository");
  if (claims.ref !== "refs/heads/main") throw new Error("ref");
  if (!expect.events.includes(claims.event_name)) throw new Error("event");
  if (claims.job_workflow_ref !== expect.workflow) throw new Error("workflow");
  return claims;
}

// A merged review file: <domain>/<region or main>/<login>.yaml under reviews/. Also in scripts/review_file.py.
const REVIEW_PATH_RE = /^([a-z0-9][a-z0-9_]{0,63})\/(main|eu|gb|us|ca|au)\/([a-z0-9](?:-?[a-z0-9]){0,38})\.yaml$/;
const SERVER_VERDICTS = new Set(["fits", "doesnt_fit", "cant_tell"]);
const MAX_SERVER_NOTE = 1000; // Also in reviews/schema.json.

// Whether an entry's checked_by says this account wrote it. Also in scripts/review_file.py.
export function isAuthor(checkedBy, login) {
  const m = /(?:^@|\bsubmission by @?)([a-z0-9-]+)$/i.exec(String(checkedBy || "").trim());
  return Boolean(m) && m[1].toLowerCase() === String(login).toLowerCase();
}

// What the reviewer said about the servers in the code, as stored. For the maintainer only: never published.
function serversVerdict(raw) {
  if (!raw || typeof raw !== "object" || !SERVER_VERDICTS.has(raw.verdict) || !/^[0-9a-f]{16}$/.test(raw.version)) return null;
  return JSON.stringify({ verdict: raw.verdict, version: raw.version, note: typeof raw.note === "string" ? raw.note.slice(0, MAX_SERVER_NOTE) : "" });
}

async function githubReview(request, env) {
  const auth = request.headers.get("authorization") || "";
  const body = parseObject(await readText(request, MAX_BODY));
  // Each workflow can only send its own kind: one with a path has to come from review-merged.yml.
  const isFile = body !== null && Object.hasOwn(body, "path");
  try {
    await verifyGithubToken(auth.replace(/^Bearer\s+/i, ""), env.SITE_ORIGIN, Date.now(), isFile ? FILES_TOKEN : undefined);
  } catch (err) {
    console.warn("github review rejected:", err.message);
    return json(401, { error: "Not a token from this repository's review workflow." });
  }
  const incomplete = () => json(400, { status: "rejected", reason: "The workflow sent an incomplete review." });
  if (isFile) {
    const path = REVIEW_PATH_RE.exec(typeof body.path === "string" ? body.path : "");
    if (!path) return incomplete();
    const [, domain, region, login] = path;
    return await reviewFile(body, { ref: `github:reviews/${body.path}`, domain: region === "main" ? domain : `${domain}@${region}`, login }, env, incomplete);
  }
  if (!body || !Number.isInteger(body.issue) || !Number.isInteger(body.user_id)) return incomplete();
  const ref = `github:#${body.issue}`;

  const reviewer = await hmac(env.PEPPER, `github:${body.user_id}`);
  if (body.action === "withdraw") {
    await withdrawReview(env, ref, reviewer, body.by_maintainer);
    return json(200, { status: "withdrawn" });
  }
  // Only reopening the issue brings a withdrawn review back. GitHub doesn't let an author
  // reopen an issue that a maintainer closed.
  if (body.reopened) await env.DB.prepare("DELETE FROM withdrawn WHERE ref = ?").bind(ref).run();
  else if (await env.DB.prepare("SELECT 1 FROM withdrawn WHERE ref = ?").bind(ref).first()) return json(200, { status: "withdrawn" });

  const entry = own(await kb(env, env.SITE_ORIGIN), body.domain);
  const reject = rejecter(env, ref);
  if (!entry) return reject(`There is no entry called \`${String(body.domain || "").slice(0, 60)}\`. Use the integration's short name, shown on its page.`);
  if (!body.checked_all || !body.not_author) return reject("Both confirmation boxes need ticking.");
  const answers = body.all_match ? Object.fromEntries(entry.statements.map((id) => [id, "yes"])) : { github: "no" };
  return await storeGithubReview(env, { ref, reviewer, domain: body.domain, entry, login: body.login, created: body.account_created_at, answers,
    comment: String(body.details || "").slice(0, MAX_COMMENT), servers: "", reject });
}

// A review file that was merged into main, changed there or deleted.
async function reviewFile(body, { ref, domain, login }, env, incomplete) {
  if (body.action === "withdraw") {
    // The account may be gone by now, so its fingerprint can come from the review itself.
    const stored = await env.DB.prepare("SELECT reviewer_hash FROM reviews WHERE ref = ?1 UNION ALL SELECT reviewer_hash FROM withdrawn WHERE ref = ?1").bind(ref).first();
    if (stored) await withdrawReview(env, ref, stored.reviewer_hash, body.by_maintainer);
    return json(200, { status: "withdrawn" });
  }
  const servers = serversVerdict(body.servers);
  if (body.action !== "upsert" || !Number.isInteger(body.user_id) || String(body.login).toLowerCase() !== login || !servers) return incomplete();
  const entry = own(await kb(env, env.SITE_ORIGIN), domain);
  // Nothing is changed: the site may be about to get the version this review is of.
  if (!entry || body.entry_version !== entry.hash) return json(200, { status: "stale" });

  const reject = rejecter(env, ref);
  if (body.confirmed_by_person !== true || body.not_author !== true) return reject("The reviewer has to confirm the answers, and that they didn't write the entry.");
  const sent = body.answers && typeof body.answers === "object" ? body.answers : {};
  if (Object.keys(sent).length !== entry.statements.length || !entry.statements.every((id) => ANSWERS.has(own(sent, id))))
    return reject("Every statement needs an answer.");
  const answers = Object.fromEntries(entry.statements.map((id) => [id, sent[id]]));
  const reviewer = await hmac(env.PEPPER, `github:${body.user_id}`);
  const comment = typeof body.comment === "string" ? body.comment.slice(0, MAX_COMMENT) : "";
  // Sent again unchanged, as when a workflow is run again: don't undo what the maintainer did with it.
  const now = await env.DB.prepare("SELECT * FROM reviews WHERE ref = ?").bind(ref).first();
  if (now && now.domain === domain && now.entry_hash === entry.hash && now.reviewer_hash === reviewer && now.comment === comment
    && now.servers === servers && now.answers === JSON.stringify(answers)) return await reviewStatus(env, ref, domain);
  // The reviewer deleted it before and is back. What a maintainer withdrew is refused below.
  await env.DB.prepare("DELETE FROM withdrawn WHERE ref = ? AND by_maintainer = 0").bind(ref).run();
  return await storeGithubReview(env, { ref, reviewer, domain, entry, login, created: body.account_created_at, answers, comment, servers, reject });
}

const rejecter = (env, ref) => async (reason) => {
  await env.DB.prepare("DELETE FROM reviews WHERE ref = ?").bind(ref).run();
  return json(200, { status: "rejected", reason });
};

// Remember it, so that editing the closed issue doesn't bring the review back. When a
// maintainer withdrew it, a new issue or file from the same account doesn't either.
async function withdrawReview(env, ref, reviewer, byMaintainer) {
  await env.DB.batch([
    env.DB.prepare(
      `INSERT INTO withdrawn (ref, domain, entry_hash, reviewer_hash, by_maintainer, withdrawn_at)
       SELECT ?1, (SELECT domain FROM reviews WHERE ref = ?1), (SELECT entry_hash FROM reviews WHERE ref = ?1), ?2, ?3, ?4
       WHERE true ON CONFLICT(ref) DO UPDATE SET domain = COALESCE(excluded.domain, domain), entry_hash = COALESCE(excluded.entry_hash, entry_hash),
         by_maintainer = MAX(by_maintainer, excluded.by_maintainer), withdrawn_at = excluded.withdrawn_at`,
    ).bind(ref, reviewer, byMaintainer ? 1 : 0, Date.now()),
    env.DB.prepare("DELETE FROM reviews WHERE ref = ?").bind(ref),
  ]);
}

// The rules every GitHub review has to meet, however it was sent, and the review itself.
async function storeGithubReview(env, { ref, reviewer, domain, entry, login, created, answers, comment, servers, reject }) {
  const ageDays = (Date.now() - Date.parse(created)) / 86400000;
  if (!(ageDays >= MIN_ACCOUNT_AGE_DAYS)) return reject(`GitHub accounts need to be at least ${MIN_ACCOUNT_AGE_DAYS} days old to review.`);
  if (isAuthor(entry.author, login)) return reject("Authors can't review their own entry.");
  if (domain.split("@")[0] === OWN_DOMAIN && String(login).toLowerCase() === GH_REPO.split("/")[0])
    return reject("This entry is about this project's own policy, so its maintainer can't review it.");

  const blocked = await env.DB.prepare(
    "SELECT 1 FROM withdrawn WHERE reviewer_hash = ? AND domain = ? AND entry_hash = ? AND by_maintainer = 1",
  ).bind(reviewer, domain, entry.hash).first();
  if (blocked) return reject("A maintainer withdrew your earlier review of this version of the entry.");
  const other = await env.DB.prepare(
    "SELECT ref FROM reviews WHERE domain = ? AND entry_hash = ? AND reviewer_hash = ? AND status IN ('confirmed','held') AND carried_from IS NULL AND (ref IS NULL OR ref != ?)",
  ).bind(domain, entry.hash, reviewer, ref).first();
  if (other) return reject("You've already reviewed this version of the entry.");

  const disputes = Object.values(answers).some((v) => v !== "yes");
  // Servers that don't fit are a question for the maintainer, not a statement the policy contradicts.
  const holdServers = !disputes && servers !== "" && JSON.parse(servers).verdict === "doesnt_fit";
  const now = Date.now();
  try {
    await env.DB.batch([
      // As for email: the same account's carried review makes way for this one.
      env.DB.prepare(
        "DELETE FROM reviews WHERE domain = ? AND entry_hash = ? AND reviewer_hash = ? AND carried_from IS NOT NULL AND ref IS NOT ?",
      ).bind(domain, entry.hash, reviewer, ref),
      env.DB.prepare(
        `INSERT INTO reviews (id, domain, entry_hash, source, reviewer_hash, answers, comment, status, held_reason, created_at, confirmed_at, ref, servers)
         SELECT ?1, ?2, ?3, 'github', ?4, ?5, ?6, CASE WHEN h.over OR ?13 THEN 'held' ELSE 'confirmed' END,
           CASE WHEN h.over THEN 'disputes' WHEN ?13 THEN 'servers' END, ?7, ?7, ?8, ?12
         FROM (SELECT ?9 AND (SELECT COUNT(*) FROM reviews r WHERE r.reviewer_hash = ?4 AND r.status = 'confirmed' AND r.confirmed_at > ?10
           AND ${isDispute("r")} AND r.ref IS NOT ?8) >= ?11 AS over) h
         WHERE true ON CONFLICT(ref) WHERE ref IS NOT NULL DO UPDATE SET domain = excluded.domain, entry_hash = excluded.entry_hash,
           reviewer_hash = excluded.reviewer_hash, answers = excluded.answers, comment = excluded.comment, status = excluded.status,
           held_reason = excluded.held_reason, confirmed_at = excluded.confirmed_at, servers = excluded.servers, carried_from = NULL`,
      ).bind(crypto.randomUUID(), domain, entry.hash, reviewer, JSON.stringify(answers), comment, now, ref,
        disputes ? 1 : 0, now - DAY_MS, MAX_DISPUTES_PER_DAY, servers, holdServers ? 1 : 0),
    ]);
  } catch (err) {
    if (!isUniqueError(err)) throw err;
    return reject("You've already reviewed this version of the entry.");
  }
  return await reviewStatus(env, ref, domain);
}

async function reviewStatus(env, ref, domain) {
  const { status, answers } = await env.DB.prepare("SELECT status, answers FROM reviews WHERE ref = ?").bind(ref).first();
  // Not why: the workflow's log is public.
  if (status === "held") return json(200, { status: "held" });
  const medal = (await medalsData(env))[domain];
  return json(200, { status: Object.values(JSON.parse(answers)).every((v) => AGREES.has(v)) ? "counted" : "disputed", medal: medal.medal, points: medal.points });
}

// Bronze: two separate AI readings, settled (kb/<domain>.yaml, `settled`). Silver and Gold: people.
export function medalFor(points, disputed, broad = true, settled = false) {
  if (disputed) return "disputed";
  if (points >= 5 && broad) return "gold";
  if (points >= 1) return "silver";
  if (settled) return "bronze";
  return "none";
}

async function medalsData(env) {
  const entries = await kb(env, env.SITE_ORIGIN);
  const { results } = await env.DB.prepare(
    "SELECT id, domain, entry_hash, source, answers, net_hash, carried_from FROM reviews WHERE status = 'confirmed'",
  ).all();
  const held = (await env.DB.prepare("SELECT domain, COUNT(*) AS n FROM reviews WHERE status = 'held' GROUP BY domain").all()).results;
  const out = {};
  const nets = {};
  for (const [domain] of Object.entries(entries)) {
    out[domain] = { points: 0, reviewers: 0, disputed: false, held: 0, github: false, carried: 0 };
    nets[domain] = new Set();
  }
  for (const h of held) if (out[h.domain]) out[h.domain].held = h.n;
  for (const r of results) {
    const e = entries[r.domain];
    const o = out[r.domain];
    if (!e || !o || r.entry_hash !== e.hash) continue;
    const answers = JSON.parse(r.answers);
    if (Object.values(answers).some((v) => !AGREES.has(v))) {
      o.disputed = true;
      continue;
    }
    o.points += POINTS[r.source] || 0;
    o.reviewers += 1;
    if (r.carried_from) o.carried += 1;
    if (r.source === "github") o.github = true;
    else nets[r.domain].add(r.net_hash || r.id); // hashes older than 90 days are cleared: count each as its own network
  }
  for (const [domain, o] of Object.entries(out)) {
    o.networks = nets[domain].size;
    o.medal = medalFor(o.points, o.disputed, o.github || o.networks >= GOLD_MIN_NETWORKS, entries[domain].settled === true);
  }
  return out;
}

// Anyone can read these lists as often as they like, so the database is asked at most
// once a minute in each Cloudflare location.
async function cachedList(path, env, ctx, build) {
  const key = new Request(`${env.SITE_ORIGIN}${path}`);
  const hit = await caches.default.match(key);
  if (hit) return hit;
  const res = json(200, await build(), { "cache-control": `public, max-age=${PUBLIC_LIST_TTL_S}` });
  ctx.waitUntil(caches.default.put(key, res.clone()));
  return res;
}

async function medals(env) {
  const entries = {};
  // Public view: the held count and GitHub flag stay private.
  for (const [domain, o] of Object.entries(await medalsData(env))) {
    entries[domain] = { medal: o.medal, points: o.points, reviewers: o.reviewers, networks: o.networks, disputed: o.disputed };
    // Every review behind this medal was of the entry before the fixed questions.
    if (!o.disputed && o.reviewers && o.carried === o.reviewers) entries[domain].carried = true;
  }
  return { generated: new Date().toISOString(), entries };
}

// Disputes about our own entry that were turned down, and why. The maintainer is judging his own policy there, so it is public.
async function ownDecisions(env) {
  const { results } = await env.DB.prepare("SELECT day, statements, reason FROM own_decisions ORDER BY id DESC LIMIT 100").all();
  return { decisions: results.map((r) => ({ day: r.day, statements: JSON.parse(r.statements), reason: r.reason })) };
}

// Held reviews waiting for a person. Only the held-reviews workflow on main can ask.
async function heldReviews(request, env) {
  const auth = request.headers.get("authorization") || "";
  try {
    await verifyGithubToken(auth.replace(/^Bearer\s+/i, ""), env.SITE_ORIGIN, Date.now(), HELD_TOKEN);
  } catch (err) {
    console.warn("held: token rejected", err.message);
    return json(401, { error: "Not allowed." });
  }
  const { results } = await env.DB.prepare(
    "SELECT domain, COALESCE(held_reason, 'burst') AS reason, COUNT(*) AS n, MIN(confirmed_at) AS oldest FROM reviews WHERE status = 'held' AND id NOT IN (SELECT review_id FROM dispute_analysis WHERE accepted_at IS NOT NULL) GROUP BY domain, reason ORDER BY domain",
  ).all();
  return json(200, { held: results });
}


// ---------------------------------------------------------------- integration requests
// Anyone can ask for an integration to be added. No email, no account, no free text:
// only a domain from Home Assistant's own lists, so nothing personal is collected and
// nothing arbitrary reaches the public list or GitHub.
export function requestDomain(raw) {
  const domain = String(raw || "").trim().toLowerCase();
  return DOMAIN_RE.test(domain) ? domain : null;
}

async function submitRequest(request, env) {
  const url = new URL(env.SITE_ORIGIN);
  if (request.headers.get("origin") !== url.origin) return json(403, { error: "Requests can only be sent from privacydatamap.org." });
  if (!(request.headers.get("content-type") || "").startsWith("application/json")) return json(415, { error: "Send the request as JSON." });
  const raw = await readText(request, 4096);
  if (raw === null) return json(413, { error: "That request is too long." });
  const body = parseObject(raw);
  if (!body) return json(400, { error: "That request couldn't be read." });
  const domain = requestDomain(body.domain);
  const known = own(await integrations(env, url.origin), domain);
  if (!known)
    return json(404, { error: "We don't recognise that integration. Pick it from the list, or ask on GitHub if it's very new." });
  if (own(await kb(env, url.origin), domain))
    return json(409, { error: `${known[0]} is already in the knowledge base.`, url: `/kb/${domain}/` });

  const ip = request.headers.get("cf-connecting-ip") || "";
  if (!body.turnstile || !(await verifyTurnstile(env, String(body.turnstile), ip)))
    return json(400, { error: "The bot check didn't pass. Reload the page and try again." });

  const now = Date.now();
  const prefix = networkPrefix(ip);
  const netHash = prefix ? await hmac(env.PEPPER, `req:${prefix}`) : null;
  if (netHash) {
    const recent = await env.DB.prepare("SELECT COUNT(*) AS n FROM request_log WHERE net_hash = ? AND created_at > ?")
      .bind(netHash, now - 60 * 60 * 1000).first();
    if (recent.n >= REQUESTS_PER_NET_PER_HOUR)
      return json(429, { error: "Too many requests from your network in the last hour. Try again later." });
    const again = await env.DB.prepare("SELECT 1 FROM request_log WHERE domain = ? AND net_hash = ? AND created_at > ?")
      .bind(domain, netHash, now - REQUEST_LOG_TTL_MS).first();
    if (again) {
      const row = await env.DB.prepare("SELECT count FROM requests WHERE domain = ?").bind(domain).first();
      return json(200, { status: "already", name: known[0], count: row ? row.count : 1 });
    }
  }
  await env.DB.batch([
    env.DB.prepare("INSERT INTO request_log (domain, net_hash, created_at) VALUES (?, ?, ?)").bind(domain, netHash, now),
    env.DB.prepare(
      `INSERT INTO requests (domain, count, first_at, last_at) VALUES (?, 1, ?, ?)
       ON CONFLICT(domain) DO UPDATE SET count = count + 1, last_at = excluded.last_at`,
    ).bind(domain, now, now),
  ]);
  const row = await env.DB.prepare("SELECT count FROM requests WHERE domain = ?").bind(domain).first();
  return json(200, { status: "counted", name: known[0], count: row.count });
}

// Public "Most requested" list. Entries that are now in the knowledge base drop off.
async function listRequests(env) {
  const origin = env.SITE_ORIGIN;
  const [known, entries] = [await integrations(env, origin), await kb(env, origin)];
  const { results } = await env.DB.prepare(
    "SELECT domain, count, first_at, last_at FROM requests ORDER BY count DESC, last_at DESC LIMIT 200",
  ).all();
  const list = results
    .filter((r) => !entries[r.domain] && known[r.domain])
    .map((r) => ({
      domain: r.domain,
      name: known[r.domain][0],
      kind: known[r.domain][2],
      count: r.count,
      first: new Date(r.first_at).toISOString().slice(0, 10),
      last: new Date(r.last_at).toISOString().slice(0, 10),
    }));
  return { generated: new Date().toISOString(), requests: list };
}

// ---------------------------------------------------------------- live medals
// For Home Assistant installs that turned on live medal updates (off by default).
// One file for everyone, signed with Ed25519 (MEDALS_SIGNING_KEY, a non-exportable
// Worker secret); the integration ships the public key. Served from the edge cache
// with an ETag so most daily checks are a 304. Nothing about the request is logged.
const b64 = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes)));

export async function signedMedals(levels, key, now = new Date()) {
  const entries = {};
  for (const domain of Object.keys(levels).sort()) {
    // Not Bronze. Homes with 0.1.x say that people checked every medal, and Bronze comes from AI alone. Later versions
    // know which entries have it from their own copy of the knowledge base.
    if (!["none", "bronze"].includes(levels[domain])) entries[domain] = { medal: levels[domain] };
  }
  const etag = `"${(await sha256(JSON.stringify(entries))).slice(0, 32)}"`;
  const payload = enc.encode(JSON.stringify({ as_of: now.toISOString(), entries }));
  const sig = await crypto.subtle.sign("Ed25519", key, payload);
  return { etag, body: JSON.stringify({ v: 1, payload: b64(payload), sig: b64(sig) }) };
}

async function liveMedals(request, env, ctx) {
  const cacheKey = new Request(`${env.SITE_ORIGIN}/api/live-medals`);
  const cache = caches.default;
  let res = await cache.match(cacheKey);
  if (!res) {
    const levels = Object.fromEntries(Object.entries(await medalsData(env)).map(([d, o]) => [d, o.medal]));
    const { etag, body } = await signedMedals(levels, env.MEDALS_SIGNING_KEY);
    res = new Response(body, {
      status: 200,
      headers: { ...API_HEADERS, "cache-control": `public, max-age=${LIVE_MEDALS_TTL_S}`, etag },
    });
    ctx.waitUntil(cache.put(cacheKey, res.clone()));
  }
  const etag = res.headers.get("etag");
  if (etag && request.headers.get("if-none-match") === etag) {
    return new Response(null, { status: 304, headers: { etag, "cache-control": `public, max-age=${LIVE_MEDALS_TTL_S}` } });
  }
  return request.method === "HEAD" ? new Response(null, { status: 200, headers: res.headers }) : res;
}

// ---------------------------------------------------------------- policy links
// For integrations listed at /no-policy/: anyone (usually the service's owner) can send
// the link to its privacy policy. Only the link is kept; a maintainer checks the page.
const POLICY_PER_NET_PER_DAY = 5;
const POLICY_TTL_MS = 90 * 24 * 60 * 60 * 1000;

export function policyUrl(raw) {
  const text = String(raw || "").trim();
  if (text.length > 300) return null;
  let u;
  try {
    u = new URL(text);
  } catch {
    return null;
  }
  if (u.protocol !== "https:" || u.username || u.password || !u.hostname.includes(".")) return null;
  if (/^(localhost|127\.|10\.|192\.168\.|\[)/.test(u.hostname)) return null;
  u.hash = "";
  return u.toString();
}

let noPolicyCache = null;
async function noPolicy(env, origin) {
  if (!noPolicyCache) {
    const res = await env.ASSETS.fetch(new Request(`${origin}/data/no-policy.json`));
    noPolicyCache = new Set(await res.json());
  }
  return noPolicyCache;
}

async function submitPolicy(request, env) {
  const url = new URL(env.SITE_ORIGIN);
  if (request.headers.get("origin") !== url.origin) return json(403, { error: "Links can only be sent from privacydatamap.org." });
  if (!(request.headers.get("content-type") || "").startsWith("application/json")) return json(415, { error: "Send it as JSON." });
  const raw = await readText(request, 4096);
  if (raw === null) return json(413, { error: "That's too long." });
  const body = parseObject(raw);
  if (!body) return json(400, { error: "That couldn't be read." });
  const domain = requestDomain(body.domain);
  if (!domain || !(await noPolicy(env, url.origin)).has(domain)) return json(404, { error: "Choose an integration from the list." });
  const link = policyUrl(body.url);
  if (!link) return json(400, { error: "Enter the full https:// link to the privacy policy." });
  const ip = request.headers.get("cf-connecting-ip") || "";
  if (!body.turnstile || !(await verifyTurnstile(env, String(body.turnstile), ip)))
    return json(400, { error: "The bot check didn't pass. Reload the page and try again." });
  const now = Date.now();
  const prefix = networkPrefix(ip);
  const netHash = prefix ? await hmac(env.PEPPER, `pol:${prefix}`) : null;
  if (netHash) {
    const recent = await env.DB.prepare("SELECT COUNT(*) AS n FROM policy_submissions WHERE net_hash = ? AND created_at > ?")
      .bind(netHash, now - 24 * 60 * 60 * 1000).first();
    if (recent.n >= POLICY_PER_NET_PER_DAY) return json(429, { error: "Too many links from your network today. Try again tomorrow." });
  }
  const dup = await env.DB.prepare("SELECT 1 FROM policy_submissions WHERE domain = ? AND url = ?").bind(domain, link).first();
  if (!dup) {
    await env.DB.prepare("INSERT INTO policy_submissions (domain, url, net_hash, created_at) VALUES (?, ?, ?, ?)")
      .bind(domain, link, netHash, now).run();
  }
  return json(200, { status: dup ? "already" : "received" });
}

// Submitted links, for the policy-submissions workflow only.
async function pendingPolicies(request, env) {
  const auth = request.headers.get("authorization") || "";
  try {
    await verifyGithubToken(auth.replace(/^Bearer\s+/i, ""), env.SITE_ORIGIN, Date.now(), POLICY_TOKEN);
  } catch (err) {
    console.warn("policy list: token rejected", err.message);
    return json(401, { error: "Not allowed." });
  }
  const { results } = await env.DB.prepare(
    "SELECT domain, url, MIN(created_at) AS first FROM policy_submissions GROUP BY domain, url ORDER BY domain, first",
  ).all();
  return json(200, { submissions: results.map((r) => ({ domain: r.domain, url: r.url, first: new Date(r.first).toISOString().slice(0, 10) })) });
}

// ---------------------------------------------------------------- sharing (opt-in)
// Names that ten or more homes agree on. Only the share-leads workflow on main can ask.
async function shareLeads(request, env) {
  const auth = request.headers.get("authorization") || "";
  try {
    await verifyGithubToken(auth.replace(/^Bearer\s+/i, ""), env.SITE_ORIGIN, Date.now(), LEADS_TOKEN);
  } catch (err) {
    console.warn("leads: token rejected", err.message);
    return json(401, { error: "Not allowed." });
  }
  return json(200, { leads: await leads(env) });
}

// On Mondays, last week's totals to the maintainer. Not to GitHub: with few homes, a
// total can describe a single one.
async function sendSummary(env, now) {
  if (new Date(now).getUTCDay() !== 1) return;
  const report = await summary(env, now);
  if (!report) return;
  await env.EMAIL.send({
    to: env.SUMMARY_ADDRESS,
    from: { email: env.FROM_ADDRESS, name: "Privacy Data Map" },
    subject: `Weekly summary: ${report.count} ${report.count === 1 ? "home" : "homes"}, week of ${report.week}`,
    text: report.text,
  });
}

async function cleanup(env) {
  const now = Date.now();
  await env.DB.batch([
    env.DB.prepare("DELETE FROM reviews WHERE status = 'pending' AND created_at < ?").bind(now - PENDING_TTL_MS),
    env.DB.prepare("UPDATE reviews SET ip_hash = NULL WHERE ip_hash IS NOT NULL AND created_at < ?").bind(now - IP_TTL_MS),
    env.DB.prepare("UPDATE reviews SET net_hash = NULL WHERE net_hash IS NOT NULL AND created_at < ?").bind(now - NET_TTL_MS),
    env.DB.prepare("DELETE FROM withdrawn WHERE withdrawn_at < ?").bind(now - WITHDRAWN_TTL_MS),
    env.DB.prepare("DELETE FROM request_log WHERE created_at < ?").bind(now - REQUEST_LOG_TTL_MS),
    env.DB.prepare("UPDATE policy_submissions SET net_hash = NULL WHERE net_hash IS NOT NULL AND created_at < ?").bind(now - REQUEST_LOG_TTL_MS),
    env.DB.prepare("DELETE FROM policy_submissions WHERE created_at < ?").bind(now - POLICY_TTL_MS),
    env.DB.prepare("DELETE FROM dispute_analysis WHERE review_id NOT IN (SELECT id FROM reviews)"),
    ...cleanupStatements(env, now),
  ]);
}

export const manageFingerprint = makeFingerprint(hmac); // for the management dashboard, off by default

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    try {
      if (url.pathname === "/api/reviews") {
        if (request.method !== "POST") return json(405, { error: "Use POST." }, { allow: "POST" });
        return await submitReview(request, env, ctx);
      }
      if (url.pathname === "/api/confirm") {
        if (request.method !== "POST") return Response.redirect(`${env.SITE_ORIGIN}/review/expired/`, 303);
        return await withManage(request, env, ctx, confirmReview);
      }
      if (url.pathname === "/api/github-review") {
        if (request.method !== "POST") return json(405, { error: "Use POST." }, { allow: "POST" });
        return await withManage(request, env, ctx, githubReview);
      }
      if (url.pathname === "/api/held") {
        if (request.method !== "POST") return json(405, { error: "Use POST." }, { allow: "POST" });
        return await heldReviews(request, env);
      }
      if (url.pathname === "/api/medals") {
        if (request.method !== "GET" && request.method !== "HEAD") return json(405, { error: "Use GET." }, { allow: "GET" });
        return await cachedList(url.pathname, env, ctx, () => medals(env));
      }
      if (url.pathname === "/api/own-decisions") {
        if (request.method !== "GET" && request.method !== "HEAD") return json(405, { error: "Use GET." }, { allow: "GET" });
        return await cachedList(url.pathname, env, ctx, () => ownDecisions(env));
      }
      if (url.pathname === "/api/requests") {
        if (request.method === "POST") return await submitRequest(request, env);
        if (request.method === "GET" || request.method === "HEAD") return await cachedList(url.pathname, env, ctx, () => listRequests(env));
        return json(405, { error: "Use GET or POST." }, { allow: "GET, POST" });
      }
      if (url.pathname === "/api/policy-submissions") {
        if (request.method !== "POST") return json(405, { error: "Use POST." }, { allow: "POST" });
        return await submitPolicy(request, env);
      }
      if (url.pathname === "/api/policy-submissions/pending") {
        if (request.method !== "POST") return json(405, { error: "Use POST." }, { allow: "POST" });
        return await pendingPolicies(request, env);
      }
      const kind = { "/api/share/health": "health", "/api/share/answer": "answer", "/api/share/name": "name" }[url.pathname];
      if (kind) {
        if (request.method !== "POST") return json(405, { error: "Use POST." }, { allow: "POST" });
        const tools = { json, hmac, parseObject, readText, networkPrefix, connectionKey, integrations: () => integrations(env, env.SITE_ORIGIN) };
        return await share(kind, request, env, tools);
      }
      if (url.pathname === "/api/share/leads") {
        if (request.method !== "POST") return json(405, { error: "Use POST." }, { allow: "POST" });
        return await shareLeads(request, env);
      }
      if (url.pathname === "/api/live-medals") {
        if (request.method !== "GET" && request.method !== "HEAD") return json(405, { error: "Use GET." }, { allow: "GET" });
        return await liveMedals(request, env, ctx);
      }
      if (url.pathname === "/review/confirm") {
        return confirmPage(url.searchParams.get("t") || "", env.SITE_ORIGIN);
      }
      if (url.pathname.startsWith("/api/")) return json(404, { error: "Not found." });
    } catch (err) {
      console.error("request failed", url.pathname, err && err.message);
      return json(500, { error: "Something went wrong on our side. Try again in a minute." });
    }
    return env.ASSETS.fetch(request);
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(cleanup(env));
    ctx.waitUntil(sendSummary(env, event.scheduledTime).catch((err) => console.error("summary failed", err && err.message)));
  },
};
