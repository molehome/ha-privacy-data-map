// privacydatamap.org: medals, search and the review form. Talks only to this site.
(() => {
  "use strict";

  const LABELS = { gold: "Gold", silver: "Silver", bronze: "Bronze", none: "No medal yet", disputed: "Disputed" };
  const TITLES = {
    gold: "Checked by several people. Not a guarantee.",
    silver: "Checked by at least one person. Not a guarantee.",
    bronze: "Read twice by AI, with the differences settled. No person has checked it yet. Not a guarantee.",
    none: "We couldn't read this policy, or haven't read it twice.",
    disputed: "A reviewer found a statement the source doesn't support.",
  };

  // Bronze comes from AI alone.
  const BY_PEOPLE = new Set(["gold", "silver"]);
  const ORDER = ["gold", "silver", "bronze", "disputed", "none"];
  // The best medal among an integration's policies: each region's is reviewed by itself.
  function bestOf(entries, keys) {
    return keys.map((k) => entries[k] || { medal: "none" })
      .sort((a, b) => ORDER.indexOf(a.medal) - ORDER.indexOf(b.medal))[0];
  }

  // "AI checked", until a person has reviewed that policy with its current questions.
  function checkedBy(entries) {
    document.querySelectorAll("[data-checked]").forEach((el) => {
      const entry = entries[el.dataset.checked];
      if (!entry || (entry.medal !== "disputed" && !BY_PEOPLE.has(entry.medal))) return;
      const { says, day } = el.dataset;
      if (entry.medal === "disputed") el.textContent = `${says}. A reviewer disputes part of it.`;
      else if (entry.carried) el.textContent = `${says}. No person has reviewed the new questions yet.`;
      else el.textContent = `Reviewed by ${entry.reviewers === 1 ? "one person" : `${entry.reviewers} people`}. Last checked ${day}.`;
    });
  }

  // The top 20 as houses, coloured in once reviewed, and what to review next.
  function street(entries) {
    const list = document.querySelector("[data-street]");
    if (!list) return;
    const houses = [...list.querySelectorAll("[data-house]")];
    let done = 0;
    houses.forEach((el) => {
      const { medal } = bestOf(entries, el.dataset.house.split(" "));
      const reviewed = BY_PEOPLE.has(medal);
      if (reviewed) done += 1;
      el.classList.toggle("reviewed", reviewed);
      el.querySelector("[data-house-state]").textContent = reviewed ? `: reviewed, ${LABELS[medal]}` : medal === "disputed" ? ": disputed" : ": not yet reviewed by a person";
    });
    document.querySelector("[data-top-says]").textContent = done
      ? `${done} of the top ${houses.length} ${done === 1 ? "has" : "have"} been checked by a person.`
      : `None of the top ${houses.length} has been checked by a person yet.`;
    document.querySelector("[data-top-key]").hidden = false;

    const next = document.querySelector("[data-next-up]");
    const region = guessRegion().toLowerCase();
    const items = [...document.querySelectorAll(".kb-register tbody tr")]
      .map((row) => ({ row, keys: row.querySelector("[data-medal]").dataset.medal.split(" ") }))
      .filter(({ keys }) => ["bronze", "none"].includes(bestOf(entries, keys).medal))
      .slice(0, Number(next.dataset.count))
      .map(({ row, keys }) => {
        const { domain, name } = row.dataset;
        const own = keys.includes(`${domain}@${region}`) ? `${region}/` : "";
        const li = document.createElement("li");
        const a = Object.assign(document.createElement("a"), { href: `/review/${domain}/${own}`, textContent: name });
        a.setAttribute("aria-label", `Review ${name}`);
        const n = row.querySelector(".used").textContent;
        li.append(a, " ", Object.assign(document.createElement("span"), { className: "fine", textContent: n }));
        return li;
      });
    if (items.length) next.replaceChildren(...items);
    else next.closest(".next-up").hidden = true;
  }

  async function medals() {
    const spots = document.querySelectorAll("[data-medal]");
    const tally = document.querySelector("[data-tally]");
    if (!spots.length && !tally) return;
    let data;
    try {
      const res = await fetch("/api/medals", { headers: { accept: "application/json" } });
      if (!res.ok) return;
      data = await res.json();
    } catch {
      return;
    }
    const { entries } = data;
    spots.forEach((el) => {
      const keys = el.dataset.medal.split(" ");
      const best = bestOf(entries, keys);
      const m = best.medal;
      el.className = `medal medal-${m}`;
      el.textContent = LABELS[m];
      el.title = TITLES[m];
      const earned = keys.filter((k) => (entries[k] || {}).medal === m).length;
      const notes = [];
      if (keys.length > 1 && earned && earned < keys.length) notes.push(`${earned} of ${keys.length} regions`);
      if (best.carried) notes.push("Reviewed before the new questions");
      notes.forEach((text) => el.insertAdjacentElement("afterend",
        Object.assign(document.createElement("span"), { className: "medal-extra", textContent: text })));
    });
    checkedBy(entries);
    street(entries);
    if (tally) {
      const counts = { gold: 0, silver: 0, bronze: 0, none: 0, disputed: 0 };
      Object.values(data.entries).forEach((e) => { counts[e.medal] = (counts[e.medal] || 0) + 1; });
      counts.none += counts.disputed;
      tally.querySelectorAll("[data-count]").forEach((el) => { el.textContent = counts[el.dataset.count] || 0; });
    }
  }

  function search() {
    const input = document.querySelector("[data-filter]");
    if (!input) return;
    const rows = [...document.querySelectorAll(".register tbody tr")];
    const empty = document.querySelector("[data-empty]");
    input.addEventListener("input", () => {
      const q = input.value.trim().toLowerCase();
      let shown = 0;
      rows.forEach((r) => {
        const hit = !q || r.dataset.search.includes(q);
        r.hidden = !hit;
        if (hit) shown += 1;
      });
      if (empty) empty.hidden = shown > 0;
    });
  }

  // Most used first, as the page is built, or A to Z.
  function sort() {
    const box = document.querySelector("[data-sort]");
    if (!box) return;
    const body = document.querySelector(".kb-register tbody");
    const used = [...body.rows];
    const named = [...used].sort((a, b) => a.dataset.name.localeCompare(b.dataset.name, "en", { sensitivity: "base" }));
    const apply = () => body.append(...(box.querySelector("input:checked").value === "name" ? named : used));
    box.hidden = false;
    apply(); // a browser may restore the choice when going back
    box.addEventListener("change", apply);
  }

  function reviewForm() {
    const form = document.querySelector("[data-review]");
    if (!form) return;
    const msg = form.querySelector("[data-msg]");
    const button = form.querySelector("button[type=submit]");
    const say = (text, error = false) => { msg.textContent = text; msg.classList.toggle("error", error); };
    // Effort signals sent with the review: time on the form and how many sources were opened.
    const started = Date.now();
    const opened = new Set();
    form.querySelectorAll("a.src").forEach((a) => {
      const mark = () => opened.add(a.href.split("#")[0]); // links to one page differ only in where they open
      a.addEventListener("click", mark);
      a.addEventListener("auxclick", mark);
    });

    // A dispute asks for the policy's own words. What was typed is kept if the answer changes back.
    form.querySelectorAll("[data-statement]").forEach((fs) => {
      const box = fs.querySelector(".quote");
      fs.addEventListener("change", (event) => {
        if (event.target.type !== "radio") return;
        const ask = box.getAttribute(`data-ask-${event.target.value}`);
        box.hidden = !ask;
        if (ask) box.querySelector("span").textContent = ask;
      });
    });

    // Say how much room is left, but only once it is getting short.
    const left = form.querySelector("[data-left]");
    form.comment.addEventListener("input", () => {
      const room = form.comment.maxLength - form.comment.value.length;
      left.textContent = room <= 500 ? `${room} characters left` : "";
    });

    // How far along, and a way to the first one still open.
    const checks = [...form.querySelectorAll("[data-statement]")];
    const open = () => checks.filter((fs) => !fs.querySelector("input:checked"));
    const bar = form.querySelector("[data-progress]");
    const next = bar.querySelector("[data-next]");
    const count = () => {
      const left = open().length;
      bar.querySelector("[data-progress-text]").textContent = left ? `${checks.length - left} of ${checks.length} answered` : `All ${checks.length} answered`;
      next.hidden = !left;
    };
    bar.hidden = !checks.length;
    count();
    form.addEventListener("change", (event) => {
      if (event.target.type !== "radio") return;
      event.target.closest("[data-statement]").classList.remove("missing");
      count();
    });
    next.addEventListener("click", () => {
      const fs = open()[0];
      if (!fs) return;
      fs.scrollIntoView({ block: "start" });
      fs.querySelector("input").focus({ preventScroll: true });
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const answers = {};
      const quotes = {};
      let firstMissing = null;
      form.querySelectorAll("[data-statement]").forEach((fs) => {
        const picked = fs.querySelector("input:checked");
        fs.classList.toggle("missing", !picked);
        const box = fs.querySelector(".quote");
        const text = box.hidden ? "" : box.querySelector("textarea").value.trim();
        if (text) quotes[fs.dataset.statement] = text;
        if (picked) answers[fs.dataset.statement] = picked.value;
        else if (!firstMissing) firstMissing = fs;
      });
      if (firstMissing) {
        say("Answer every statement before sending. The first one missing is highlighted.", true);
        firstMissing.querySelector("input").focus();
        return;
      }
      const email = form.email.value.trim();
      if (!form.email.checkValidity() || !email) {
        say("Enter the email address we should send the confirmation link to.", true);
        form.email.focus();
        return;
      }
      if (!form.not_author.checked) {
        say("Tick the box to say you didn't write this entry or the policy it describes.", true);
        form.not_author.focus();
        return;
      }
      const token = form.querySelector("[name='cf-turnstile-response']");
      if (!token || !token.value) {
        say("Wait for the bot check to finish, then send again.", true);
        return;
      }
      button.disabled = true;
      say("Sending…");
      try {
        const res = await fetch("/api/reviews", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            domain: form.dataset.domain,
            hash: form.dataset.hash,
            answers,
            quotes,
            comment: form.comment.value.trim(),
            email,
            not_author: form.not_author.checked,
            turnstile: token.value,
            elapsed_ms: Date.now() - started,
            opened: opened.size,
          }),
        });
        const body = await res.json().catch(() => ({}));
        if (res.ok) {
          window.location.assign("/review/sent/");
          return;
        }
        say(body.error || "The review couldn't be sent. Try again in a minute.", true);
      } catch {
        say("The review couldn't be sent. Check your connection and try again.", true);
      }
      button.disabled = false;
      if (window.turnstile) window.turnstile.reset();
    });
  }

  // Our own entry: disputes about it that were turned down, and why.
  async function ownDecisions() {
    const section = document.querySelector("[data-own-decisions]");
    if (!section) return;
    const list = section.querySelector("[data-list]");
    const labels = JSON.parse(section.dataset.labels);
    const note = (text) => list.replaceChildren(Object.assign(document.createElement("p"), { className: "fine", textContent: text }));
    let data;
    try {
      const res = await fetch("/api/own-decisions", { headers: { accept: "application/json" } });
      if (!res.ok) throw new Error(String(res.status));
      data = await res.json();
    } catch {
      note("The list couldn't be loaded. Try again later.");
      return;
    }
    if (!data.decisions.length) {
      note("None so far.");
      return;
    }
    const ul = Object.assign(document.createElement("ul"), { className: "notes" });
    data.decisions.forEach((d) => {
      const what = [...new Set(d.statements.map((id) => labels[id] || labels[id.split(".")[0]] || id))].join(", ");
      const day = new Date(d.day).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
      const li = document.createElement("li");
      li.append(Object.assign(document.createElement("strong"), { textContent: `${day}: ${what}.` }), ` ${d.reason}`);
      ul.append(li);
    });
    list.replaceChildren(ul);
  }

  // Request an integration: suggestions from Home Assistant's own lists, then one POST.
  async function requestForm() {
    const form = document.querySelector("[data-request]");
    const listEl = document.querySelector("[data-requests]");
    if (!form && !listEl) return;
    let known = {};
    try {
      known = await (await fetch("/data/integrations.json")).json();
    } catch {
      known = {};
    }
    const byName = new Map();
    Object.entries(known).forEach(([domain, [name]]) => {
      byName.set(name.toLowerCase(), domain);
      byName.set(domain, domain);
    });

    async function showList() {
      if (!listEl) return;
      let data;
      try {
        const res = await fetch("/api/requests", { headers: { accept: "application/json" } });
        if (!res.ok) throw new Error(String(res.status));
        data = await res.json();
      } catch {
        listEl.replaceChildren(Object.assign(document.createElement("p"), { className: "fine", textContent: "The list couldn't be loaded. Try again later." }));
        return;
      }
      if (!data.requests.length) {
        listEl.replaceChildren(Object.assign(document.createElement("p"), { className: "fine", textContent: "No requests yet. Be the first." }));
        return;
      }
      const table = document.createElement("table");
      table.className = "register requests";
      table.innerHTML = '<thead><tr><th scope="col">Integration</th><th scope="col">Type</th><th scope="col">Requests</th><th scope="col">Last asked</th></tr></thead>';
      const tbody = document.createElement("tbody");
      data.requests.forEach((r) => {
        const tr = document.createElement("tr");
        const th = document.createElement("th");
        th.scope = "row";
        th.textContent = r.name;
        const dom = document.createElement("span");
        dom.className = "dom";
        dom.textContent = r.domain;
        th.append(dom);
        const cells = [r.kind === "core" ? "Built-in" : "Custom", String(r.count), r.last].map((t) => {
          const td = document.createElement("td");
          td.textContent = t;
          return td;
        });
        tr.append(th, ...cells);
        tbody.append(tr);
      });
      table.append(tbody);
      listEl.replaceChildren(table);
    }

    if (form) {
      const input = form.integration;
      const datalist = document.getElementById("integration-list");
      const frag = document.createDocumentFragment();
      Object.entries(known).forEach(([domain, [name]]) => {
        const opt = document.createElement("option");
        opt.value = name === domain ? domain : `${name} (${domain})`;
        frag.append(opt);
      });
      datalist.append(frag);
      const msg = form.querySelector("[data-msg]");
      const button = form.querySelector("button[type=submit]");
      const say = (text, error = false) => { msg.textContent = text; msg.classList.toggle("error", error); };
      const resolve = (value) => {
        const v = value.trim();
        const m = v.match(/\(([a-z0-9_]{1,64})\)$/);
        if (m && known[m[1]]) return m[1];
        return byName.get(v.toLowerCase()) || null;
      };
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const domain = resolve(input.value);
        if (!domain) {
          say("Pick the integration from the list as you type.", true);
          input.focus();
          return;
        }
        const token = form.querySelector("[name='cf-turnstile-response']");
        if (!token || !token.value) {
          say("Wait for the bot check to finish, then send again.", true);
          return;
        }
        button.disabled = true;
        say("Sending…");
        try {
          const res = await fetch("/api/requests", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ domain, turnstile: token.value }),
          });
          const body = await res.json().catch(() => ({}));
          if (res.ok) {
            const times = body.count === 1 ? "once" : `${body.count} times`;
            say(body.status === "already"
              ? `Your network already asked for ${body.name}. It has been requested ${times}.`
              : `Thanks. ${body.name} has now been requested ${times}.`);
            input.value = "";
            showList();
          } else if (res.status === 409 && body.url) {
            say(body.error, true);
            const a = Object.assign(document.createElement("a"), { href: body.url, textContent: " See its entry." });
            msg.append(a);
          } else {
            say(body.error || "The request couldn't be sent. Try again in a minute.", true);
          }
        } catch {
          say("The request couldn't be sent. Check your connection and try again.", true);
        }
        button.disabled = false;
        if (window.turnstile) window.turnstile.reset();
      });
    }
    showList();
  }

  // Send the link to a privacy policy for an integration on /no-policy/.
  function policyForm() {
    const form = document.querySelector("[data-policy]");
    if (!form) return;
    // Preselect the integration when arriving from its entry page (?domain=…).
    const wanted = new URLSearchParams(window.location.search).get("domain");
    if (wanted && [...form.domain.options].some((o) => o.value === wanted)) form.domain.value = wanted;
    const msg = form.querySelector("[data-msg]");
    const button = form.querySelector("button[type=submit]");
    const say = (text, error = false) => { msg.textContent = text; msg.classList.toggle("error", error); };
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!form.domain.value) { say("Choose the integration.", true); form.domain.focus(); return; }
      if (!form.url.value.trim().startsWith("https://")) { say("Enter the full https:// link.", true); form.url.focus(); return; }
      const token = form.querySelector("[name='cf-turnstile-response']");
      if (!token || !token.value) { say("Wait for the bot check to finish, then send again.", true); return; }
      button.disabled = true;
      say("Sending…");
      try {
        const res = await fetch("/api/policy-submissions", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ domain: form.domain.value, url: form.url.value.trim(), turnstile: token.value }),
        });
        const body = await res.json().catch(() => ({}));
        if (res.ok) {
          say(body.status === "already"
            ? "We already have that link. Thank you."
            : "Thank you. We'll read the policy, write the entry and update this list.");
          form.url.value = "";
        } else {
          say(body.error || "That couldn't be sent. Try again in a minute.", true);
        }
      } catch {
        say("That couldn't be sent. Check your connection and try again.", true);
      }
      button.disabled = false;
      if (window.turnstile) window.turnstile.reset();
    });
  }

  // Which region's policy to show. Guessed in the browser from the time zone (nothing is
  // sent anywhere); the visitor can change it, and the choice is remembered on this device.
  const EEA = new Set("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE IS LI NO".split(" "));
  const NAMES = { EU: "the EU/EEA", GB: "the UK", US: "the US", CA: "Canada", AU: "Australia", global: "worldwide" };
  function guessRegion() {
    try {
      const saved = localStorage.getItem("pdm-region");
      if (saved) return saved;
    } catch { /* storage unavailable */ }
    const tz = (Intl.DateTimeFormat().resolvedOptions().timeZone || "");
    if (tz === "Europe/London" || tz === "Europe/Belfast") return "GB";
    if (/^Australia\//.test(tz)) return "AU";
    if (/^America\/(Toronto|Vancouver|Edmonton|Winnipeg|Halifax|St_Johns|Regina|Montreal)/.test(tz)) return "CA";
    if (/^(America|US|Pacific\/Honolulu)/.test(tz)) return "US";
    const lang = (navigator.language || "").split("-")[1];
    if (lang && EEA.has(lang.toUpperCase())) return "EU";
    if (/^(Europe|Atlantic\/(Reykjavik|Canary|Madeira|Azores))/.test(tz)) return "EU";
    return "other";
  }
  function regions() {
    const entry = document.querySelector("[data-entry]");
    if (!entry) return;
    const views = [...entry.querySelectorAll("[data-view]")];
    const bar = entry.querySelector("[data-region-bar]");
    const pick = entry.querySelector("[data-region-pick]");
    const missing = entry.querySelector("[data-region-missing]");
    const shownLabel = entry.querySelector("[data-region-shown]");
    const tabs = [...entry.querySelectorAll("[data-tab]")];
    const show = (key) => {
      views.forEach((v) => { v.hidden = v.dataset.view !== key; });
      tabs.forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === key)));
    };
    const apply = (region) => {
      const match = views.find((v) => v.dataset.regions.split(" ").includes(region))
        || views.find((v) => v.dataset.regions.split(" ").includes("global"));
      const chosen = match || views[0];
      show(chosen.dataset.view);
      missing.hidden = Boolean(match);
      if (!match) shownLabel.textContent = chosen.dataset.regions.split(" ").map((r) => NAMES[r] || r).join(", ");
    };
    bar.hidden = false;
    const start = guessRegion();
    pick.value = start;
    apply(start);
    pick.addEventListener("change", () => {
      try { localStorage.setItem("pdm-region", pick.value); } catch { /* storage unavailable */ }
      apply(pick.value);
    });
    tabs.forEach((t) => t.addEventListener("click", () => show(t.dataset.tab)));
  }

  medals();
  regions();
  search();
  sort();
  reviewForm();
  ownDecisions();
  requestForm();
  policyForm();
})();
