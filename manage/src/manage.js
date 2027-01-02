// Passkeys, codes, and small comforts. Every page works without the rest.
const problem = document.getElementById("problem");
const say = (text) => { if (problem) { problem.textContent = text; problem.hidden = false; problem.focus?.(); } };

async function post(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.error || "That didn’t work. Try again in a minute.");
  return out;
}

async function passkey(kind, extra = {}) {
  if (!window.PublicKeyCredential?.parseCreationOptionsFromJSON) throw new Error("This browser is too old for passkeys. Update it, or use another one.");
  const options = await post(`/auth/${kind}/options`, extra);
  const credential = kind === "signin"
    ? await navigator.credentials.get({ publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options) })
    : await navigator.credentials.create({ publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options) });
  return post(`/auth/${kind}/verify`, credential.toJSON());
}

async function run(button, kind, extra, next) {
  button.disabled = true;
  if (problem) problem.hidden = true;
  try {
    const done = await passkey(kind, extra);
    location.assign(next || done.next);
  } catch (err) {
    say(err.name === "NotAllowedError" ? "That was cancelled or took too long. Try again." : err.name === "InvalidStateError" ? "This device already has a passkey for you." : err.message);
    button.disabled = false;
  }
}

for (const button of document.querySelectorAll("[data-passkey]")) {
  button.addEventListener("click", () => run(button, button.dataset.passkey, button.dataset.invite ? { invite: button.dataset.invite } : {}, button.dataset.next));
}
const setup = document.getElementById("setup");
setup?.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(setup);
  run(setup.querySelector("button"), "register", { setup: form.get("setup"), name: form.get("name") });
});

// Codes. Each form is one step; the answer to one shows the next.
const show = (el, on = true) => { if (el) el.hidden = !on; };
async function step(form, path, body, then) {
  const press = form.querySelector("button") || form;
  press.disabled = true;
  if (problem) problem.hidden = true;
  try {
    await then(await post(path, body));
  } catch (err) {
    say(err.message);
    form.querySelector?.('[name="code"]')?.select();
  }
  press.disabled = false;
}
const values = (form) => Object.fromEntries(new FormData(form));
function secret({ key, picture }) {
  const [box, qr] = [document.querySelector("[data-secret]"), document.querySelector("[data-qr]")];
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${picture.size} ${picture.size}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "QR code for your authenticator app. The key below does the same.");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", picture.path);
  svg.append(path);
  qr.replaceChildren(svg);
  document.querySelector("[data-key]").value = key;
  show(box);
  box.querySelector("form input").focus();
}
for (const form of document.querySelectorAll("form[data-code]")) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const kind = form.dataset.code;
    if (kind === "start") step(form, "/auth/code/start", values(form), () => {
      show(form, false);
      const next = document.querySelector('[data-code="verify"]');
      show(next);
      next.querySelector("input").focus();
    });
    else step(form, { enrol: "/auth/totp/verify", address: "/auth/address/verify" }[kind] || `/auth/code/${kind}`, values(form), (done) => location.assign(form.dataset.next || done.next));
  });
}
document.querySelector("button[data-enrol]")?.addEventListener("click", (event) => {
  const b = event.currentTarget;
  step(b, "/auth/totp/start", { invite: b.dataset.invite }, (done) => { show(b, false); secret(done); });
});
document.querySelector("form[data-prove]")?.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  step(form, "/auth/address/start", values(form), () => {
    show(form, false);
    const next = document.querySelector('[data-code="address"]');
    show(next);
    next.querySelector("input").focus();
  });
});
document.querySelector("form[data-enrol-mail]")?.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  step(form, "/auth/totp/start", values(form), (done) => { show(form, false); secret(done); });
});

// Claude writes a reason or a note into the box above the button. Nothing is sent until the person does that.
const wrote = new Map(); // box: what Claude last put in it
for (const b of document.querySelectorAll("button[data-suggest]")) {
  const label = b.textContent;
  const says = document.getElementById(b.getAttribute("aria-describedby"));
  const box = b.form.elements[{ reason: "reason", note: "text", reply: "reply", thanks: "reply" }[b.dataset.suggest]];
  b.addEventListener("click", async () => {
    b.disabled = true;
    b.textContent = "Claude is writing…";
    says.textContent = "This can take a minute.";
    try {
      const out = await post(`/items/${b.dataset.item}/suggest`, { what: b.dataset.suggest, ...(b.dataset.suggest === "reply" ? { reason: b.form.elements.reason.value } : {}) });
      // What someone typed stays. Only Claude's own last text is replaced.
      const typed = box.value.trim() && box.value !== wrote.get(box) ? `${box.value.trim()}\n\n` : "";
      box.value = (typed + out.text).slice(0, box.maxLength);
      wrote.set(box, typed ? "" : box.value);
      box.dispatchEvent(new Event("input"));
      says.textContent = `${out.for ? `Written by Claude, for “${out.for}”.` : "Written by Claude."} Check it and change it before you use it.`;
      box.focus();
    } catch (err) {
      says.textContent = err.message;
    }
    b.textContent = label;
    b.disabled = false;
  });
}

