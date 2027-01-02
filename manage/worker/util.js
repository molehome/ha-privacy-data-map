// Small things every part uses.
export const DAY = 86400000;
export const OWN_DOMAIN = "privacy_data_map"; // this project's own entry; also in site/worker/index.js
export const REPO = "molehome/ha-privacy-data-map";

const enc = new TextEncoder();
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const own = (map, key) => (map && typeof key === "string" && Object.hasOwn(map, key) ? map[key] : undefined);
export const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
export const sha256 = async (text) => hex(await crypto.subtle.digest("SHA-256", typeof text === "string" ? enc.encode(text) : text));
export const b64url = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
export const unb64url = (s) => Uint8Array.from(atob(String(s).replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
export const randomToken = () => b64url(crypto.getRandomValues(new Uint8Array(32)));
export const newId = () => crypto.randomUUID();
export const parse = (text, fallback = {}) => {
  try {
    return text ? JSON.parse(text) : fallback;
  } catch {
    return fallback;
  }
};
export const line = (value, max) => String(value ?? "").replace(/\s+/g, " ").trim().slice(0, max);
export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export const isHttps = (url) => typeof url === "string" && /^https:\/\/[^\s"'<>\\]+$/.test(url) && URL.canParse(url);
export const baseDomain = (key) => String(key).split("@")[0];
export const isOwn = (key) => baseDomain(key) === OWN_DOMAIN;

// Two secrets, compared by their hashes, so how long it takes says nothing about where they differ.
export async function sameSecret(a, b) {
  const [x, y] = [await sha256(String(a)), await sha256(String(b))];
  let diff = 0;
  for (let i = 0; i < x.length; i += 1) diff |= x.charCodeAt(i) ^ y.charCodeAt(i);
  return diff === 0;
}

export async function hmacHex(secret, bytes) {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", key, bytes));
}

// Something a person did wrong, or that has changed meanwhile. The text is shown to them.
// Shown on the page the person is on (manage.js). `field`: the box it is about. `reload`: the page is out of date.
export class Refused extends Error {
  constructor(message, status = 400, { field = "", reload = false } = {}) {
    super(message);
    this.status = status;
    this.more = { ...(field ? { field } : {}), ...(reload ? { reload } : {}) };
  }
}

// ---------------------------------------------------------------- the entries (manage/build_data.py) and the live site
let data = null;
export async function kbData(env) {
  if (!data) data = await (await env.ASSETS.fetch(new Request(`${env.ORIGIN}/data.json`))).json();
  return data;
}
export const forgetData = () => { data = null; };

export async function assetText(env, path) {
  const res = await env.ASSETS.fetch(new Request(`${env.ORIGIN}${path}`));
  if (!res.ok) throw new Error(`asset ${path}: ${res.status}`);
  return res.text();
}

// What the live site says, or null when it doesn't answer.
export async function siteJson(env, path) {
  try {
    const res = await env.SITE.fetch(`${env.SITE_ORIGIN}${path}`);
    return res.ok ? await res.json() : null;
  } catch (err) {
    console.error("site", path, err && err.message);
    return null;
  }
}

// The fingerprint the site would store for this reviewer: "email:<normalised>" or "github:<id>". Only the site has the secret.
export async function fingerprint(env, text) {
  let hash = "";
  try {
    const res = await env.FINGERPRINT.fetch("https://site.internal/fingerprint", { method: "POST", body: text });
    if (res.ok) hash = await res.text();
  } catch (err) {
    console.error("fingerprint", err && err.message);
  }
  if (!/^[0-9a-f]{64}$/.test(hash)) throw new Refused("The website didn't answer, so we can't check whose reviews are whose. Try again in a minute.", 503);
  return hash;
}

export async function setting(env, key, fallback = null) {
  const row = await env.DB.prepare("SELECT value FROM settings WHERE key = ?").bind(key).first();
  return row ? row.value : fallback;
}
export const saveSetting = (env, key, value) =>
  env.DB.prepare("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value").bind(key, String(value));

// A line in the history. With `op`, only if that decision went through.
export function logStatement(env, { person = null, item = null, kind, domain = "", action, reason = "", detail = {}, op = null, at = Date.now() }) {
  const values = [newId(), at, person, item, kind, domain, action, reason, JSON.stringify(detail)];
  const insert = "INSERT INTO decisions (id, at, person_id, item_id, kind, domain, action, reason, detail)";
  return op
    ? env.DB.prepare(`${insert} SELECT ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM work_items WHERE op = ?)`).bind(...values, op)
    : env.DB.prepare(`${insert} VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`).bind(...values);
}
