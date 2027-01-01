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
for (const b of document.querySelectorAll("button[data-suggest]")) {
  const label = b.textContent;
  const [says, box] = [document.getElementById(`why-${b.dataset.suggest}`), b.form.elements[{ reason: "reason", note: "text", reply: "reply" }[b.dataset.suggest]]];
  let last = "";
  b.addEventListener("click", async () => {
    b.disabled = true;
    b.textContent = "Claude is writing…";
    says.textContent = "This can take a minute.";
    try {
      const out = await post(`/items/${b.dataset.item}/suggest`, { what: b.dataset.suggest, ...(b.dataset.suggest === "reply" ? { reason: b.form.elements.reason.value } : {}) });
      // What someone typed stays. Only Claude's own last text is replaced.
      const typed = box.value.trim() && box.value !== last ? `${box.value.trim()}\n\n` : "";
      box.value = (typed + out.text).slice(0, box.maxLength);
      last = typed ? "" : box.value;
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

// A no needs its reason. Said here too, so that nothing typed is lost on the way to the server and back.
if (document.querySelector('[data-suggest="reply"]')) {
  const why = document.querySelector('textarea[name="reply"]');
  why.addEventListener("input", () => why.setCustomValidity(""));
  for (const no of document.querySelectorAll('button[value="reject"]')) no.addEventListener("click", (event) => {
    if (why.value.trim().length >= 15) return;
    event.preventDefault();
    why.setCustomValidity("Tell them why, in a sentence or two. Nobody gets a no without a reason.");
    why.reportValidity();
  });
  // Any other button doesn't need one.
  for (const other of why.form.querySelectorAll('button:not([value="reject"])')) other.addEventListener("click", () => why.setCustomValidity(""));
}

// The message that goes to GitHub, as it is typed.
document.querySelector('textarea[name="reply"]')?.addEventListener("input", (event) => {
  for (const el of document.querySelectorAll("[data-standard]")) {
    const [words, typed] = [el.dataset.standard, event.target.value.trim()];
    el.textContent = words.includes("{why}") ? words.replace("{why}", () => typed || "(what you write above)") : typed ? `${words}\n\n${typed}` : words;
  }
});

// On a phone the menu scrolls sideways: show where we are.
document.querySelector(".links [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });

// One press, one decision. The button's own value is sent before it is switched off.
for (const form of document.querySelectorAll("form[method=post]")) {
  form.addEventListener("submit", () => setTimeout(() => form.querySelectorAll("button").forEach((b) => { b.disabled = true; }), 0));
}
// Back from another page: the browser may show the page as it was left.
addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });
