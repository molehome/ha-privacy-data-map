// privacydatamap.org: medals, search and the review form. Talks only to this site.
(() => {
  "use strict";

  const LABELS = { gold: "Gold", silver: "Silver", bronze: "Bronze", none: "Needs review", disputed: "Disputed" };
  const TITLES = {
    gold: "Confirmed by reviewers worth 5 or more points.",
    silver: "Confirmed by reviewers worth 2 to 4 points.",
    bronze: "Confirmed by one reviewer.",
    none: "No person has checked this entry yet.",
    disputed: "A reviewer found a statement the source doesn't support.",
  };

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
    spots.forEach((el) => {
      const m = (data.entries[el.dataset.medal] || {}).medal || "none";
      el.className = `medal medal-${m}`;
      el.textContent = LABELS[m];
      el.title = TITLES[m];
    });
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
      const mark = () => opened.add(a.href);
      a.addEventListener("click", mark);
      a.addEventListener("auxclick", mark);
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const answers = {};
      let firstMissing = null;
      form.querySelectorAll("[data-statement]").forEach((fs) => {
        const picked = fs.querySelector("input:checked");
        fs.classList.toggle("missing", !picked);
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
            comment: form.comment.value.trim(),
            email,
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

  medals();
  search();
  reviewForm();
})();
