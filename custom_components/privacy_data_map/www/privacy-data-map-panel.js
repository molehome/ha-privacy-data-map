// Privacy Data Map sidebar panel.
// Plain web component: no external libraries and no network requests other
// than Home Assistant's own websocket connection.

const CONNECTION_LABELS = {
  cloud: "Cloud",
  local: "Local",
  internal: "Internal",
  unknown: "Unknown",
};

const WHERE = {
  home: "your network",
  own: "your own domain",
  internet: "internet",
  code: "internet, from its code",
};

const EVIDENCE_LABELS = {
  declared: "Declared",
  setup: "From your setup",
  observed: "Observed",
  likely: "Likely",
  told: "You said",
  unknown: "Unknown",
};

const EVIDENCE_HELP = {
  declared: "The integration's own manifest says how it connects. Nothing has watched your network.",
  setup: "Your configuration decides this, for example the cloud API is selected or sharing is turned on.",
  observed: "Your DNS server saw Home Assistant look up an address this integration is known to use. It shows the address was asked for, not what was sent.",
  likely: "Worked out from the addresses in its setup or its code. Nothing proves it goes there. If it is wrong, you can say so.",
  told: "We couldn't be sure where it goes, so this is your own answer. It is kept until you undo it, or it gets a new address.",
  unknown: "The integration does not say how it connects.",
};

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function clip(text, max) {
  const t = String(text ?? "");
  return t.length > max ? `${t.slice(0, max - 1).trimEnd()}…` : t;
}

// Just what our own translated texts use: paragraphs, lists, code, bold and links.
function simpleMarkdown(text) {
  const inline = (t) =>
    esc(t)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\[([^\]]+)\]\((https:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return text
    .split("```")
    .map((part, i) =>
      i % 2
        ? `<pre class="sent">${esc(part.trim())}</pre>`
        : part
            .split(/\n{2,}/)
            .filter((block) => block.trim())
            .map((block) =>
              block.startsWith("- ")
                ? `<ul>${block.split(/\n?^- /m).filter(Boolean).map((item) => `<li>${inline(item)}</li>`).join("")}</ul>`
                : `<p>${inline(block)}</p>`
            )
            .join("")
    )
    .join("");
}

const MEDAL_LABELS = { gold: "★ Gold", silver: "★ Silver", bronze: "★ Bronze", disputed: "Disputed" };

function medalLabel(kb) {
  return MEDAL_LABELS[kb.medal] || "No medal yet";
}

// The medal pill doubles as the link to review the entry on privacydatamap.org.
function medalPill(cls, label, title, url) {
  if (!url) return `<span class="pill ${cls}" title="${esc(title)}">${esc(label)}</span>`;
  const plain = label.replace(/^★\s*/, "");
  return `<a class="pill ${cls} pill-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer"
    title="${esc(`${title} Review this entry on privacydatamap.org.`)}"
    aria-label="${esc(`${plain}. Review this entry on privacydatamap.org`)}">${esc(label)}</a>`;
}

function kbBadge(kb) {
  const asOf = kb.medal_as_of
    ? ` Medals as of ${kb.medal_as_of}${kb.medal_source === "live" ? " (live update)" : " (from this release)"}.`
    : "";
  const badges = [];
  if (kb.medal && MEDAL_LABELS[kb.medal]) {
    const title = kb.medal === "disputed"
      ? `A reviewer found a statement the source doesn't support.${asOf}`
      : kb.medal === "bronze"
        ? "Read twice by AI, with the differences settled. No person has checked it yet. Not a guarantee."
        : `Checked by people against the sources. Not a guarantee.${asOf}`;
    badges.push(medalPill(`medal-${esc(kb.medal)}`, MEDAL_LABELS[kb.medal], title, kb.review_url));
  } else {
    badges.push(medalPill("kb-draft", "No medal yet",
      "The policy couldn't be read, or hasn't been read twice.", kb.review_url));
  }
  if (kb.status === "incomplete") badges.push(`<span class="pill kb-warn">Incomplete</span>`);
  if (kb.overdue) badges.push(`<span class="pill kb-warn">Check overdue</span>`);
  if (kb.region && !kb.region.covered) {
    badges.push(`<span class="pill kb-warn" title="${esc(regionNote(kb))}">Not your region</span>`);
  }
  return badges.join(" ");
}

// Which region's policy is shown, from the country set in Home Assistant's
// general settings (worked out locally; nothing is looked up online).
function regionNote(kb) {
  const r = kb.region;
  if (!r) return "";
  if (r.covered) return `Policy for ${r.shown_label}`;
  const why = r.user_region
    ? "The knowledge base doesn't have this vendor's policy for your region yet"
    : r.country_set
      ? "The knowledge base holds regional policies for the EU/EEA, the UK, the US, Canada and Australia, not yet for your country"
      : "Set your country in Settings → System → General to see your region's policy";
  return `${why}. Showing the policy for ${r.shown_label}.`;
}

function kbCell(kb) {
  const controller = (kb.controllers || [])[0];
  const where = kb.regions ? clip(kb.regions.statement, 140) : "Region not stated";
  const link = kb.policy && kb.policy.url
    ? ` · <a href="${esc(kb.policy.url)}" target="_blank" rel="noopener noreferrer">Policy</a>`
    : "";
  // The pill goes there too, but doesn't look like a link.
  const review = kb.review_url
    ? ` · <a href="${esc(kb.review_url)}" target="_blank" rel="noopener noreferrer"
      aria-label="${esc(`Review the entry for ${kb.vendor} on privacydatamap.org`)}">Review this</a>`
    : "";
  return `<div class="name">${esc(kb.vendor)}</div>
    ${controller ? `<div class="small">${esc(clip(controller.name, 80))}${
      controller.country && controller.country !== "Not stated" ? ` (${esc(controller.country)})` : ""
    }</div>` : ""}
    <div class="small">${esc(where)}</div>
    ${kb.region ? `<div class="small muted">${esc(regionNote(kb))}</div>` : ""}
    <div class="small">${kbBadge(kb)} <span class="muted">Checked ${esc(kb.last_checked)}</span>${link}${review}</div>
    ${kb.own ? `<div class="small"><strong>This is us:</strong> we wrote both the policy and this summary, so please check it.</div>` : ""}`;
}

// The fixed questions shown here, in the words of kb/_questions.yaml (a test compares them).
const QUESTIONS = [
  ["Selling and advertising", [
    ["sold", "Is your data sold?"],
    ["advertising", "Is it used or shared for marketing or advertising, and can you opt out?"],
  ]],
  ["AI", [
    ["ai_training", "Is your data used to train AI models?"],
    ["ai_processing", "Is AI used to process your data?"],
    ["ai_companies", "Is your data sent to an outside AI company?"],
    ["ai_opt_out", "Can you refuse or opt out of AI use?"],
    ["automated_decisions", "Are automated decisions made about you?"],
  ]],
  ["Your rights", [
    ["access", "Can you see or get a copy of your data?"],
    ["correction", "Can you correct it?"],
    ["deletion", "Can you delete it?"],
    ["object_or_limit", "Can you object to or limit its use?"],
    ["withdraw_consent", "Can you withdraw consent?"],
    ["complain", "Can you complain to a regulator?"],
    ["requests", "How do you make a request?"],
  ]],
];

const ANSWER_LABELS = {
  yes: "Yes",
  no: "No",
  some: "Only in some cases",
  not_checked: "Couldn't check",
  not_applicable: "Doesn't apply",
};

// What the policy for this home's region says about selling, AI and rights.
function kbAnswers(kb) {
  const said = kb.answers || {};
  const line = ([id, question]) => {
    const a = said[id];
    if (!a) return "";
    const label = ANSWER_LABELS[a.answer];
    const text = `${label ? `<strong>${label}.</strong> ` : ""}${esc(a.statement)}`;
    const source = a.source
      ? ` <a href="${esc(a.source)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(`Source: ${question}`)}">Source</a>`
      : "";
    return `<div><dt>${esc(question)}</dt><dd>${text}${source}</dd></div>`;
  };
  const group = ([title, questions]) => {
    const waiting = questions.filter(([id]) => !said[id]);
    const rest = waiting.length === questions.length ? "" : waiting.map(([, q]) => esc(q)).join(" ");
    return `<section><h3>${title}</h3><dl>${questions.map(line).join("")}${
      waiting.length ? `<div class="muted"><dt>Not yet asked</dt>${rest ? `<dd>${rest}</dd>` : ""}</div>` : ""
    }</dl></section>`;
  };
  return `<div class="answers">${QUESTIONS.map(group).join("")}</div>
    <p class="small muted">${kb.region ? `${esc(regionNote(kb)).replace(/\.$/, "")}. ` : ""}“Not stated” means the policy doesn't say. It doesn't mean you lack the right: the law where you live may give it to you anyway.${
      kb.entry_url ? ` <a href="${esc(kb.entry_url)}" target="_blank" rel="noopener noreferrer">See the whole entry</a>` : ""
    }</p>`;
}

function kbText(kb) {
  if (!kb) return "-";
  const controller = (kb.controllers || [])[0];
  const parts = [kb.vendor];
  if (controller) parts.push(controller.name);
  parts.push(kb.regions ? kb.regions.statement : "Region not stated");
  parts.push(medalLabel(kb).replace("★ ", ""));
  if (kb.region) parts.push(regionNote(kb));
  if (kb.policy && kb.policy.url) parts.push(kb.policy.url);
  return parts.join(" · ").replace(/\|/g, "/");
}

function fmtDate(iso) {
  if (!iso) return "never";
  try {
    return new Date(iso).toLocaleString(undefined, {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch (e) {
    return iso;
  }
}

class PrivacyDataMapPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
    this.shadowRoot.addEventListener("input", (ev) => this._onField(ev));
    this.shadowRoot.addEventListener("change", (ev) => this._onField(ev));
    this._data = null;
    this._error = null;
    this._busy = false;
    this._tab = "record";
    this._filter = "all";
    this._open = new Set();
    this._loaded = false;
  }

  // While DNS lookups are being read, look again until the read is done.
  _pollDns() {
    clearTimeout(this._dnsTimer);
    const dns = this._data && this._data.dns;
    if (this.isConnected && dns && (dns.status.reading || !dns.status.last_read)) {
      this._dnsTimer = setTimeout(() => this._fetch("report", true), 15000);
    }
  }

  disconnectedCallback() {
    clearTimeout(this._dnsTimer);
    this._loaded = false;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (this._menu) {
      this._menu.hass = hass;
    }
    if (first) {
      this._fetch("report");
    }
  }

  get hass() {
    return this._hass;
  }

  set narrow(value) {
    this._narrow = value;
    if (this._menu) this._menu.narrow = value;
  }

  connectedCallback() {
    if (!this._loaded) {
      this._loaded = true;
      this._render();
    }
  }

  async _fetch(command, quiet = false, extra = {}) {
    if (!this._hass) return;
    this._busy = !quiet;
    if (!quiet) this._render();
    try {
      this._data = await this._hass.connection.sendMessagePromise({
        type: `privacy_data_map/${command}`,
        ...extra,
      });
      this._error = null;
    } catch (err) {
      this._error = (err && err.message) || "Could not load the report.";
    }
    this._busy = false;
    this._render();
    this._pollDns();
  }

  _onClick(ev) {
    const el = ev.target.closest("[data-action]");
    if (!el) return;
    const action = el.dataset.action;
    if (action === "rescan") this._fetch("rescan");
    else if (action === "ack") this._fetch("acknowledge");
    else if (action === "automations-review") this._fetch("automations_review");
    else if (action === "automations-clear") this._fetch("automations_clear");
    else if (action === "more-info") {
      this.dispatchEvent(
        new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: el.dataset.value } })
      );
    } else if (action === "download") this._download();
    else if (action === "download-sent") this._save("privacy-data-map-sent.json", "application/json", JSON.stringify(this._data.sharing.log, null, 2));
    else if (action === "tab") {
      this._tab = el.dataset.value;
      this._render();
    } else if (action === "filter") {
      this._filter = el.dataset.value;
      this._render();
    } else if (action === "choice") {
      this._fetch("dns_choice", false, { key: el.dataset.value, choice: el.dataset.choice });
    } else if (action === "go") {
      // Inside Home Assistant, without loading the page again.
      history.pushState(null, "", el.dataset.value);
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
    } else if (action === "accept" || action === "unaccept") {
      this._fetch("exposure_accept", false, { key: el.dataset.value, accepted: action === "accept" });
    } else if (action === "answer") {
      this._fetch("connection_answer", false, { domain: el.dataset.value, choice: el.dataset.choice });
    } else if (action === "show-unknown") {
      this._tab = "record";
      this._filter = "unknown";
      this._render();
      const record = this.shadowRoot.querySelector(".record");
      if (record) record.scrollIntoView({ block: "start" });
    } else if (action === "share-ask") {
      this._askToShare(el.dataset.value);
    } else if (action === "share-on" || action === "share-off") {
      const on = action === "share-on";
      if (on && el.dataset.value === "live_medals" && !this._checkedDays()) return;
      this._consent = null;
      if (el.dataset.value === "live_medals") {
        const days = on ? this._checkedDays() : Number(this._data.report.live_medals.days);
        if (days) this._saveMedals(on, days);
      }
      else this._fetch("sharing_set", false, { on });
    } else if (action === "medal-days") {
      const days = this._checkedDays();
      if (days) this._saveMedals(true, days);
    } else if (action === "share-cancel") {
      this._consent = null;
      this._render();
    } else if (action === "close-needs-review") {
      this._fetch("needs_review_close");
    } else if (action === "close-summary") {
      this._fetch("dns_close_summary");
    } else if (action === "toggle") {
      const key = el.dataset.value;
      if (this._open.has(key)) this._open.delete(key);
      else this._open.add(key);
      this._render();
      // Drawn again, so give the keyboard its place back.
      const again = [...this.shadowRoot.querySelectorAll('[data-action="toggle"]')].find((b) => b.dataset.value === key);
      if (again) again.focus({ preventScroll: true });
    }
  }

  _download() {
    const report = this._data && this._data.report;
    if (!report) return;
    this._save(`privacy-data-map-${report.scanned_at.slice(0, 10)}.md`, "text/markdown", buildMarkdown(report));
  }

  _save(name, type, text) {
    const url = URL.createObjectURL(new Blob([text], { type }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  _render() {
    if (!this.shadowRoot) return;
    const data = this._data;
    const report = data && data.report;
    let body;
    if (this._error) {
      body = `<div class="card error">${esc(this._error)}</div>`;
    } else if (!report) {
      body = `<div class="card muted">${
        this._busy
          ? "Scanning your setup…"
          : "The first scan runs once Home Assistant has finished starting."
      }</div>`;
    } else {
      body = [
        this._renderPending(data.baseline),
        this._renderAutomationAlerts(data.automations),
        this._renderSummary(report),
        this._renderTabs(),
        this._tab === "record"
          ? this._renderRecord(report)
          : this._tab === "dns" && data.dns
          ? this._renderDns(data.dns)
          : this._tab === "automations"
          ? this._renderAutomations(data.automations)
          : this._tab === "sharing" && data.sharing
          ? this._renderSharing(data.sharing, report.live_medals)
          : this._renderExposures(report),
      ].join("");
    }

    this.shadowRoot.innerHTML = `
      <style>${STYLES}</style>
      <div class="toolbar">
        <span class="menu"></span>
        <div class="title">Privacy Data Map</div>
      </div>
      <div class="content">
        <header>
          <div>
            <h1>What leaves your house</h1>
            <p class="muted">Which personal data leaves your home, through which integration.
              Nothing here changes your integrations or devices.</p>
          </div>
          <div class="actions">
            <span class="muted small">Last scan ${esc(fmtDate(report && report.scanned_at))}</span>
            <button data-action="rescan" ${this._busy ? "disabled" : ""}>${
              this._busy ? "Scanning…" : "Rescan"
            }</button>
            <button class="primary" data-action="download" ${report ? "" : "disabled"}>Download report</button>
          </div>
        </header>
        ${body}
        <footer class="muted small">${
          networkNote(report)
        } · stores labels, counts and the names of what sends data, on this Home Assistant only · not legal advice</footer>
      </div>`;

    const menuSlot = this.shadowRoot.querySelector(".menu");
    if (!this._menu) {
      this._menu = document.createElement("ha-menu-button");
    }
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;
    menuSlot.appendChild(this._menu);
  }

  _renderPending(baseline) {
    const pending = (baseline && baseline.pending) || {};
    const labels = Object.values(pending);
    if (!labels.length) return "";
    return `<div class="card banner">
      <div class="banner-text">
        <strong>New data leaving your home (${labels.length})</strong>
        <ul>${labels.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
      </div>
      <button data-action="ack">Mark as reviewed</button>
    </div>`;
  }

  _renderSummary(report) {
    const s = report.summary;
    const labels = report.category_labels || {};
    const total = Math.max(s.integrations, 1);
    const cloudPct = Math.round((s.cloud / total) * 100);
    const localPct = Math.round((s.local / total) * 100);
    const cats = s.categories_leaving.map((c) => labels[c] || c);
    const exposures = (this._data && this._data.exposures) || [];
    const waiting = exposures.filter((e) => !e.accepted).length;
    return `<div class="tiles">
      <div class="card tile">
        <span class="label">Integrations</span>
        <span class="big">${s.integrations}</span>
        <span class="muted small">${s.cloud} sending to a cloud · ${s.local} local${
          s.unknown ? ` · ${s.unknown} unknown` : ""
        }${s.internal ? ` · ${s.internal} internal` : ""}${
          s.integrations - s.cloud - s.local - s.unknown - (s.internal || 0) > 0
            ? ` · ${s.integrations - s.cloud - s.local - s.unknown - (s.internal || 0)} cloud, not sending`
            : ""
        }</span>
        <div class="bar" aria-hidden="true"><span class="local" style="width:${localPct}%"></span><span class="cloud" style="width:${cloudPct}%"></span></div>
      </div>
      <div class="card tile">
        <span class="label">Data categories leaving</span>
        <span class="big">${cats.length}</span>
        <span class="muted small">${esc(cats.join(", ") || "None")}</span>
      </div>
      <div class="card tile">
        <span class="label">Active exposures</span>
        <span class="big">${exposures.length}</span>
        <span class="muted small">Settings that send data out or let others in${
          exposures.length ? ` · ${waiting ? `${waiting} to look at` : "all looked at"}` : ""
        }</span>
        ${exposures.length ? `<button class="link" data-action="tab" data-value="exposures">See what you can do</button>` : ""}
      </div>
      <div class="card tile">
        <span class="label">Unknown connection</span>
        <span class="big ${s.unknown ? "warn" : ""}">${s.unknown}</span>
        <span class="muted small">Integrations that don't say how they connect</span>
        ${s.unknown ? `<button class="link" data-action="show-unknown">See and answer</button>` : ""}
      </div>
    </div>`;
  }

  _renderTabs() {
    const tab = (id, label) =>
      `<button class="tab ${this._tab === id ? "active" : ""}" data-action="tab" data-value="${id}">${label}</button>`;
    const { automations, dns, sharing } = this._data || {};
    return `<nav class="tabs">${[
      tab("record", "Record of processing"),
      tab("automations", `What you send${automationsOpen(automations)}`),
      tab("exposures", "Exposures"),
      dns ? tab("dns", `DNS lookups${dnsOpen(dns)}`) : "",
      sharing ? tab("sharing", sharing.available || sharing.log.length ? "Sharing" : "Medals") : "",
    ].join("")}</nav>`;
  }

  // Hosts from the user's setup. Beside the report, so never in the download.
  _addresses(domain) {
    const found = ((this._data && this._data.addresses) || {})[domain] || [];
    if (!found.length) return "";
    return `<ul class="list hosts">${found
      .map((a) => `<li>${esc(a.host)} <span class="muted">${WHERE[a.where]}</span></li>`)
      .join("")}</ul>`;
  }

  // Only the user can say where these go.
  _answer(i) {
    const button = (choice, label) =>
      `<button class="small-btn" data-action="answer" data-value="${esc(i.domain)}" data-choice="${choice}" aria-label="${esc(
        `${i.name}: ${label}`
      )}" ${this._busy ? "disabled" : ""}>${label}</button>`;
    if (i.evidence === "told") return `<div class="dns-actions">${button("clear", "Undo")}</div>`;
    if (i.evidence === "likely") {
      const out = i.connection === "cloud";
      return `<div class="small note">This is our best guess. Is it right?</div><div class="dns-actions">${
        button(out ? "internet" : "home", "Yes")
      }${button(out ? "home" : "internet", out ? "No, it stays at home" : "No, it goes to the internet")}</div>`;
    }
    if (i.connection !== "unknown") return "";
    return `<div class="small note">Do you know where it goes?</div><div class="dns-actions">${button(
      "home",
      "Stays at home"
    )}${button("internet", "Goes to the internet")}</div>`;
  }

  // Only where the vendor's policy is what applies: see the cell it sits in.
  _hasDetails(i) {
    return Boolean(i.kb && i.connection === "cloud" && i.leaves_home !== false && !["likely", "told"].includes(i.evidence));
  }

  _detailsButton(i) {
    const key = `kb:${i.domain}`;
    const open = this._open.has(key);
    return `<button class="link small" data-action="toggle" data-value="${esc(key)}" aria-expanded="${open}" aria-label="${esc(
      `${open ? "Hide" : "Show"} what ${i.name} says about selling, AI and your rights`
    )}">${open ? "Hide" : "Selling, AI and your rights"}</button>`;
  }

  // From the medals already here. Most entities first.
  _renderNeedsReview(rows) {
    if (!rows.length) return "";
    const open = this._open.has("needs-review");
    const some = 6;
    const shown = open ? rows : rows.slice(0, some);
    return `<section class="card needs-review" aria-labelledby="needs-review-h">
      <div class="learned-head"><h2 id="needs-review-h">${
        rows.length === 1 ? "1 integration you use hasn't been checked by a person" : `${rows.length} integrations you use haven't been checked by a person`
      }</h2><button data-action="close-needs-review" ${this._busy ? "disabled" : ""}>Not now</button></div>
      <p class="small muted">AI has read most of these policies twice. A review by a person takes an entry from Bronze to Silver. It takes five to ten minutes on privacydatamap.org.
        If you close this, it comes back only when there is a new one.</p>
      <ul>${shown
        .map(
          (r) => `<li><a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(
            `Review ${r.name} on privacydatamap.org`
          )}">${esc(r.name)}</a></li>`
        )
        .join("")}</ul>
      ${
        rows.length > some
          ? `<button class="link small" data-action="toggle" data-value="needs-review" aria-expanded="${open}">${open ? "Show fewer" : `Show all ${rows.length}`}</button>`
          : ""
      }
    </section>`;
  }

  _renderRecord(report) {
    const labels = report.category_labels || {};
    const rows = report.integrations.filter(
      (i) => this._filter === "all" || i.connection === this._filter
    );
    const count = (c) => report.integrations.filter((i) => i.connection === c).length;
    const chip = (id, label) =>
      `<button class="chip ${this._filter === id ? "selected" : ""}" data-action="filter" data-value="${id}">${label}</button>`;
    const body = rows
      .map(
        (i) => `<tr>
        <th scope="row"><div class="name">${esc(i.name)}</div>
          <div class="muted small">${esc(i.domain)} · ${i.custom ? "custom" : "built-in"}</div></th>
        <td><span class="pill ${esc(i.connection)}">${esc(
          CONNECTION_LABELS[i.connection] || i.connection
        )}</span><div class="muted small">${esc(i.iot_class || "not declared")}</div></td>
        <td>${
          i.categories.length
            ? i.categories.map((c) => `<span class="tag">${esc(labels[c] || c)}</span>`).join(" ")
            : i.receives
            ? ""
            : `<span class="muted">None found in its entities</span>`
        }${
          i.receives
            ? `<div class="${i.categories.length ? "small " : ""}muted">${
                i.categories.length ? "Also depends" : "Depends"
              } on what you send it.${
                this._sendsTo(i.domain)
                  ? ` <button class="link inline" data-action="tab" data-value="automations">See What you send</button>`
                  : ""
              }</div>`
            : ""
        }</td>
        <td class="muted recipient">${
          i.connection === "cloud" && i.leaves_home === false
            ? esc(i.note || "Not sending")
            : i.connection === "cloud"
            ? `${["likely", "told"].includes(i.evidence) ? (i.evidence === "likely" ? "Probably leaves your home" : "Leaves your home") : i.kb ? kbCell(i.kb) : i.your_setup ? "Depends on your setup" : "Not in knowledge base yet"}${
                i.note ? `<div class="small note">${esc(i.note)}</div>` : ""
              }`
            : i.connection === "unknown"
            ? `Unknown${i.note ? `<div class="small">${esc(i.note)}</div>` : ""}`
            : (report.incoming || []).some((t) => t.domain === i.domain)
            ? "Open to the AI tools you connect. See Exposures"
            : `${i.evidence === "likely" ? "Probably stays in your home" : "Stays in your home"}${i.note ? `<div class="small">${esc(i.note)}</div>` : ""}${
                i.kb ? `<div class="small">Vendor: ${esc(i.kb.vendor)}</div>` : ""
              }`
        }${this._hasDetails(i) ? this._detailsButton(i) : ""}${this._addresses(i.domain)}${this._answer(i)}</td>
        <td><span class="pill ev-${esc(i.evidence)}" title="${esc(EVIDENCE_HELP[i.evidence] || "")}">${esc(
          EVIDENCE_LABELS[i.evidence] || i.evidence
        )}</span>${
          i.observed_last ? `<div class="muted small">Last seen ${esc(fmtDay(i.observed_last))}</div>` : ""
        }${
          i.dns_doubt
            ? `<div class="small note">Says it's local, but looked up ${esc(listOr(i.dns_doubt, "and"))}. See DNS lookups.</div>`
            : ""
        }</td>
        <td class="num">${i.entity_count}</td>
      </tr>${
        this._hasDetails(i) && this._open.has(`kb:${i.domain}`)
          ? `<tr class="details"><td colspan="6"><div class="details-in">${kbAnswers(i.kb)}</div></td></tr>`
          : ""
      }`
      )
      .join("");
    return `${this._renderNeedsReview((this._data && this._data.needs_review) || [])}
    <section class="card flush record">
      <div class="section-head">
        <h2>Record of processing</h2>
        <div class="chips">${chip("all", `All ${report.integrations.length}`)}${chip(
      "cloud",
      `Cloud ${count("cloud")}`
    )}${chip("local", `Local ${count("local")}`)}${chip("unknown", `Unknown ${count("unknown")}`)}${chip(
      "internal",
      `Internal ${count("internal")}`
    )}</div>
      </div>
      <div class="scroll"><table>
        <thead><tr>
          <th scope="col">Integration</th><th scope="col">Connection</th>
          <th scope="col">Personal data it handles</th><th scope="col">Recipient · region</th>
          <th scope="col">Evidence</th><th scope="col" class="num">Entities</th>
        </tr></thead>
        <tbody>${body || `<tr><td colspan="6" class="muted">Nothing in this view.</td></tr>`}</tbody>
      </table></div>
    </section>
    ${this._renderCategories(report)}`;
  }

  _renderCategories(report) {
    const labels = report.category_labels || {};
    const counts = {};
    for (const key of Object.keys(labels)) counts[key] = { cloud: 0, local: 0 };
    for (const i of report.integrations) {
      for (const c of i.categories) {
        if (!counts[c]) continue;
        if (i.connection === "cloud" && i.leaves_home !== false && !i.entities_stay) counts[c].cloud += 1;
        else counts[c].local += 1;
      }
    }
    const max = Math.max(1, ...Object.values(counts).map((v) => v.cloud));
    const rows = Object.keys(labels)
      .map((key) => {
        const v = counts[key];
        const pct = Math.round((v.cloud / max) * 100);
        const note = v.cloud
          ? `<strong>${v.cloud} cloud</strong>`
          : v.local
          ? `<strong class="ok">stays local</strong>`
          : `<span class="muted">none found</span>`;
        return `<div class="cat">
          <div class="cat-head"><span>${esc(labels[key])}</span>${note}</div>
          <div class="track"><span style="width:${pct}%"></span></div>
        </div>`;
      })
      .join("");
    return `<section class="card">
      <h2>What leaves, by category</h2>
      <p class="muted small">Integrations that handle each kind of data and send it through a vendor's cloud.</p>
      ${rows}
    </section>`;
  }

  _renderDns(dns) {
    const { status, learning, rows, summary } = dns;
    const learned = learning.done_on;
    const progress = learned
      ? `Learning finished on ${esc(fmtDay(learned))}. You are told about anything new since then.`
      : `Learning what is normal: ${learning.days} of ${learning.days_needed} days. Nothing is treated as new yet.`;
    const problems = [];
    if (status.error) problems.push(`Last read failed: ${esc(status.error)}.`);
    if (status.missing_nodes) problems.push("Part of your TelltaleDNS cluster didn't answer, so some lookups may be missing. They will be read again.");
    if (status.truncated) problems.push("There were more lookups than one read takes, so some were skipped.");
    const by = (a, b) => a.domain.localeCompare(b.domain);
    const attention = rows.filter((r) => r.alert).sort(by);
    const rest = rows.filter((r) => !r.alert);
    const unknown = rest.filter((r) => r.confidence === "not_identified").sort(by);
    const notSetUp = rest.filter((r) => r.confidence === "not_set_up").sort(by);
    const explained = rest
      .filter((r) => !DNS_UNKNOWN.has(r.confidence))
      .sort((a, b) => DNS_ORDER.indexOf(a.confidence) - DNS_ORDER.indexOf(b.confidence) || by(a, b));
    return `${summary ? this._renderDnsSummary(learning, rows) : ""}
    ${
      attention.length
        ? `<section class="card flush attention">
      <div class="section-head"><h2>Worth a look (${attention.length})</h2></div>
      <div class="dns-intro small"><p class="muted">These may well be harmless. <strong>Expected</strong> stops telling you about one;
        <strong>Not now</strong> leaves it in the list below.</p></div>
      ${this._dnsTable(attention)}
    </section>`
        : ""
    }
    <section class="card flush">
      <div class="section-head"><h2>DNS lookups</h2>
        <span class="muted small">${
          status.reading ? "Reading now…" : `Last read ${esc(fmtDate(status.last_read))} from ${esc(status.server)}`
        }</span></div>
      <div class="dns-intro small">
        <p>${progress}</p>
        ${problems.map((p) => `<p class="warn">${p}</p>`).join("")}
        <p class="muted">Internet addresses Home Assistant looked up, and which integration probably asked.
          A lookup shows that it asked for an address, not that it connected or what it sent.</p>
      </div>
      ${
        rows.length
          ? this._dnsTable(explained)
          : `<div class="dns-intro muted">Nothing read yet. The first read starts about a minute after Home Assistant does.</div>`
      }
    </section>
    ${this._dnsFold("dns-unknown", "Not identified", unknown,
      `Addresses we couldn't tie to any integration. Every home has a few.
        You don't need to do anything, but a report helps identify them for everyone.`)}
    ${this._dnsFold("dns-not-set-up", "No longer installed, or never was", notSetUp,
      `We know which integration uses these addresses, but it isn't installed now. Each leaves this list after 30 days without a lookup.`)}`;
  }

  /** A section that starts closed. Nothing at all when it has no rows. */
  _dnsFold(key, title, rows, intro) {
    if (!rows.length) return "";
    const open = this._open.has(key);
    return `<section class="card flush">
      <div class="section-head"><h2>${title} (${rows.length})</h2>
        <button data-action="toggle" data-value="${key}" aria-expanded="${open}">${open ? "Hide" : "Show"}</button></div>
      <div class="dns-intro small"><p class="muted">${intro}</p></div>
      ${open ? this._dnsTable(rows) : ""}
    </section>`;
  }

  /** Whether any automation or script here sends to this integration. */
  _sendsTo(domain) {
    const a = this._data && this._data.automations;
    return Boolean(a && a.rows.some((r) => r.sends.some((s) => s.to === domain)));
  }

  _renderAutomationAlerts(a) {
    const open = ((a && a.log) || []).filter((e) => e.open);
    if (!open.length) return "";
    return `<div class="card banner">
      <div class="banner-text">
        <strong>Something you set up sends data somewhere new (${open.length})</strong>
        <ul>${open
          .map((e) => `<li>${esc(e.name)}: ${e.changes.map((c) => sentLine(c, a.labels)).join("; ")}</li>`)
          .join("")}</ul>
      </div>
      <button data-action="automations-review">Mark as reviewed</button>
    </div>`;
  }

  _renderAutomations(a) {
    if (!a) {
      return `<section class="card"><h2>What you send</h2>
        <p class="muted">Home Assistant's automations couldn't be read, or haven't been yet. Try Rescan.</p></section>`;
    }
    const tags = (list, cls = "") => list.map((c) => `<span class="tag ${cls}">${esc(a.labels[c] || c)}</span>`).join(" ");
    const day = (iso) => esc(fmtDay(String(iso).slice(0, 10)));
    const kind = (r) => esc(KIND_LABELS[r.kind] || r.kind);
    const how = {
      baseline: () => `In place at the start`,
      added: (r) => `Added ${day(r.since)}`,
      changed: (r) => `Changed ${day(r.since)}`,
      recognised: (r) => `Recognised ${day(r.since)}`,
    };
    const rows = a.rows
      .map((r) =>
        r.sends
          .map((s, n) => {
            const span = r.sends.length > 1 ? ` rowspan="${r.sends.length}"` : "";
            return `<tr>${
              n
                ? ""
                : `<th scope="row"${span}>${
                    r.entity_id
                      ? `<button class="link name-link" data-action="more-info" data-value="${esc(r.entity_id)}">${esc(r.name)}</button>`
                      : `<div class="name">${esc(r.name)}</div>`
                  }
                    <div class="muted small">${kind(r)}${r.on ? "" : " · turned off"}</div></th>`
            }
            <td>${s.certain.length ? tags(s.certain) : `<span class="muted">Can't be seen</span>`}${
              s.likely.length
                ? `<div class="small muted likely">Could also give away: ${tags(s.likely, "maybe")}</div>`
                : ""
            }${
              s.helpers.length
                ? `<div class="small muted likely">From ${esc(listOr(s.helpers, "and"))}. We can't tell what's in it.</div>`
                : ""
            }</td>
            <td>${
              s.to === "unknown"
                ? `<span class="pill unknown">Can't tell where</span>`
                : `<div class="name">${esc(s.name)}</div>${
                    s.to === "mobile_app"
                      ? `<div class="small">Through Google's push service, and Apple's for an iPhone</div>`
                      : ""
                  }${
                    s.sure ? "" : `<span class="pill unknown">May leave your home</span>`
                  }`
            }<div class="muted small"><code>${s.actions.map(esc).join("</code>, <code>")}</code></div></td>
            ${n ? "" : `<td class="muted small"${span}>${(how[r.how] || how.added)(r)}</td>`}</tr>`;
          })
          .join("")
      )
      .join("");
    const what = { added: "Added", changed: "Changed", removed: "Removed", recognised: "Newly recognised" };
    const log = a.log
      .map(
        (e) => `<tr><td class="small">${esc(fmtDate(e.when))}</td>
          <th scope="row"><div class="name">${esc(e.name)}</div>
            <div class="muted small">${kind(e)}</div></th>
          <td>${esc(what[e.what] || e.what)}${
            e.what === "recognised"
              ? `<div class="muted small">Not edited. We got better at reading it, or its recipient was set up later.</div>`
              : ""
          }</td>
          <td>${
            e.changes
              .map(
                (c) => `<div class="change"><strong>${esc(c.to === "unknown" ? "Can't tell where" : c.name)}</strong>: ${
                  c.before.length ? `${tags(c.before)} <span aria-label="became">→</span> ` : ""
                }${c.after.length ? tags(c.after) : `<span class="muted">can't be seen</span>`}</div>`
              )
              .join("") || `<span class="muted">Sends nothing any more</span>`
          }</td>
          <td>${
            e.open
              ? `<span class="pill cloud">To review</span>`
              : e.what === "added" || e.what === "changed"
              ? `<span class="muted small">Reviewed</span>`
              : `<span class="muted small">No alert</span>`
          }</td></tr>`
      )
      .join("");
    // First on the page: what's new is what you came to see.
    const changes = `<section class="card flush sent-changes">
      <div class="section-head"><h2>Recent changes${a.log.length ? ` (${a.log.length})` : ""}</h2>${
        a.log.length ? `<button data-action="automations-clear">Clear the list</button>` : ""
      }</div>
      ${
        log
          ? `<div class="dns-intro small"><p class="muted">Changes to what you send, newest first. The full list is below.</p></div>
            <div class="scroll"><table><thead><tr><th scope="col">When</th><th scope="col">Set up by you</th><th scope="col">What happened</th>
              <th scope="col">What it sends now</th><th scope="col">Alert</th></tr></thead><tbody>${log}</tbody></table></div>`
          : `<div class="dns-intro small"><p class="muted">Nothing to show. When you add or edit something so that it sends something new, or sends it somewhere new, you are told once and it's listed here.</p></div>`
      }
    </section>`;
    const rest = a.total - a.rows.length;
    return `${changes}
    <section class="card flush sent-now">
      <div class="section-head"><h2>What you have set up to send (${a.rows.length})</h2>
        <span class="muted small">Baseline taken ${esc(fmtDate(a.first))}</span></div>
      <div class="dns-intro small">
        <p>What <strong>your</strong> automations, scripts, helpers, dashboards, voice commands and AI instructions send, and which integration receives it.
          The Record of processing describes the integrations themselves.</p>
        <p class="muted"><strong>Never shared.</strong> This is worked out and kept on your Home Assistant. It is never sent to the project, even with
          Sharing on, and is left out of the downloaded report and the diagnostics file.</p>
      </div>
      ${
        rows
          ? `<div class="scroll"><table><thead><tr><th scope="col">Set up by you</th><th scope="col">What it sends</th>
              <th scope="col">To</th><th scope="col">Since</th></tr></thead><tbody>${rows}</tbody></table></div>`
          : `<div class="dns-intro muted">Nothing you have set up sends data out, as far as we can see.</div>`
      }
      <div class="dns-intro foot small muted">${
        rest > 0
          ? `<p>We looked at ${a.total}, and found nothing leaving your home in the rest.${
              a.stay ? ` ${a.stay} of them ${a.stay === 1 ? "sends" : "send"} something, but only inside it.` : ""
            }</p>`
          : ""
      }${a.unread.length ? `<p class="warn">Couldn't be read: ${esc(a.unread.join(", "))}.</p>` : ""}
        <p>We read how each one is set up, not what it sent. Turning a cloud device on or off isn't listed. Things we can miss: templates that
          work out names as they run, custom integrations with unusual actions, and tools that act from outside, such as Node-RED or an AI assistant.</p></div>
    </section>`;
  }

  // Asks before turning sharing on, in the very words of the options screen: they come
  // from the same translation. Without them, nothing can be turned on here.
  async _askToShare(key) {
    const medals = key === "live_medals";
    if (!medals) await this._fetch("sharing_preview");
    const base = medals ? "component.privacy_data_map.options.step.medals" : "component.privacy_data_map.options.step.sharing";
    let localize;
    try {
      localize = await this._hass.loadBackendTranslation("options", "privacy_data_map");
    } catch (err) {
      localize = null;
    }
    const s = this._data && this._data.sharing;
    const text = (path, values) => (localize && localize(`${base}.${path}`, values)) || "";
    const asked = s && {
      key,
      title: text(`data.${key}`),
      use: text(`data_description.${key}`),
      all: text("description", {
        site: s.site,
        privacy_url: medals ? s.medals_url : s.privacy_url,
        kb_url: s.kb_url,
        health: JSON.stringify(s.health, null, 1),
        answers: s.found.map((a) => a.replace("|", " → ")).join(", ") || "-",
      }),
    };
    this._consent = asked && (medals || s.health) && asked.title && asked.use && asked.all ? asked : { key, failed: true };
    this._render();
    const card = this.shadowRoot.querySelector(".consent");
    if (card) card.scrollIntoView({ block: "start" });
  }

  _renderConsent(s) {
    const c = this._consent;
    if (!c) return "";
    if (c.failed) {
      return `<div class="consent"><p>Couldn't show what would be sent, so nothing was turned on. Try again, or use Configure in the
        integration's settings.</p><div class="dns-actions"><button data-action="share-cancel">Close</button></div></div>`;
    }
    return `<div class="consent" role="group" aria-label="${esc(c.title)}">
      <h3>${esc(c.title)}?</h3>
      <p>${esc(c.use)}</p>
      <div class="dns-actions"><button class="primary" data-action="share-on" data-value="${esc(c.key)}" ${
        this._busy ? "disabled" : ""
      }>Turn on</button><button data-action="share-cancel">Cancel</button></div>
      <div class="consent-all small">${simpleMarkdown(c.all)}</div>
    </div>`;
  }

  // How often to fetch medals: what the user is choosing, or else the saved setting.
  _medalChoice(medals) {
    const saved = String((medals && medals.days) || (this._data && this._data.medal_days) || 1);
    const days = this._medalDays || saved;
    return { days, custom: this._medalCustom || !["1", "7"].includes(days) };
  }

  _renderMedalDays(medals) {
    const { days, custom } = this._medalChoice(medals);
    const option = (value, label, on) => `<option value="${value}" ${on ? "selected" : ""}>${label}</option>`;
    return `<select data-field="medal-every" aria-label="How often to download medals" ${this._busy ? "disabled" : ""}>${
      option("1", "Daily", !custom && days === "1")}${option("7", "Weekly", !custom && days === "7")}${option("custom", "Custom", custom)}</select>`;
  }

  _renderCustomDays(medals) {
    const { days, custom } = this._medalChoice(medals);
    if (!custom) return "";
    return `<div class="small days">Every <input type="number" inputmode="numeric" min="1" max="30" step="1" value="${esc(days)}"
      data-field="medal-days" aria-label="Days between downloads"> days${
      medals ? ` <button class="small-btn" data-action="medal-days" ${this._busy ? "disabled" : ""}>Save</button>` : ""
    } <span class="muted">1 to 30</span></div>`;
  }

  // A whole number of days from 1 to 30, or null after showing what is wrong.
  _checkedDays() {
    const field = this.shadowRoot.querySelector('[data-field="medal-days"]');
    if (field && (!field.value || !field.reportValidity())) {
      field.focus();
      return null;
    }
    return Number(this._medalChoice(this._data.report.live_medals).days);
  }

  _onField(ev) {
    const field = ev.target.dataset && ev.target.dataset.field;
    if (field === "medal-days") this._medalDays = ev.target.value;
    if (field !== "medal-every" || ev.type !== "change") return;
    const { value } = ev.target;
    this._medalCustom = value === "custom";
    if (!this._medalCustom) this._medalDays = value;
    if (!this._medalCustom && this._data.report.live_medals) this._saveMedals(true, Number(value));
    else {
      this._render();
      const input = this.shadowRoot.querySelector('[data-field="medal-days"]');
      if (input) input.focus();
    }
  }

  // Sends the choice, then goes back to showing what was saved.
  _saveMedals(on, days) {
    this._medalDays = null;
    this._medalCustom = false;
    this._fetch("live_medals_set", false, { on, days });
  }

  _renderSharing(s, medals) {
    const pair = (p) => {
      const [domain, integration] = String(p).split("|");
      return `<code>${esc(domain)}</code> used by <code>${esc(integration)}</code>`;
    };
    const kinds = { health: "How DNS lookups work here", answer: "What it learned, as a hash", name: "What it learned, by name" };
    const results = { sent: "Sent", refused: "Not accepted", failed: "Not delivered, will try again", sending: "Interrupted: it may have been sent" };
    const state = (key, label, on) => `<button class="switch" role="switch" aria-checked="${on}" aria-label="${label}"
      data-action="${on ? "share-off" : "share-ask"}" data-value="${key}" ${this._busy ? "disabled" : ""}><span class="switch-word">${on ? "On" : "Off"}</span><span
      class="track-sw"><span class="thumb">${on ? "✓" : ""}</span></span></button>`;
    const waiting = new Map(s.waiting.map((w) => [w.pair, w.due]));
    const found = s.found.length
      ? `<ul class="list">${s.found
          .map((p) => `<li>${pair(p)}${waiting.has(p) ? ` <span class="muted">· due ${esc(fmtDate(waiting.get(p)))}</span>` : ""}</li>`)
          .join("")}</ul>`
      : `<p class="muted">Nothing. Your home hasn't worked out any address that we couldn't already identify.</p>`;
    // The request as it went out: address, headers, then the exact text.
    const request = (e) =>
      [`POST ${e.url}`, ...Object.entries(e.headers || {}).map(([k, v]) => `${k}: ${v}`), "", e.text].join("\n");
    const log = s.log
      .map((e, i) => {
        const key = `sent:${e.when}:${i}`;
        const open = this._open.has(key);
        return `<tr><td class="small">${esc(fmtDate(e.when))}</td>
          <td>${esc(kinds[e.kind] || e.kind)}${e.about ? `<div class="small muted">${pair(e.about)}</div>` : ""}</td>
          <td>${esc(results[e.result] || e.result)}</td>
          <td><code class="sent">${esc(e.text)}</code>
            <button class="link" data-action="toggle" data-value="${esc(key)}" aria-expanded="${open}">${open ? "Hide" : "Show"} the full request</button>${
              open
                ? `<pre class="sent request">${esc(request(e))}</pre>
                  <div class="small"><strong>What the site said it kept</strong>${
                    e.kept && e.kept.length
                      ? `<ul class="list">${e.kept.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>`
                      : `<p class="muted">It didn't say.</p>`
                  }</div>`
                : ""
            }</td></tr>`;
      })
      .join("");
    // What was sent stays listed after DNS lookups are turned off.
    const listed = s.available || s.log.length > 0;
    const sharing = `<section class="card">
      <h2>Shared with the project</h2>
      <p class="muted small">Optional, and off unless you turn it on, here or under Configure in the integration's settings.
        Nothing is sent while it is off. Before it goes on, you see exactly what it would send.</p>
      ${this._consent && this._consent.key === "live_medals" ? "" : this._renderConsent(s)}
      <div class="grid">
        <div class="ex ${s.on ? "is-on" : ""}"><div class="ex-head"><strong>DNS community sharing</strong>${state("share_dns", "DNS community sharing", s.on)}</div>
          <div class="small helps">${s.on ? "Thank you. What your home learns helps every home." : "Helps make DNS lookups work better in every home."}</div>
          <div class="small"><strong>Used only</strong> to find and fix the DNS servers it can't read, to check that what homes learn is right, to see how many addresses homes still can't identify, and to add addresses that ten homes agree on to the data every home gets.</div>
          <div class="grid parts">
            <div><h3>How well DNS lookups work here</h3>
              <div class="small">Once a week, in totals. No integration names.${
                s.on ? (s.health_due ? ` Next one: ${esc(fmtDate(s.health_due))}.` : " The first one is being planned, for an hour or more from now.") : ""
              }</div>
              <div class="small muted">${s.on ? "What it would say now:" : "What it would say:"}</div>
              ${s.health ? `<pre class="sent">${esc(JSON.stringify(s.health, null, 1))}</pre>` : `<p class="muted small">Ready a few minutes after Home Assistant starts.</p>`}</div>
            <div><h3>What your home has learned</h3>
              <div class="small">Which integration here uses an address nobody could identify. Sent as a hash, one at a time, and by name only once
                ten homes agree. It is then public, but never says who sent it.</div>
              <div class="small muted">${s.on ? "Found here:" : "Could be shared:"}</div><div class="small">${found}</div></div>
          </div></div>
      </div>
    </section>`;
    return `${s.available ? sharing : ""}
    <section class="card">
      <h2>Downloaded from the project</h2>
      <p class="muted small">This only brings a file in.${s.available ? " It is separate from sharing, and also off" : " It is off"} unless you turn it on, here or under Configure,
        where it is called Live medal updates.</p>
      ${this._consent && this._consent.key === "live_medals" ? this._renderConsent(s) : ""}
      <div class="grid">
        <div class="ex ${medals ? "is-on" : ""}"><div class="ex-head wraps"><strong>Medal download</strong><div class="ex-controls">${this._renderMedalDays(
          medals
        )}${state("live_medals", "Medal download", !!medals)}</div></div>
          ${this._renderCustomDays(medals)}
          <div class="small helps">${medals ? `On. Fetched ${esc(everyDays(medals.days))}.` : "Off. New medals come with the next release."}</div>
          ${medals ? `<div class="small">${esc(medalStatus(medals))}</div>` : ""}
          <div class="small">Fetches the review medals (Silver, Gold, Disputed) shown beside each integration. It can change nothing else.${
            medals ? " Turn it off and new medals come with the next release instead." : ""
          } You can see the latest at any time <a href="${esc(s.kb_url)}" target="_blank" rel="noopener noreferrer">on the website</a>.</div>
          <div class="small"><strong>Nothing about your home is sent.</strong> It asks for one file, the same one for everybody. As with any web
            request, the site's host sees your IP address.${listed ? " These requests aren't in the list below, which is for what you share." : ""}</div></div>
      </div>
    </section>${listed ? this._renderSent(s, log) : ""}`;
  }

  _renderSent(s, log) {
    return `
    <section class="card flush">
      <div class="section-head"><h2>Everything sent</h2>${
          s.log.length ? `<button data-action="download-sent">Download the list</button>` : `<span class="muted small">Kept only on this Home Assistant</span>`
        }</div>
      ${
        log
          ? `<div class="scroll"><table><thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col">Result</th>
              <th scope="col">Exactly what was sent</th></tr></thead><tbody>${log}</tbody></table></div>`
          : `<div class="dns-intro muted">Nothing has been sent.</div>`
      }
    </section>
    <section class="card">
      <h2>Don't take our word for it</h2>
      <ul class="check">
        <li><strong>This list can't miss one.</strong> Each message is saved here before it is sent, and that saved text is what goes out. It keeps the last 500.</li>
        <li><strong>Ask your DNS server.</strong> Look for <code>privacydatamap.org</code> in its log. Each lookup by Home Assistant should
          match an entry here, or the medal download if you turned it on. With everything off, there should be none.</li>
        <li><strong>Read the code you are running.</strong> Everything sent goes through
          <a href="${esc(s.code_url)}" target="_blank" rel="noopener noreferrer">one file</a>, and the project's tests fail if any field is added.</li>
      </ul>
      <p class="muted small">What the site keeps is the one thing you can't check from here. It tells you after each message, and its code is public too.</p>
    </section>`;
  }

  /** What learning found, by name. Each domain is listed once, under the first heading that fits. */
  _renderDnsSummary(learning, rows) {
    // Anything first seen later isn't part of what was learned.
    let left = rows.filter((r) => r.first.slice(0, 10) <= learning.done_on).sort((a, b) => a.domain.localeCompare(b.domain));
    const total = left.length;
    const take = (test) => {
      const found = left.filter(test);
      left = left.filter((r) => !test(r));
      return found;
    };
    const local = take((r) => r.says_local);
    const none = take((r) => r.confidence === "not_identified");
    const gone = take((r) => r.confidence === "not_set_up");
    const guess = take((r) => DNS_GUESS.includes(r.confidence)).sort(
      (a, b) => DNS_GUESS.indexOf(a.confidence) - DNS_GUESS.indexOf(b.confidence)
    );
    const known = new Map();
    for (const r of left) {
      const name = listOr(r.owners);
      known.set(name, [...(known.get(name) || []), r.domain]);
    }
    const host = (d) => `<span class="host">${esc(d)}</span>`;
    const part = (title, intro, items) =>
      items.length
        ? `<h3>${title} (${items.length})</h3><p class="muted small">${intro}</p><ul>${items.map((i) => `<li>${i}</li>`).join("")}</ul>`
        : "";
    const open = this._open.has("dns-learned-known");
    return `<section class="card learned">
      <div class="learned-head"><h2>Learning has finished</h2><button data-action="close-summary">Close</button></div>
      <p>In ${learning.days_needed} days Home Assistant looked up ${total} ${total === 1 ? "domain" : "domains"}. These are now what is normal here,
        so check for anything that shouldn't be.${none.length ? "" : " None was left unexplained."}</p>
      ${part("Says it's local, but looked up the internet", "These integrations say they only work inside your home.",
        local.map((r) => `${host(r.domain)}: ${esc(listOr(r.owners))}${r.choice === "expected" ? ` <span class="muted">(you marked this as expected)</span>` : ""}`))}
      ${part("Nothing explains these", "We couldn't tie them to any integration. Every home has a few.", none.map((r) => host(r.domain)))}
      ${part("From an integration you no longer have installed", "Removed in the last 30 days.",
        gone.filter((r) => r.removed_on).map((r) => `<strong>${esc(listOr(r.owners))}</strong>: ${host(r.domain)}. ${esc(whyNotHere(r))}`))}
      ${part("From an integration that isn't installed", "We know who uses these addresses, but Home Assistant has no record of it being here in the last 30 days.",
        gone.filter((r) => !r.removed_on).map((r) => `<strong>${esc(listOr(r.owners))}</strong>: ${host(r.domain)}. ${esc(whyNotHere(r))}`))}
      ${part("Our best guess", "Probably right, but not certain. The least certain come first.",
        guess.map((r) => `${host(r.domain)}: ${r.confidence === "possibly" ? "possibly " : ""}${esc(listOr(r.owners))}`))}
      ${
        known.size
          ? `<h3>Matched (${left.length})</h3><p class="muted small">Addresses we know each integration uses.
              <button class="link" data-action="toggle" data-value="dns-learned-known" aria-expanded="${open}">${open ? "Hide" : "Show"}</button></p>${
                open
                  ? `<ul>${[...known]
                      .sort((a, b) => a[0].localeCompare(b[0]))
                      .map(([name, domains]) => `<li>${esc(name)}: ${domains.map(host).join(", ")}</li>`)
                      .join("")}</ul>`
                  : ""
              }`
          : ""
      }
      <p class="muted small">How we know each one, and what you can do about it, is in the lists below.</p>
    </section>`;
  }

  _dnsTable(rows) {
    const body = rows
      .map((r) => {
        const open = this._open.has(`dns:${r.key}`);
        const single = r.hosts.length === 1 && r.hosts[0] === r.domain;
        const report = this._open.has(`report:${r.key}`);
        const act = (choice, label) =>
          `<button class="small-btn" data-action="choice" data-value="${esc(r.key)}" data-choice="${choice}">${label}</button>`;
        const unknown = DNS_UNKNOWN.has(r.confidence);
        const buttons = [];
        if (r.alert) buttons.push(act("expected", "Expected"), act("later", "Not now"));
        else if (r.choice) buttons.push(act("clear", "Undo"));
        if (r.alert || unknown) {
          buttons.push(
            `<button class="small-btn" data-action="toggle" data-value="${esc(`report:${r.key}`)}" aria-expanded="${report}">Report it</button>`
          );
        }
        return `<tr>
        <th scope="row"><div class="name host">${esc(r.domain)}</div>${
          single
            ? ""
            : `<button class="link" data-action="toggle" data-value="${esc(`dns:${r.key}`)}" aria-expanded="${open}">${
                open ? "Hide" : "Show"
              } ${r.hosts.length} ${r.hosts.length === 1 ? "address" : "addresses"}</button>${
                open
                  ? `<ul class="list">${r.hosts.map((h) => `<li><code>${esc(h)}</code></li>`).join("")}</ul>`
                  : ""
              }`
        }</th>
        <td>${
          !r.owners.length
            ? `<span class="muted">Unknown</span>`
            : `${esc(listOr(r.owners))}`
        }</td>
        <td><span class="pill ${DNS_TONES[r.confidence] || "neutral"}">${esc(
          DNS_LABELS[r.confidence] || r.confidence
        )}</span>${r.new && r.choice !== "expected" ? ` <span class="pill kb-warn">New</span>` : ""}${
          r.says_local && r.choice !== "expected"
            ? ` <span class="pill cloud" title="This integration says it only works locally">Says it's local</span>`
            : ""
        }${r.choice === "expected" ? ` <span class="pill neutral">Expected</span>` : ""}${
          r.blocked ? ` <span class="pill neutral">Blocked</span>` : ""
        }
          <div class="small muted">${esc(r.confidence === "not_set_up" ? whyNotHere(r) : r.reason)}</div>${
            buttons.length ? `<div class="dns-actions">${buttons.join("")}</div>` : ""
          }${
            report
              ? `<div class="small report">This opens a public GitHub form in your browser with the domain (<code>${esc(
                  r.domain
                )}</code>), what we suggested and why. Full addresses are left out. Opening it tells GitHub the domain;
                nothing is posted until you submit it.
                <a href="${esc(r.report_url)}" target="_blank" rel="noopener noreferrer">Open the form</a></div>`
              : ""
          }</td>
        <td class="muted small">${esc(fmtDay(r.first))}</td>
        <td class="muted small">${esc(fmtDay(r.last))}</td>
      </tr>`;
      })
      .join("");
    return `<div class="scroll"><table>
        <thead><tr><th scope="col">Domain</th><th scope="col">Probably</th><th scope="col">How we know</th>
          <th scope="col">First seen</th><th scope="col">Last seen</th></tr></thead>
        <tbody>${body}</tbody>
      </table></div>`;
  }

  _renderExposures(report) {
    const active = (this._data && this._data.exposures) || [];
    const rows = active.map((e) => ({ ...e, ...describeExposure(report, e.key) }));
    // What still needs a look comes first.
    rows.sort((a, b) => a.accepted - b.accepted);
    const waiting = rows.filter((r) => !r.accepted).length;
    const quiet = quietExposures(report, new Set(active.map((e) => e.key)));
    const open = this._open.has("exposures-quiet");
    const section = (title, intro, list) =>
      list.length
        ? `<h3>${title} (${list.length})</h3><p class="muted small">${intro}</p>
          <div class="rows">${list.map((r) => this._exposureRow(r)).join("")}</div>`
        : "";
    return `<section class="card">
      <h2>Exposures</h2>
      <p class="muted small">Settings, not integrations, that send data out or let others in. None of them is wrong in
        itself: many are there because you want them. For each, change it, or say you're fine with it.</p>
      <p><strong>${rows.length} active</strong>${
        rows.length ? ` · ${waiting ? `${waiting} for you to look at` : "you've looked at all of them"}` : ""
      }</p>
      ${section("Sends data out", "Leaves your home while it is on.", rows.filter((r) => !r.wayIn))}
      ${section("Lets others in", "Something outside can reach your Home Assistant.", rows.filter((r) => r.wayIn))}
    </section>
    <section class="card">
      <div class="section-head bare"><h2>Off, or stays in your home (${quiet.length})</h2>
        <button data-action="toggle" data-value="exposures-quiet" aria-expanded="${open}">${open ? "Hide" : "Show"}</button></div>
      <p class="muted small">Nothing to do here. Listed so you can see it was checked.</p>
      ${open ? `<div class="rows">${quiet.map((r) => this._exposureRow(r)).join("")}</div>` : ""}
    </section>`;
  }

  _exposureRow(r) {
    const entities = r.entities || [];
    const key = `entities:${r.key}`;
    const open = this._open.has(key);
    const buttons = [
      ...(r.links || []).map(
        ([label, path]) => `<button class="small-btn" data-action="go" data-value="${esc(path)}">${esc(label)}</button>`
      ),
      r.accepted === undefined
        ? ""
        : `<button class="small-btn" data-action="${r.accepted ? "unaccept" : "accept"}" data-value="${esc(r.key)}"
            aria-label="${esc(`${r.title}: ${r.accepted ? "undo" : "I'm fine with this"}`)}" ${this._busy ? "disabled" : ""}>${
              r.accepted ? "Undo" : "I'm fine with this"
            }</button>`,
    ].join("");
    return `<div class="exposure ${r.accepted ? "accepted" : ""}">
      <div><div class="name">${esc(r.title)}</div>
        <span class="pill ${r.accepted ? "local" : r.tone}">${esc(r.accepted ? "Fine with you" : r.badge)}</span></div>
      <div>${r.what}${
        entities.length
          ? `<div><button class="link" data-action="toggle" data-value="${esc(key)}" aria-expanded="${open}">${
              open ? "Hide" : "Show"
            } entities</button></div>${
              open ? `<ul class="list">${entities.map((e) => `<li><code>${esc(e)}</code></li>`).join("")}</ul>` : ""
            }`
          : ""
      }</div>
      <div>${r.todo ? `<div class="small"><strong>To change it:</strong> ${r.todo}</div>` : ""}${
        buttons ? `<div class="dns-actions">${buttons}</div>` : ""
      }</div>
    </div>`;
  }
}

const CHOOSE_ENTITIES = ["Choose entities", "/config/voice-assistants/expose"];
const integrationLink = (domain) => ["Open its settings", `/config/integrations/integration/${encodeURIComponent(domain)}`];

// Kinds that say most about the people in a home, or open it.
const REVEALING = {
  alarm_control_panel: "alarms",
  camera: "cameras",
  cover: "doors, garages and blinds",
  device_tracker: "device locations",
  lock: "locks",
  person: "people",
};

function assistEntities(report) {
  const assist = report.assistants.find((a) => a.assistant === "conversation");
  return (assist && assist.entity_ids) || [];
}

function lookFirst(entityIds) {
  const kinds = new Set(entityIds.map((e) => e.split(".", 1)[0]));
  const found = Object.keys(REVEALING).filter((k) => kinds.has(k)).map((k) => REVEALING[k]);
  return found.length ? ` Look first at: ${found.join(", ")}.` : "";
}

// Entities with no saved answer. We only read, so we can't say which way they will go.
function undecided(a) {
  if (a.enabled === false || !a.undecided) return "";
  return ` ${a.undecided} not decided yet: Home Assistant settles ${a.undecided === 1 ? "it" : "them"} when the assistant first asks.`;
}

const big = (n, text) => `<div><span class="big">${n}</span> <span class="muted">${text}</span></div>`;
const small = (text) => `<div class="muted small">${text}</div>`;

// One active exposure: what it does and how to change it. Keys come from exposures.py.
function describeExposure(report, key) {
  const [kind, ...rest] = key.split(":");
  const id = rest.join(":");
  if (kind === "assistant") {
    const a = report.assistants.find((x) => x.assistant === id);
    return {
      title: a.label,
      badge: a.enabled ? "On" : "Can't tell if it's on",
      tone: "cloud",
      entities: a.entity_ids,
      what: `${big(a.entity_ids.length, a.entity_ids.length === 1 ? "entity exposed" : "entities exposed")}${small(
        `Their names and states go to ${id === "cloud.alexa" ? "Amazon" : id === "cloud.google_assistant" ? "Google" : "the assistant's company"}.${undecided(a)}`
      )}`,
      todo: `Take away the entities you don't ask it about, or turn it off.${lookFirst(a.entity_ids)}`,
      links: [CHOOSE_ENTITIES, ["Turn it off", "/config/cloud/account"]],
    };
  }
  if (kind === "manual") {
    const names = { alexa: "Amazon Alexa", google_assistant: "Google Assistant", emulated_hue: "Emulated Hue", homekit: "HomeKit Bridge" };
    const ui = report.integrations.some((i) => i.domain === id && !i.yaml && i.entry_count);
    return {
      title: `${names[id] || id} (set up by you)`,
      badge: "On",
      tone: "cloud",
      what: small("We can't read which entities it sees. Without a filter, that can be most of your home."),
      todo: `Check the filter in ${ui ? "its settings" : `<code>${esc(id)}:</code> in configuration.yaml`}.`,
      links: ui ? [integrationLink(id)] : [],
    };
  }
  if (kind === "llm") {
    const agent = report.llm_agents.find((x) => x.entry_id === id);
    const seen = agent.can_control ? assistEntities(report) : [];
    return {
      title: `AI agent: ${agent.title}`,
      badge: agent.can_control ? "Can see and control" : "Sees what you send",
      tone: "cloud",
      entities: seen,
      what: agent.can_control
        ? `${big(seen.length, "entities it can see")}${small("What it sees goes to the company behind it each time you use it. It can also control your home.")}`
        : small("It can't see or control your home by itself. Only what you send it goes to the company behind it. See What you send."),
      todo: agent.can_control
        ? `Expose fewer entities to Assist, or turn off control of Home Assistant in its settings.${lookFirst(seen)}`
        : "Change what your automations send it, or remove it.",
      links: [...(agent.can_control ? [CHOOSE_ENTITIES] : []), integrationLink(agent.domain)],
    };
  }
  if (kind === "voice") {
    const cloudy = report.voice_pipelines.filter(usesCloud);
    const speech = cloudy.some((p) => p.stt_connection === "cloud");
    return {
      title: "Voice assistants",
      badge: "Uses cloud",
      tone: "cloud",
      what: `${cloudy.map(pipelineLine).join("")}${small(
        speech ? "When you talk to it, the recording leaves your home." : "What is said back, or what you ask, leaves your home as text."
      )}`,
      todo: "Choose engines that run at home, such as Whisper for listening and Piper for speaking, or remove an assistant you don't use.",
      links: [["Open voice assistants", "/config/voice-assistants/assistants"]],
    };
  }
  if (kind === "backup") {
    const b = report.backups.find((x) => x.key === id);
    return {
      title: `Backups to ${b.name}`,
      badge: b.encrypted ? "Encrypted" : b.encrypted === false ? "Not encrypted" : "Encryption unknown",
      tone: b.encrypted ? "local" : "cloud",
      what: small(
        b.encrypted
          ? "A full copy of your Home Assistant is stored outside your home. It is encrypted, so whoever stores it needs your key to read it."
          : "A full copy of your Home Assistant, history and passwords included, is stored outside your home. Whoever stores it may be able to read it."
      ),
      todo: b.encrypted ? "Remove this location if a copy at home is enough. Keep your encryption key somewhere else." : "Turn on encryption for this location.",
      links: [["Open backup settings", "/config/backup/settings"]],
    };
  }
  if (kind === "remote") {
    const r = report.remote_access;
    const ways = [
      ...(r.nabu_casa_remote_ui ? ["Home Assistant Cloud remote access is on."] : []),
      ...(r.external_url_set ? ["An internet address is set for your Home Assistant. We can't tell whether it can be reached."] : []),
    ];
    return {
      wayIn: true,
      title: "Remote access",
      badge: "On",
      tone: "cloud",
      what: small(`${ways.join(" ")} Anyone with a password can sign in from anywhere.`),
      todo: "Turn it off if you only use Home Assistant at home. If you keep it, turn on multi-factor sign-in for every user.",
      links: [
        ...(r.nabu_casa_remote_ui ? [["Turn it off", "/config/cloud/account"]] : []),
        ...(r.external_url_set ? [["Open network settings", "/config/network"]] : []),
        ["Multi-factor sign-in", "/profile/security"],
      ],
    };
  }
  if (kind === "incoming") {
    const tool = report.incoming.find((x) => x.domain === id);
    const seen = tool.assist_only ? assistEntities(report) : [];
    return {
      wayIn: true,
      title: `Outside AI tools: ${tool.name}`,
      badge: "Can connect",
      tone: "cloud",
      entities: seen,
      what: `${tool.assist_only ? big(seen.length, "entities they can see") : ""}${small(
        `${tool.assist_only ? "" : "We can't tell how much they can see. Assume all of it. "}AI tools you connect can read your home through this, and send it to their company.`
      )}`,
      todo: `Connect only AI tools you trust, and remove this if you no longer use it.${
        tool.assist_only ? ` Expose fewer entities to Assist to show them less.${lookFirst(seen)}` : ""
      }`,
      links: [...(tool.assist_only ? [CHOOSE_ENTITIES] : []), integrationLink(id)],
    };
  }
  return {
    wayIn: true,
    title: "Long-lived access tokens",
    badge: "In use or forgotten",
    tone: "cloud",
    what: `${big(report.access_tokens, report.access_tokens === 1 ? "token" : "tokens")}${small(
      "Whatever holds one can read and do what its user can, for years, without a password."
    )}`,
    todo: "Delete any you don't recognise, near the bottom of the page. You see only your own there. Other users see theirs.",
    links: [["Open your tokens", "/profile/security"]],
  };
}

function usesCloud(p) {
  return [p.stt_connection, p.tts_connection, p.conversation_connection].includes("cloud");
}

function pipelineLine(p) {
  const where = (engine, c) => (!engine ? "not set" : ["cloud", "local"].includes(c) ? c : "unknown");
  return `<div class="small"><strong>${esc(p.name)}</strong>: listening ${where(p.stt_engine, p.stt_connection)}, speaking ${where(
    p.tts_engine, p.tts_connection
  )}, answering ${where(p.conversation_engine, p.conversation_connection)}</div>`;
}

// What was checked and is off, or doesn't leave the home by itself.
function quietExposures(report, active) {
  const rows = [];
  const add = (key, title, badge, what, extra = {}) =>
    rows.push({ key, title, badge, tone: "local", what: small(what), ...extra });

  for (const a of report.assistants) {
    if (a.assistant === "conversation") {
      add(a.assistant, "Assist", "At home", `${a.entity_ids.length} entities exposed. They stay at home, unless an AI agent or a cloud voice above uses them.${undecided(a)}`, {
        entities: a.entity_ids,
        links: [CHOOSE_ENTITIES],
      });
    } else if (!active.has(`assistant:${a.assistant}`)) {
      const open = undecided(a);
      add(a.assistant, a.label, a.enabled === false ? "Off" : open ? "Not decided yet" : "Nothing exposed", open ? `Nothing exposed so far.${open}` : "Sends nothing.");
    }
  }
  if (!report.llm_agents.length) add("llm", "AI agents", "None", "No AI agents found.");
  for (const agent of report.llm_agents) {
    if (!active.has(`llm:${agent.entry_id}`)) {
      add(`llm:${agent.entry_id}`, `AI agent: ${agent.title}`, "At home", "Runs on your own network.", { links: [integrationLink(agent.domain)] });
    }
  }
  const voices = report.voice_pipelines.filter((p) => !usesCloud(p));
  if (voices.length) {
    const unsure = voices.some((p) => [["stt_engine", "stt_connection"], ["tts_engine", "tts_connection"], ["conversation_engine", "conversation_connection"]].some(([e, c]) => p[e] && p[c] !== "local"));
    add("voices", "Voice assistants", unsure ? "No cloud found" : "At home", "", { what: voices.map(pipelineLine).join("") });
  }
  if (!active.has("remote")) {
    const known = (report.remote_access || {}).nabu_casa_remote_ui !== null;
    add("remote", "Remote access", known ? "Off" : "Unknown", known ? "No way in from the internet is set up in Home Assistant." : "Couldn't read Home Assistant Cloud's settings.", known ? {} : { tone: "neutral" });
  }
  if (report.backups === null) {
    add("backups", "Backups", "Unknown", "Couldn't read backup settings.", { tone: "neutral" });
  } else {
    const home = report.backups.filter((b) => !b.off_site);
    add("backups", "Backups at home", home.length ? "At home" : "None", home.map((b) => `${esc(b.name)}: ${b.encrypted ? "encrypted" : b.encrypted === false ? "not encrypted" : "encryption unknown"}`).join("<br>") || "No automatic backups at home.");
  }
  if (!(report.incoming || []).length) add("incoming", "Outside AI tools", "None", "Nothing lets outside AI tools connect.");
  if (report.access_tokens === null || report.access_tokens === undefined) {
    add("tokens", "Long-lived access tokens", "Unknown", "Couldn't count them.", { tone: "neutral" });
  } else if (!report.access_tokens) {
    add("tokens", "Long-lived access tokens", "None", "No tokens exist.");
  }
  const phones = report.companion_devices;
  add(
    "phones",
    "Companion apps",
    phones.some((d) => d.sends_location) ? "Location" : phones.length ? "No location" : "None",
    phones.length
      ? `What these send comes to your own Home Assistant.<br>${phones
          .map((d) => `${esc(d.title)}: ${d.sensor_count} sensors${d.sends_location ? ", location" : ""}${d.via_cloud_relay ? ", passed on by Home Assistant Cloud" : ""}`)
          .join("<br>")}`
      : "No Companion apps registered.",
    phones.length ? { todo: "Turn sensors off in the app on each phone, under Settings, Companion app, Manage sensors." } : {}
  );
  add("recorder", "Recorder", "At home", `${report.recorder_keep_days ?? "An unknown number of"} days of history kept on this machine.`);
  return rows;
}

const DNS_LABELS = {
  home_assistant: "Matched",
  matched: "Matched",
  one_of: "One of these",
  likely: "Likely",
  possibly: "Possibly",
  not_set_up: "Not installed",
  not_identified: "Not identified",
};

const DNS_TONES = {
  home_assistant: "local",
  matched: "local",
};

const DNS_ORDER = ["possibly", "likely", "one_of", "matched", "home_assistant"];
// Least certain first.
const DNS_GUESS = ["possibly", "one_of", "likely"];
const DNS_UNKNOWN = new Set(["not_identified", "not_set_up"]);

// Why an address was looked up for an integration that isn't installed. Says only what is known.
function whyNotHere(r) {
  const last = fmtDay(r.last);
  if (r.removed_on) {
    const gone = `You removed it on ${fmtDay(r.removed_on)}`;
    if (r.last < r.removed_on) return `${gone}. The last lookup was on ${last}, before that. Nothing to do.`;
    if (r.last === r.removed_on) return `${gone}, and the lookups stopped the same day. Nothing to do.`;
    return r.quiet
      ? `${gone}. The last lookup was on ${last}, and they have stopped since. Nothing to do.`
      : `${gone}, but it was still looked up on ${last}. Something else may be using it, such as an add-on.`;
  }
  return r.quiet
    ? `The last lookup was on ${last}, and they have stopped since. Nothing to do.`
    : `Last looked up on ${last}. Something else may be using it, such as an add-on.`;
}

// How many lookups are waiting for the user, for the tab's label.
function dnsOpen(dns) {
  const n = dns.rows.filter((r) => r.alert).length;
  return n ? ` (${n})` : "";
}

const KIND_LABELS = {
  automation: "Automation",
  script: "Script",
  helper: "Helper",
  dashboard: "Dashboard",
  alert: "Alert",
  intent: "Voice command",
  agent: "AI instructions",
};

// How many automation alerts are waiting for the user, for the tab's label.
function automationsOpen(a) {
  const n = ((a && a.log) || []).filter((e) => e.open).length;
  return n ? ` (${n})` : "";
}

function sentLine(change, labels) {
  const what = change.after.length
    ? listOr(change.after.map((c) => (labels[c] || c).toLowerCase()), "and")
    : "something we can't see";
  return change.to === "unknown"
    ? `${esc(what)}, but we can't tell where`
    : `${esc(what)} to ${esc(change.name)}`;
}

function listOr(names, word = "or") {
  const shown = names.slice(0, 3);
  if (names.length > 3) return `${shown.join(", ")} ${word} ${names.length - 3} more`;
  return names.length > 1 ? `${shown.slice(0, -1).join(", ")} ${word} ${shown[shown.length - 1]}` : shown[0];
}

function fmtDay(day) {
  const d = new Date(`${day}T12:00:00`);
  return Number.isNaN(d.getTime())
    ? String(day ?? "")
    : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function everyDays(days) {
  return days === 1 ? "once a day" : days === 7 ? "once a week" : `every ${days} days`;
}

function medalStatus(m) {
  if (!m.last_attempt) return "The first download is within ten minutes.";
  const next = m.next ? ` Next: ${fmtDate(m.next)}.` : "";
  const when = fmtDate(m.last_attempt);
  const results = {
    updated: `Last download: ${when}. New medals arrived.${next}`,
    unchanged: `Last download: ${when}. Nothing had changed.${next}`,
    failed: `Last tried: ${when}. The site couldn't be reached. It tries again the next day.${next}`,
    rejected: `Last tried: ${when}. The file didn't pass its signature check, so it was ignored.${next}`,
  };
  return results[m.last_result] || `Last tried: ${when}.`;
}

function networkNote(report) {
  const on = [];
  if (report && report.live_medals) on.push("the medal download from the internet");
  if (report && report.sharing) on.push("DNS community sharing (see the Sharing tab)");
  if (report && report.dns) on.push("reading your DNS server on your local network");
  return on.length
    ? `Read-only · network calls you turned on: ${on.join(", and ")} (turn off in the integration's options)`
    : "Read-only · makes no network calls";
}

function buildMarkdown(report) {
  const labels = report.category_labels || {};
  const lines = [];
  lines.push("# Privacy Data Map report", "");
  lines.push(`Scanned: ${report.scanned_at} · Home Assistant ${report.ha_version}`, "");
  const s = report.summary;
  lines.push(
    `- Integrations: ${s.integrations} (${s.local} local, ${s.cloud} cloud, ${s.unknown} unknown)`,
    `- Data categories leaving the home: ${
      s.categories_leaving.map((c) => labels[c] || c).join(", ") || "none"
    }`,
    `- Entities exposed to assistants: ${s.exposed_entities}`,
    ""
  );
  lines.push("## Record of processing", "");
  lines.push(
    "| Integration | Connection | Personal data | Recipient · region (vendor's own statements) | Evidence |",
    "| --- | --- | --- | --- | --- |"
  );
  for (const i of report.integrations) {
    lines.push(
      `| ${i.name} (\`${i.domain}\`${i.custom ? ", custom" : ""}) | ${
        CONNECTION_LABELS[i.connection] || i.connection
      }${i.note ? ` (${i.note})` : ""} | ${
        [...i.categories.map((c) => labels[c] || c), ...(i.receives ? ["depends on what you send it"] : [])].join(", ") || "-"
      } | ${
        i.connection === "cloud" && i.leaves_home !== false ? (i.your_setup ? "Depends on your setup" : kbText(i.kb)) : "-"
      } | ${EVIDENCE_LABELS[i.evidence] || i.evidence} |`
    );
  }
  lines.push("", "## Exposures", "");
  for (const a of report.assistants) {
    lines.push(
      `- ${a.label}: ${a.enabled === false ? "off" : "on"}, ${a.entity_ids.length} entities exposed${a.enabled !== false && a.undecided ? `, ${a.undecided} not decided yet` : ""}`
    );
  }
  for (const agent of report.llm_agents) {
    // The integration's name: people write their own titles, and this file gets passed on.
    const known = report.integrations.find((i) => i.domain === agent.domain);
    lines.push(`- LLM agent ${known ? known.name : agent.domain}: ${agent.can_control ? "can control the home" : "no control"}`);
  }
  for (const [n, p] of report.voice_pipelines.entries()) {
    lines.push(
      `- Voice pipeline ${n + 1}: speech to text ${p.stt_connection || "unknown"}, text to speech ${
        p.tts_connection || "unknown"
      }`
    );
  }
  for (const tool of report.incoming || []) {
    lines.push(`- Outside AI tools can connect through ${tool.name}: ${tool.assist_only ? "only what is exposed to Assist" : "how much they see is unknown"}`);
  }
  if (report.access_tokens) lines.push(`- Long-lived access tokens: ${report.access_tokens}`);
  const r = report.remote_access || {};
  lines.push(`- Home Assistant Cloud remote UI: ${r.nabu_casa_remote_ui ? "on" : "off"}`);
  if (report.backups) {
    for (const b of report.backups) {
      lines.push(`- Backup to ${b.name}: ${b.off_site ? "off-site" : "local"}, ${b.encrypted ? "encrypted" : "not encrypted"}`);
    }
  }
  lines.push(
    `- Companion apps sending location: ${report.companion_devices.filter((d) => d.sends_location).length}`,
    `- Recorder keeps: ${report.recorder_keep_days ?? "unknown"} days`,
    "",
    "Generated by Privacy Data Map. Not legal advice."
  );
  return lines.join("\n") + "\n";
}

const STYLES = `
  :host { display: block; background: var(--primary-background-color); color: var(--primary-text-color);
    min-height: 100vh; font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  .toolbar { display: flex; align-items: center; height: var(--header-height, 56px); padding: 0 12px;
    background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff);
    font-size: 20px; gap: 4px; box-sizing: border-box; }
  .toolbar .title { margin-left: 8px; }
  .content { max-width: 1280px; margin: 0 auto; padding: 24px 16px 48px; display: flex; flex-direction: column; gap: 16px; box-sizing: border-box; }
  header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 12px; }
  h1 { margin: 0 0 4px; font-size: 24px; font-weight: 500; }
  h2 { margin: 0 0 8px; font-size: 17px; font-weight: 500; }
  p { margin: 0; }
  .muted { color: var(--secondary-text-color); }
  .small { font-size: 13px; }
  .ok { color: var(--success-color, #2e7d32); }
  .warn { color: var(--error-color, #b71c1c); }
  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
  button { font: inherit; font-size: 14px; min-height: 40px; padding: 0 16px; border-radius: 8px; cursor: pointer;
    border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  button:disabled { opacity: .6; cursor: default; }
  button.link { border: none; background: none; color: var(--primary-color); padding: 0; min-height: 32px; align-self: flex-start; }
  .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
    border: 1px solid var(--divider-color); padding: 16px; box-sizing: border-box; }
  .card.flush { padding: 0; overflow: hidden; }
  .card.error { border-color: var(--error-color); }
  .banner { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
    border-color: var(--warning-color, #ffa000); }
  .banner ul { margin: 6px 0 0; padding-left: 20px; }
  .learned { border-color: var(--warning-color, #ffa000); }
  .learned-head { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }
  .learned h2, .learned h3, .learned p { margin: 0; }
  .learned p { margin-top: 6px; }
  .learned h3 { margin-top: 16px; font-size: 15px; }
  .learned ul { margin: 6px 0 0; padding-left: 20px; }
  .learned li { overflow-wrap: anywhere; }
  .needs-review h2, .needs-review p { margin: 0; }
  .needs-review p { margin-top: 4px; max-width: 80ch; }
  .needs-review ul { list-style: none; margin: 12px 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: 8px; }
  .needs-review li a { display: block; padding: 8px 14px; border: 1px solid var(--divider-color); border-radius: 8px; color: var(--primary-color); text-decoration: none; }
  .needs-review li a:hover { text-decoration: underline; }
  .needs-review li a:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .details td { background: var(--secondary-background-color); }
  .details a { color: var(--primary-color); }
  .answers { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 8px 32px; }
  .answers h3 { margin: 4px 0 6px; font-size: 14px; }
  .answers dl { margin: 0; }
  .answers dl > div { padding: 6px 0; border-top: 1px solid var(--divider-color); font-size: 13px; }
  .answers dt { color: var(--secondary-text-color); }
  .answers dd { margin: 2px 0 0; overflow-wrap: anywhere; }
  .answers + p { margin-top: 10px; max-width: 90ch; }
  /* The table scrolls sideways on a phone. This stays in view. */
  @media (max-width: 870px) { .details-in { position: sticky; left: 16px; width: calc(100vw - 68px); } }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
  .tile { display: flex; flex-direction: column; gap: 4px; }
  .label { font-size: 13px; color: var(--secondary-text-color); font-weight: 500; }
  .big { font-size: 28px; font-weight: 600; }
  .bar { display: flex; height: 8px; border-radius: 4px; overflow: hidden; margin-top: 6px; background: var(--divider-color); }
  .bar .local { background: var(--success-color, #2e7d32); }
  .bar .cloud { background: var(--warning-color, #ef6c00); }
  .tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--divider-color); }
  .tab { border: none; border-bottom: 2px solid transparent; border-radius: 0; background: none; color: var(--secondary-text-color); }
  .tab.active { color: var(--primary-text-color); border-bottom-color: var(--primary-color); font-weight: 500; }
  .section-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; padding: 16px 16px 8px; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip { min-height: 32px; padding: 0 12px; border-radius: 16px; font-size: 13px; }
  .chip.selected { background: var(--primary-text-color); color: var(--card-background-color); }
  .scroll { overflow-x: auto; }
  .dns-intro { padding: 0 16px 12px; display: flex; flex-direction: column; gap: 6px; }
  .host { overflow-wrap: anywhere; min-width: 150px; }
  .attention { border-color: var(--warning-color, #ffa000); }
  .dns-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  button.small-btn { min-height: 32px; padding: 0 12px; font-size: 13px; }
  button.inline { display: inline; min-height: 0; font-size: inherit; }
  button.name-link { text-align: left; font-weight: 500; min-height: 0; }
  .likely { margin-top: 6px; }
  .tag.maybe { background: none; border: 1px dashed var(--divider-color); }
  .change + .change { margin-top: 6px; }
  .foot { padding-top: 12px; border-top: 1px solid var(--divider-color); }
  .report { margin-top: 8px; max-width: 60ch; }
  .report a { color: var(--primary-color); }
  table { width: 100%; min-width: 860px; border-collapse: separate; border-spacing: 0; font-size: 14px; }
  th, td { text-align: left; vertical-align: top; padding: 12px 16px; border-bottom: 1px solid var(--divider-color); }
  thead th { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--secondary-text-color); font-weight: 600; }
  tbody tr:last-child th, tbody tr:last-child td { border-bottom: none; }
  th[scope=row] { font-weight: 400; }
  .name { font-weight: 500; }
  .num { text-align: right; }
  .pill { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 500; white-space: nowrap;
    background: var(--secondary-background-color); color: var(--primary-text-color); }
  .pill.cloud { background: rgba(239,108,0,.16); }
  .pill.local, .pill.ev-observed { background: rgba(46,125,50,.16); }
  .pill.ev-setup { background: rgba(2,119,189,.14); }
  .pill.unknown, .pill.ev-unknown { background: rgba(183,28,28,.14); }
  .recipient { min-width: 220px; max-width: 340px; }
  .recipient .small { margin-top: 2px; }
  .recipient a { color: var(--primary-color); }
  .pill.medal-gold { background: rgba(196, 152, 18, 0.32); color: var(--primary-text-color); font-size: 11px; }
  .pill.medal-silver { background: rgba(120, 136, 155, 0.32); color: var(--primary-text-color); font-size: 11px; }
  .pill.medal-bronze { background: rgba(176, 104, 46, 0.32); color: var(--primary-text-color); font-size: 11px; }
  a.pill-link { text-decoration: none; cursor: pointer; }
  a.pill-link:hover { text-decoration: underline; text-underline-offset: 2px; }
  a.pill-link:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .pill.medal-disputed { background: rgba(var(--rgb-error-color, 219, 68, 55), 0.15); color: var(--primary-text-color); font-size: 11px; }
  .pill.kb-draft { background: rgba(var(--rgb-warning-color, 255, 166, 0), 0.15); color: var(--primary-text-color); font-size: 11px; }
  .pill.kb-warn { background: rgba(var(--rgb-error-color, 219, 68, 55), 0.15); color: var(--primary-text-color); font-size: 11px; }
  .tag { display: inline-block; margin: 0 4px 4px 0; padding: 2px 8px; border-radius: 6px; font-size: 12px;
    background: var(--secondary-background-color); }
  button.switch { display: inline-flex; align-items: center; gap: 8px; border: none; background: none; padding: 0 4px; min-height: 36px;
    color: var(--primary-text-color); font-size: 13px; }
  .switch-word { font-size: 14px; color: var(--secondary-text-color); }
  .track-sw { box-sizing: border-box; width: 48px; height: 28px; border-radius: 14px; border: 2px solid var(--secondary-text-color); position: relative; }
  .thumb { position: absolute; top: 4px; left: 4px; width: 16px; height: 16px; border-radius: 50%; background: var(--secondary-text-color);
    transition: left .15s; font-size: 13px; font-weight: 700; line-height: 20px; text-align: center; }
  .switch[aria-checked=true] .switch-word { color: var(--primary-text-color); font-weight: 700; }
  .switch[aria-checked=true] .track-sw { background: #2e7d32; border-color: #2e7d32; }
  .switch[aria-checked=true] .thumb { top: 2px; left: 22px; width: 20px; height: 20px; background: #fff; color: #2e7d32; }
  .ex.is-on { border-color: #2e7d32; box-shadow: inset 4px 0 0 #2e7d32; background: rgba(46, 125, 50, .07); }
  .helps { font-weight: 500; }
  .switch:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 10px; }
  .consent { border: 1px solid var(--primary-color); border-radius: 10px; padding: 14px 16px; margin: 12px 0; }
  .consent h3 { margin-top: 0; }
  .consent-all { margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--divider-color); }
  .consent-all p { margin: 10px 0; }
  .consent-all ul { margin: 0; padding-left: 20px; }
  .consent-all .sent { padding: 10px; border-radius: 8px; background: var(--secondary-background-color); }
  .consent-all a { color: var(--primary-color); }
  .rows { display: flex; flex-direction: column; margin-top: 10px; }
  .exposure { display: grid; grid-template-columns: minmax(180px, 1fr) minmax(240px, 2fr) minmax(260px, 2fr); gap: 8px 24px;
    padding: 14px 0; border-top: 1px solid var(--divider-color); }
  .exposure .name { margin-bottom: 4px; overflow-wrap: anywhere; }
  .exposure.accepted .big { font-size: 18px; }
  .section-head.bare { padding: 0; }
  h3 { margin: 20px 0 2px; font-size: 16px; }
  @media (max-width: 870px) { .exposure { grid-template-columns: 1fr; } }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin-top: 12px; }
  .ex { border: 1px solid var(--divider-color); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 6px; }
  .ex-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .parts > div { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .parts h3 { margin: 6px 0 0; font-size: 14px; }
  .ex-head.wraps { flex-wrap: wrap; }
  .ex-controls { display: flex; align-items: center; gap: 8px; margin-left: auto; }
  .ex select, .ex input[type=number] { min-height: 36px; box-sizing: border-box; padding: 4px 8px; border-radius: 8px; font: inherit; font-size: 16px;
    border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  .ex input[type=number] { width: 72px; margin: 0 4px; }
  .ex select:focus-visible, .ex input:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .ex a { color: var(--primary-color); }
  .ex .big { font-size: 22px; }
  .list { margin: 4px 0 0; padding-left: 18px; max-height: 220px; overflow: auto; font-size: 12px; overflow-wrap: anywhere; }
  .cat { display: flex; flex-direction: column; gap: 6px; margin-top: 12px; font-size: 14px; }
  .cat-head { display: flex; justify-content: space-between; gap: 8px; }
  .track { height: 8px; border-radius: 4px; background: var(--divider-color); }
  .track span { display: block; height: 8px; border-radius: 4px; background: var(--primary-color); }
  .sent { font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; }
  .request { margin: 8px 0; padding: 10px; border-radius: 8px; background: var(--secondary-background-color); }
  .check { margin: 8px 0; padding-left: 20px; display: flex; flex-direction: column; gap: 8px; font-size: 14px; max-width: 80ch; }
  .check a { color: var(--primary-color); }
  footer { text-align: center; padding-top: 8px; }
`;

customElements.define("privacy-data-map-panel", PrivacyDataMapPanel);
