// A browser, more or less: keeps cookies and sends the headers a page on our own site would.
import worker from "../worker/index.js";
import { ORIGIN } from "./fakes.mjs";

export async function call(env, path, { method = "GET", cookie = "", form, json, headers = {}, origin = ORIGIN, body } = {}) {
  const waiting = [];
  const h = { ...(cookie ? { cookie } : {}), ...(method === "POST" && origin ? { origin } : {}), ...headers };
  if (form) { h["content-type"] = "application/x-www-form-urlencoded"; body = new URLSearchParams(form).toString(); }
  if (json) { h["content-type"] = "application/json"; body = JSON.stringify(json); }
  const res = await worker.fetch(new Request(`${ORIGIN}${path}`, { method, headers: h, body }), env, { waitUntil: (p) => waiting.push(p) });
  await Promise.all(waiting);
  return res;
}
export const get = (env, who, path) => call(env, path, { cookie: who?.cookie });
export const post = (env, who, path, form = {}) => call(env, path, { method: "POST", cookie: who?.cookie, form });

export class Browser {
  constructor(env) { this.env = env; this.jar = {}; }
  async send(path, json, more = {}) {
    const res = await call(this.env, path, { method: "POST", json, cookie: Object.entries(this.jar).map(([k, v]) => `${k}=${v}`).join("; "), ...more });
    for (const c of res.headers.getSetCookie()) { const [k, v] = c.split(";")[0].split(/=(.*)/); this.jar[k] = v; }
    return { status: res.status, body: await res.json(), cookies: res.headers.getSetCookie() };
  }
  async register(key, extra) {
    const options = await this.send("/auth/register/options", extra);
    return options.status === 200 ? this.send("/auth/register/verify", key.create(options.body)) : options;
  }
  async signin(key) { return this.send("/auth/signin/verify", key.get((await this.send("/auth/signin/options", {})).body)); }
  get cookie() { return Object.entries(this.jar).map(([k, v]) => `${k}=${v}`).join("; "); }
}
