// Passkeys, and small comforts. Every page works without the rest.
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

// On a phone the menu scrolls sideways: show where we are.
document.querySelector(".links [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });

// One press, one decision. The button's own value is sent before it is switched off.
for (const form of document.querySelectorAll("form[method=post]")) {
  form.addEventListener("submit", () => setTimeout(() => form.querySelectorAll("button").forEach((b) => { b.disabled = true; }), 0));
}
// Back from another page: the browser may show the page as it was left.
addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });
