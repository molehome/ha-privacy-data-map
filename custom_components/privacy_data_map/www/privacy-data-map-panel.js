// Privacy Data Map sidebar panel.
// Plain web component: no external libraries and no network requests other
// than Home Assistant's own websocket connection.

const CONNECTION_LABELS = {
  cloud: "Cloud",
  local: "Local",
  internal: "Internal",
  unknown: "Unknown",
};

const EVIDENCE_LABELS = {
  declared: "Declared",
  setup: "From your setup",
  observed: "Observed",
  unknown: "Unknown",
};

const EVIDENCE_HELP = {
  declared: "The integration's own manifest says how it connects. Nothing has watched your network.",
  setup: "Your configuration decides this, for example the cloud API is selected or sharing is turned on.",
  observed: "Your DNS server saw Home Assistant look up an address this integration is known to use. It shows the address was asked for, not what was sent.",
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

const MEDAL_LABELS = { gold: "★ Gold", silver: "★ Silver", bronze: "★ Bronze", disputed: "Disputed" };

function medalLabel(kb) {
  return MEDAL_LABELS[kb.medal] || "Needs review";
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
      : `Checked by people against the sources.${asOf}`;
    badges.push(medalPill(`medal-${esc(kb.medal)}`, MEDAL_LABELS[kb.medal], title, kb.review_url));
  } else {
    badges.push(medalPill("kb-draft", "Needs review",
      "Drafted from the vendor's own published policy. No person has checked it yet.", kb.review_url));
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
  return `<div class="name">${esc(kb.vendor)}</div>
    ${controller ? `<div class="small">${esc(clip(controller.name, 80))}${
      controller.country && controller.country !== "Not stated" ? ` (${esc(controller.country)})` : ""
    }</div>` : ""}
    <div class="small">${esc(where)}</div>
    ${kb.region ? `<div class="small muted">${esc(regionNote(kb))}</div>` : ""}
    <div class="small">${kbBadge(kb)} <span class="muted">Checked ${esc(kb.last_checked)}</span>${link}</div>`;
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
    } else if (action === "close-summary") {
      this._fetch("dns_close_summary");
    } else if (action === "toggle") {
      const key = el.dataset.value;
      if (this._open.has(key)) this._open.delete(key);
      else this._open.add(key);
      this._render();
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
          ? this._renderSharing(data.sharing)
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
              Read-only: nothing here changes your setup.</p>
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
    const exposures = countExposures(report);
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
        <span class="big">${exposures}</span>
        <span class="muted small">Assistants, AI agents and tools, remote access, off-site backups</span>
      </div>
      <div class="card tile">
        <span class="label">Unknown connection</span>
        <span class="big ${s.unknown ? "warn" : ""}">${s.unknown}</span>
        <span class="muted small">Integrations that don't say how they connect</span>
      </div>
    </div>`;
  }

  _renderTabs() {
    const tab = (id, label) =>
      `<button class="tab ${this._tab === id ? "active" : ""}" data-action="tab" data-value="${id}">${label}</button>`;
    return `<nav class="tabs">${tab("record", "Record of processing")}${tab(
      "exposures",
      "Exposures"
    )}${this._data && this._data.dns ? tab("dns", `DNS lookups${dnsOpen(this._data.dns)}`) : ""}${tab(
      "automations",
      `What you send${automationsOpen(this._data && this._data.automations)}`
    )}${
      this._data && this._data.sharing ? tab("sharing", "Sharing") : ""
    }</nav>`;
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
            ? `${i.kb ? kbCell(i.kb) : "Not in knowledge base yet"}${
                i.note ? `<div class="small note">${esc(i.note)}</div>` : ""
              }`
            : i.connection === "unknown"
            ? `Unknown${i.note ? `<div class="small">${esc(i.note)}</div>` : ""}`
            : (report.incoming || []).some((t) => t.domain === i.domain)
            ? "Open to the AI tools you connect. See Exposures"
            : `Stays in your home${i.note ? `<div class="small">${esc(i.note)}</div>` : ""}${
                i.kb ? `<div class="small">Vendor: ${esc(i.kb.vendor)}</div>` : ""
              }`
        }</td>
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
      </tr>`
      )
      .join("");
    return `<section class="card flush">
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
    return `${summary ? this._renderDnsSummary(summary, learning) : ""}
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
    ${this._dnsFold("dns-not-set-up", "Not set up here", notSetUp,
      `We know which integration uses these addresses, but you don't have it set up. Usually it's one you removed or ignored,
        and there is nothing to do. Each leaves this list after 30 days without a lookup.
        If the last one is recent, something may still be using it, such as an add-on.`)}`;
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
    const rest = a.total - a.rows.length;
    return `<section class="card flush">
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
    </section>
    <section class="card flush">
      <div class="section-head"><h2>Changes since then</h2>${
        a.log.length ? `<button data-action="automations-clear">Clear the list</button>` : ""
      }</div>
      ${
        log
          ? `<div class="scroll"><table><thead><tr><th scope="col">When</th><th scope="col">Set up by you</th><th scope="col">What happened</th>
              <th scope="col">What it sends now</th><th scope="col">Alert</th></tr></thead><tbody>${log}</tbody></table></div>`
          : `<div class="dns-intro muted">Nothing yet. You are told once when something is added or edited so that it sends something new, or sends it somewhere new.</div>`
      }
    </section>`;
  }

  _renderSharing(s) {
    const pair = (p) => {
      const [domain, integration] = String(p).split("|");
      return `<code>${esc(domain)}</code> used by <code>${esc(integration)}</code>`;
    };
    const kinds = { health: "Health report", answer: "Answer, as a hash", name: "Answer, by name" };
    const results = { sent: "Sent", refused: "Not accepted", failed: "Not delivered, will try again", sending: "Interrupted: it may have been sent" };
    const state = (on) => `<span class="pill ${on ? "cloud" : "neutral"}">${on ? "On" : "Off"}</span>`;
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
    return `<section class="card">
      <h2>Sharing with the project</h2>
      <p class="muted small">Optional, and off unless you turn it on in Settings → Devices &amp; services → Privacy Data Map → Configure.
        Nothing here is sent while a switch is off.</p>
      <div class="grid">
        <div class="ex"><div class="ex-head"><strong>Weekly health report</strong>${state(s.health_on)}</div>
          <div class="small">${
            s.health_on
              ? s.health_due
                ? `Next one: ${esc(fmtDate(s.health_due))}`
                : "The first one is being planned, for an hour or more from now."
              : "Whether Privacy Data Map works here, in totals."
          }</div>
          <div class="small"><strong>Used only</strong> to find and fix the DNS servers and Home Assistant versions it fails on, to decide whether
            learning from reloads is accurate enough to keep, and to decide when a feature is ready to leave beta.</div>
          <div class="small muted">${s.health_on ? "What it would say now:" : "What it would say:"}</div>
          ${s.health ? `<pre class="sent">${esc(JSON.stringify(s.health, null, 1))}</pre>` : `<p class="muted small">Ready a few minutes after Home Assistant starts.</p>`}</div>
        <div class="ex"><div class="ex-head"><strong>Shared answers</strong>${state(s.answers_on)}</div>
          <div class="small">Which integration uses an address nobody could identify. Sent as a hash, one at a time.</div>
          <div class="small"><strong>Used only</strong> to add the address to the data every home gets. That happens automatically once ten
            homes agree, and is public, but never says who sent it.</div>
          <div class="small muted">${s.answers_on ? "Found here:" : "Could be shared:"}</div><div class="small">${found}</div></div>
      </div>
    </section>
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
          match an entry here, or a daily medal update if you turned those on. With everything off, there should be none.</li>
        <li><strong>Read the code you are running.</strong> Everything sent goes through
          <a href="${esc(s.code_url)}" target="_blank" rel="noopener noreferrer">one file</a>, and the project's tests fail if any field is added.</li>
      </ul>
      <p class="muted small">What the site keeps is the one thing you can't check from here. It tells you after each message, and its code is public too.</p>
    </section>`;
  }

  _renderDnsSummary(summary, learning) {
    const c = summary.counts || {};
    const known = (c.matched || 0) + (c.home_assistant || 0);
    const guess = (c.likely || 0) + (c.possibly || 0) + (c.one_of || 0);
    const none = c.not_identified || 0;
    const gone = c.not_set_up || 0;
    return `<div class="card banner">
      <div class="banner-text"><strong>Learning has finished</strong>
        <p>In ${learning.days_needed} days Home Assistant looked up ${summary.domains} domains: ${known} matched,
          ${guess} likely, ${none} not identified${gone ? `, ${gone} from integrations that aren't set up here` : ""}.${
            summary.says_local ? ` ${summary.says_local} came from integrations that say they are local.` : ""
          } This is now the baseline, so check the list below for anything that shouldn't be normal.</p></div>
      <button data-action="close-summary">Close</button>
    </div>`;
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
          <div class="small muted">${esc(r.reason)}</div>${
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
    const cards = [];

    for (const a of report.assistants) {
      const key = `assistant:${a.assistant}`;
      const state =
        a.enabled === false ? "Off" : a.enabled === null ? "Unknown" : "On";
      const open = this._open.has(key);
      cards.push(
        card(
          a.label,
          state,
          a.enabled === false || a.assistant === "conversation" ? "neutral" : "cloud",
          `<span class="big">${a.entity_ids.length}</span> <span class="muted">entities exposed</span>`,
          a.assistant === "conversation"
            ? "Seen by Assist, and by any LLM agent allowed to control the home."
            : "Exposed states are sent to the assistant's company.",
          a.entity_ids.length
            ? `<button class="link" data-action="toggle" data-value="${esc(key)}">${
                open ? "Hide" : "Show"
              } entities</button>${
                open
                  ? `<ul class="list">${a.entity_ids
                      .map((e) => `<li><code>${esc(e)}</code></li>`)
                      .join("")}</ul>`
                  : ""
              }`
            : ""
        )
      );
    }

    if (report.manual_assistants.length) {
      cards.push(
        card(
          "Assistants set up in YAML",
          "Check",
          "cloud",
          `<span class="muted">${esc(report.manual_assistants.join(", "))}</span>`,
          "Exposure for these is set in configuration files, which this panel can't read."
        )
      );
    }

    const conversationCount =
      (report.assistants.find((a) => a.assistant === "conversation") || {})
        .entity_ids?.length || 0;
    if (report.llm_agents.length) {
      for (const agent of report.llm_agents) {
        const athome = staysHome(report, agent.domain);
        cards.push(
          card(
            `LLM agent: ${agent.title}`,
            agent.can_control ? "Can control" : "No control",
            athome ? "local" : "cloud",
            agent.can_control
              ? `<span class="big">${conversationCount}</span> <span class="muted">entities it can see</span>`
              : `<span class="muted">Sees only what you send it</span>`,
            `${athome ? "Runs on your own network · " : ""}${esc(agent.domain)} · ${agent.agent_entities.length} agent ${
              agent.agent_entities.length === 1 ? "entity" : "entities"
            }`
          )
        );
      }
    } else {
      cards.push(
        card("LLM agents", "None", "local", `<span class="muted">No LLM agents found</span>`, "")
      );
    }

    for (const p of report.voice_pipelines) {
      const where = (engine, c) =>
        !engine ? "not set" : c === "cloud" ? "cloud" : c === "local" ? "local" : "unknown";
      const anyCloud = [p.stt_connection, p.tts_connection, p.conversation_connection].includes(
        "cloud"
      );
      cards.push(
        card(
          `Voice pipeline: ${p.name}`,
          anyCloud ? "Uses cloud" : "Local",
          anyCloud ? "cloud" : "local",
          `<div class="small">Speech to text: <strong>${esc(where(p.stt_engine, p.stt_connection))}</strong></div>
           <div class="small">Text to speech: <strong>${esc(where(p.tts_engine, p.tts_connection))}</strong></div>
           <div class="small">Conversation: <strong>${esc(where(p.conversation_engine, p.conversation_connection))}</strong></div>`,
          "Recorded speech leaves the house when speech-to-text runs in a cloud."
        )
      );
    }

    const remote = report.remote_access || {};
    const nabu = remote.nabu_casa_remote_ui;
    cards.push(
      card(
        "Remote access",
        nabu ? "On" : nabu === false ? "Off" : "Unknown",
        nabu ? "cloud" : "local",
        `<div class="small">Home Assistant Cloud remote UI: <strong>${
          nabu ? "on" : nabu === false ? "off" : "unknown"
        }</strong></div>
         <div class="small">External URL set: <strong>${remote.external_url_set ? "yes" : "no"}</strong></div>`,
        "A way into your home from the internet."
      )
    );

    if (report.backups === null) {
      cards.push(card("Backups", "Unknown", "neutral", `<span class="muted">Couldn't read backup settings</span>`, ""));
    } else {
      const off = report.backups.filter((b) => b.off_site);
      const allEnc = report.backups.length && report.backups.every((b) => b.encrypted);
      cards.push(
        card(
          "Backups",
          report.backups.length ? (allEnc ? "Encrypted" : "Check encryption") : "None",
          off.length ? (allEnc ? "local" : "cloud") : "local",
          `<span class="big">${report.backups.length}</span> <span class="muted">locations · ${off.length} off-site</span>`,
          report.backups
            .map(
              (b) =>
                `${esc(b.agent_id)}: ${b.off_site ? "off-site" : "local"}, ${
                  b.encrypted ? "encrypted" : b.encrypted === false ? "not encrypted" : "unknown"
                }`
            )
            .join("<br>") || "No automatic backups configured."
        )
      );
    }

    for (const tool of report.incoming || []) {
      const exposed = (report.assistants.find((a) => a.assistant === "conversation") || {}).entity_ids?.length || 0;
      cards.push(
        card(
          `Outside AI tools: ${tool.name}`,
          "Can connect",
          "cloud",
          tool.assist_only
            ? `<span class="big">${exposed}</span> <span class="muted">entities they can see</span>`
            : `<span class="muted">We can't tell how much they can see. Assume all of it.</span>`,
          tool.assist_only
            ? "AI tools you connect can read what is exposed to Assist, and send it to their company."
            : "AI tools you connect can read your home through this, and send it to their company."
        )
      );
    }
    if (report.access_tokens) {
      cards.push(
        card(
          "Long-lived access tokens",
          "Check",
          "neutral",
          `<span class="big">${report.access_tokens}</span> <span class="muted">in use or forgotten</span>`,
          "Anything holding one can read what its user can, from Node-RED to an AI tool. See Security in your profile."
        )
      );
    }

    const devices = report.companion_devices;
    cards.push(
      card(
        "Companion apps",
        devices.some((d) => d.sends_location) ? "Location" : "None",
        "neutral",
        `<span class="big">${devices.filter((d) => d.sends_location).length}</span> <span class="muted">devices sending location</span>`,
        devices.length
          ? devices
              .map(
                (d) =>
                  `${esc(d.title)}: ${d.sensor_count} sensors${
                    d.via_cloud_relay ? ", via Home Assistant Cloud relay" : ""
                  }`
              )
              .join("<br>")
          : "No Companion apps registered."
      )
    );

    cards.push(
      card(
        "Recorder",
        "Local",
        "local",
        `<span class="big">${report.recorder_keep_days ?? "?"}</span> <span class="muted">days of history kept</span>`,
        "How long history about the people in your home stays on this machine."
      )
    );

    return `<section class="card">
      <h2>Exposures</h2>
      <p class="muted small">Settings that send data out or let others in, even though they aren't integrations.</p>
      <div class="grid">${cards.join("")}</div>
    </section>`;
  }
}

const DNS_LABELS = {
  home_assistant: "Matched",
  matched: "Matched",
  one_of: "One of these",
  likely: "Likely",
  possibly: "Possibly",
  not_set_up: "Not set up here",
  not_identified: "Not identified",
};

const DNS_TONES = {
  home_assistant: "local",
  matched: "local",
};

const DNS_ORDER = ["possibly", "likely", "one_of", "matched", "home_assistant"];
const DNS_UNKNOWN = new Set(["not_identified", "not_set_up"]);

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

function networkNote(report) {
  const on = [];
  if (report && report.live_medals) on.push("daily live medal updates from the internet");
  if (report && report.sharing && report.sharing.length) on.push("sharing with the project (see the Sharing tab)");
  if (report && report.dns) on.push("reading your DNS server on your local network");
  return on.length
    ? `Read-only · network calls you turned on: ${on.join(", and ")} (turn off in the integration's options)`
    : "Read-only · makes no network calls";
}

function card(title, badge, tone, main, note, extra = "") {
  return `<div class="ex">
    <div class="ex-head"><strong>${esc(title)}</strong><span class="pill ${tone}">${esc(badge)}</span></div>
    <div>${main}</div>
    ${note ? `<div class="muted small">${note}</div>` : ""}
    ${extra}
  </div>`;
}

function staysHome(report, domain) {
  return report.integrations.some((i) => i.domain === domain && i.leaves_home === false);
}

function countExposures(report) {
  let n = 0;
  for (const a of report.assistants) {
    if (a.enabled && a.entity_ids.length && a.assistant !== "conversation") n += 1;
  }
  n += report.llm_agents.filter((a) => !staysHome(report, a.domain)).length;
  n += (report.incoming || []).length;
  if (report.remote_access && report.remote_access.nabu_casa_remote_ui) n += 1;
  n += (report.backups || []).filter((b) => b.off_site).length;
  return n;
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
        i.connection === "cloud" && i.leaves_home !== false ? kbText(i.kb) : "-"
      } | ${EVIDENCE_LABELS[i.evidence] || i.evidence} |`
    );
  }
  lines.push("", "## Exposures", "");
  for (const a of report.assistants) {
    lines.push(
      `- ${a.label}: ${a.enabled === false ? "off" : "on"}, ${a.entity_ids.length} entities exposed`
    );
  }
  for (const agent of report.llm_agents) {
    lines.push(`- LLM agent ${agent.title} (${agent.domain}): ${agent.can_control ? "can control the home" : "no control"}`);
  }
  for (const p of report.voice_pipelines) {
    lines.push(
      `- Voice pipeline ${p.name}: speech to text ${p.stt_connection || "unknown"}, text to speech ${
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
      lines.push(`- Backup to ${b.agent_id}: ${b.off_site ? "off-site" : "local"}, ${b.encrypted ? "encrypted" : "not encrypted"}`);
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
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin-top: 12px; }
  .ex { border: 1px solid var(--divider-color); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 6px; }
  .ex-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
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
