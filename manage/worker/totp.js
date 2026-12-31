// Six-digit codes from an authenticator app such as 1Password: RFC 6238, SHA-1, 6 digits, 30 seconds, as every app expects.
import qrcode from "qrcode-generator";
import { b64url, hmacHex, unb64url } from "./util.js";

const enc = new TextEncoder();
const STEP_MS = 30000;
const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

export const newSecret = () => crypto.getRandomValues(new Uint8Array(20));

export function base32(bytes) {
  let [out, bits, value] = ["", 0, 0];
  for (const b of bytes) {
    value = ((value << 8) | b) & 0xffff;
    bits += 8;
    while (bits >= 5) { bits -= 5; out += ALPHABET[(value >>> bits) & 31]; }
  }
  return bits ? out + ALPHABET[(value << (5 - bits)) & 31] : out;
}

export async function codeAt(secret, step) {
  const key = await crypto.subtle.importKey("raw", secret, { name: "HMAC", hash: "SHA-1" }, false, ["sign"]);
  const counter = new DataView(new ArrayBuffer(8));
  counter.setBigUint64(0, BigInt(step));
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, counter.buffer));
  const at = mac[19] & 15;
  const n = ((mac[at] & 127) << 24) | (mac[at + 1] << 16) | (mac[at + 2] << 8) | mac[at + 3];
  return String(n % 1000000).padStart(6, "0");
}

// Which half-minute this code belongs to, or null. One before and one after are fine too: clocks differ. All three are always
// worked out, so the time taken says nothing.
export async function stepOf(secret, code, now) {
  const step = Math.floor(now / STEP_MS);
  let found = null;
  for (const s of [step - 1, step, step + 1]) {
    const right = await codeAt(secret, s);
    let diff = right.length ^ code.length;
    for (let i = 0; i < 6; i += 1) diff |= right.charCodeAt(i) ^ code.charCodeAt(i);
    if (diff === 0) found = s;
  }
  return found;
}

// The secrets are encrypted with a key that only the Worker has: the database alone, or a copy of it, can't make codes.
// Bound to the person, so that one person's secret can't be moved to another's row.
export const codesOn = (env) => typeof env.TOTP_KEY === "string" && env.TOTP_KEY.length >= 32;
async function boxKey(env) {
  if (!codesOn(env)) throw new Error("TOTP_KEY is missing or too short");
  const raw = await crypto.subtle.importKey("raw", enc.encode(env.TOTP_KEY), "HKDF", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt: new Uint8Array(32), info: enc.encode("pdm-manage totp v1") }, raw,
    { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}
export async function lock(env, person, secret) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const box = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: enc.encode(person) }, await boxKey(env), secret);
  return `${b64url(iv)}.${b64url(box)}`;
}
export async function unlock(env, person, text) {
  const [iv, box] = text.split(".").map(unb64url);
  return new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv, additionalData: enc.encode(person) }, await boxKey(env), box));
}

// The addresses and GitHub names people added, so that they can see their own. Bound to the person and the fingerprint.
const owner = (person, hash) => `identity:${person}:${hash}`;
export const lockShown = async (env, person, hash, text) => (codesOn(env) ? lock(env, owner(person, hash), enc.encode(text)) : null);
export async function readShown(env, person, { hash, shown }) {
  if (!shown || !codesOn(env)) return null;
  return unlock(env, owner(person, hash), shown).then((bytes) => new TextDecoder().decode(bytes), () => null);
}
// Added again: what was typed last is shown. COALESCE, so that one we could show never goes blank.
export const SAVE_SHOWN = "ON CONFLICT(person_id, hash) DO UPDATE SET shown = COALESCE(excluded.shown, person_identities.shown)";

// What an authenticator app reads, and the same as a picture. The picture is made here: no other service sees the secret.
export function setupLink(secret, name) {
  const label = encodeURIComponent(`Privacy Data Map:${name}`);
  return `otpauth://totp/${label}?secret=${base32(secret)}&issuer=${encodeURIComponent("Privacy Data Map")}&algorithm=SHA1&digits=6&period=30`;
}
export function picture(text) {
  const qr = qrcode(0, "M");
  qr.addData(text);
  qr.make();
  const n = qr.getModuleCount();
  let path = "";
  for (let y = 0; y < n; y += 1) for (let x = 0; x < n; x += 1) if (qr.isDark(y, x)) path += `M${x + 4} ${y + 4}h1v1h-1z`;
  return { size: n + 8, path };
}

// Eight digits for an email. What we keep needs the browser's flow cookie and our key: with the database alone, or the cookie
// as well, the code can't be found by trying all of them.
export function mailCode() {
  const n = new Uint32Array(1);
  do crypto.getRandomValues(n); while (n[0] >= 4200000000); // so that every number is as likely
  return String(n[0] % 100000000).padStart(8, "0");
}
export const mailHash = (env, flow, code) => hmacHex(env.TOTP_KEY, enc.encode(`emailed code v1:${flow}:${code}`));
export const digits = (value, n) => { const s = String(value ?? "").replace(/[\s-]/g, ""); return new RegExp(`^\\d{${n}}$`).test(s) ? s : null; };