for (const b of document.querySelectorAll("button[data-copy]")) b.addEventListener("click", async () => {
  const box = document.getElementById(b.dataset.copy);
  try {
    await navigator.clipboard.writeText(box.value);
    b.textContent = "Copied";
  } catch { box.select(); } // then the person copies it
});

// The message that goes to GitHub, as it is typed.
document.querySelector('textarea[name="reply"]')?.addEventListener("input", (event) => {
  for (const el of document.querySelectorAll("[data-standard]")) {
    const [words, typed] = [el.dataset.standard, event.target.value.trim()];
    el.textContent = words.includes("{why}") ? words.replace("{why}", () => typed || "(what you write above)") : typed ? `${words}\n\n${typed}` : words;
  }
});

// On a phone the menu scrolls sideways: show where we are.
document.querySelector(".links [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });

// Every form is sent from here, so that a refusal is shown on this page, beside what it is about, with everything typed still there.
// Without this script the browser sends the form itself, and the server answers with a page.
function clearRefusal(form) {
  for (const el of form.querySelectorAll(".refused")) {
    if (!el.dataset.hint) { el.remove(); continue; }
    el.textContent = el.dataset.was;
    el.classList.remove("refused");
    for (const a of ["id", "role"]) el.removeAttribute(a);
  }
  for (const el of form.querySelectorAll("[aria-invalid]")) { el.removeAttribute("aria-invalid"); el.removeAttribute("aria-describedby"); }
}
function showRefusal(form, button, { error, field, reload }) {
  clearRefusal(form);
  button?.closest("[popover]:popover-open")?.hidePopover();
  const named = field ? form.elements[field] : null;
  const box = named instanceof HTMLElement && named.type !== "hidden" ? named : null;
  // The line under the box changes, so nothing moves. Only a box without one gets a new line.
  const line = box && form.querySelector(`[data-hint="${field}"]`);
  const message = line || document.createElement("p");
  if (line) line.dataset.was = line.textContent;
  message.classList.add("refused");
  message.id = "refused";
  message.setAttribute("role", "alert");
  message.textContent = error;
  if (reload) {
    const again = document.createElement("button");
    again.type = "button";
    again.className = "btn plain";
    again.textContent = "Show the latest";
    again.addEventListener("click", () => location.reload());
    message.append(" ", again);
  }
  const place = box ? box.closest("label") || box : button?.closest(".btns") || button;
  if (!line) { if (place) place.after(message); else form.append(message); }
  for (let d = message.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
  if (box) {
    box.setAttribute("aria-invalid", "true");
    box.setAttribute("aria-describedby", message.id);
    box.addEventListener("input", () => clearRefusal(form), { once: true });
  } else message.tabIndex = -1;
  (box || message).focus({ preventScroll: true });
  (box?.closest("label") || message).scrollIntoView({ block: "nearest" });
}
// Without a reason there is nothing to confirm yet.
document.querySelector("button[data-sure]")?.addEventListener("click", (event) => {
  const b = event.currentTarget;
  if (b.form.elements.reason.value.trim().length >= 3) return clearRefusal(b.form);
  event.preventDefault();
  showRefusal(b.form, b, { error: "Nothing was decided yet. Say why first, in a few words.", field: "reason" });
});
function goOn(next) {
  const to = new URL(next, location.href);
  const same = to.pathname === location.pathname && to.search === location.search;
  location.assign(to);
  if (same) location.reload(); // only the # differs, so the browser would stay on the old page
}
for (const form of document.querySelectorAll("form[method=post]")) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (form.dataset.sending) return;
    form.dataset.sending = "1";
    clearRefusal(form);
    const button = event.submitter;
    const body = new URLSearchParams(new FormData(form));
    if (button?.name) body.append(button.name, button.value);
    // One press, one decision.
    const pressable = [...form.querySelectorAll("button")].filter((b) => !b.disabled);
    for (const b of pressable) b.disabled = true;
    let out = null;
    try {
      // Not form.action: a button with that name hides it.
      const res = await fetch(button?.getAttribute("formaction") || form.getAttribute("action"), { method: "POST", headers: { "x-in-place": "1" }, body });
      out = await res.json();
    } catch { /* answered below */ }
    if (out?.next) return goOn(out.next);
    for (const b of pressable) b.disabled = false;
    delete form.dataset.sending;
    showRefusal(form, button, out?.error ? out : { error: "We didn’t get an answer, so we can’t tell whether this was saved. Look at the latest before you try again.", reload: true });
  });
}
// Back from another page: the browser may show the page as it was left.
addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });
