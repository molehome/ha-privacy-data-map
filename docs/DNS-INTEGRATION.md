# DNS integration: design (Phase 3)

Status: design only, 2026-12-21. Nothing here is built, and v0.1.0 contains none of it.

Privacy Data Map will read the DNS lookups made by Home Assistant, work out which integration caused each one, and
raise an alert when something new appears. The hostname data it matches against is described in
[DNS-ENDPOINTS.md](DNS-ENDPOINTS.md).

## Decided

| Question | Decision |
| --- | --- |
| Whose lookups | Home Assistant's own only. Other devices are out of scope |
| DNS servers | TelltaleDNS only at first. Pi-hole and AdGuard Home may follow after the trial |
| How they are read | Directly, through the server's own API. No generic log sensor: it would copy lookups into the recorder |
| Other integrations | None needed. It does not depend on a TelltaleDNS, Pi-hole or AdGuard Home integration |
| Alerts | Quiet learning first, then alerts on anomalies |
| Release | The maintainer runs it at home before anyone else gets it |

## What a lookup proves

A DNS lookup shows that Home Assistant *asked for the address* of a host. It does not prove that a connection
followed, or show what was sent. The panel therefore says "looked up", never "sent data to". A lookup that the DNS
server blocked still counts as an attempt, and is labelled as blocked.

## Privacy limits

- **Off by default.** The user adds the DNS source themselves.
- **Local network only.** It connects only to the server the user enters. The address must be private, is checked on
  every connection, and redirects are not followed.
- **Home Assistant only.** Every request filters on Home Assistant's own addresses, and any row for another client is
  dropped unread. Those lookups are the household's browsing.
- **Little is stored.** Per domain: the name, first and last day seen, the integration, the evidence step and the
  user's choice. No raw log, counts or times of day. Exact times are used in memory only, for step 6 below.
- **Nothing in the recorder.** No entity carries a domain name.
- **Listed in its own map.** While on, the DNS source appears in the record as a local connection.

This adds a second optional network call, on the local network. When it is built, the README, the options screen and
`tests/test_privacy_guarantees.py` must change with it. Proposed wording: "Never connects to the internet unless you
turn on live medal updates. If you add a DNS server, it also reads that server on your local network."

## Reading TelltaleDNS

Checked against the TelltaleDNS source on 2026-12-21 (commit `7311705`); not yet tried on a running server.

| Item | Design |
| --- | --- |
| Request | `GET /api/v1/queries` with `client`, `from`, `limit` and `cursor`. `scope` defaults to the whole cluster |
| Token | Scope `querylog:read` only |
| Narrowing the token | A token can be limited to one TelltaleDNS group, and the server then returns only that group's lookups. Recommend a group holding just Home Assistant |
| Fields used | `name`, `client`, `status`, `tsUnixMicros` |
| How often | Every 15 minutes, overlapping the previous read by 5 minutes |
| A node doesn't answer | The reply lists it in `missingNodes`. Read that period again next time rather than treat it as quiet |
| Privacy level | Needs level 0 for Home Assistant's group. Level 1 and above hide the names, so setup stops and says why |
| Token storage | In Home Assistant's config entry, so it is also in backups. Setup says so, and asks for a token that can only read |

The query log does not include the chain of redirected names (CNAMEs), so matching uses the name that was looked up.

Setup asks for the server address, the token and Home Assistant's addresses (detected, editable). It then makes one
test read. If Home Assistant's addresses change, a repair asks the user to confirm the new ones.

## Which integration was it?

Checked in this order, stopping at the first match. Only integrations set up on this Home Assistant are candidates.

| Step | Evidence | Shown as |
| --- | --- | --- |
| 1 | On the list of Home Assistant's own traffic (updates, Marketplace, time servers, connectivity checks) | Home Assistant itself |
| 2 | Matches the hostname data, and one installed integration uses it | Matched: X |
| 3 | Matches, but several installed integrations use it (such as Google sign-in) | One of X or Y |
| 4 | The hostname is in the code of an installed integration, or of a library it requires | Likely X |
| 5 | Same registrable domain as a host already linked to X | Likely X |
| 6 | First seen within 10 minutes of X being added, updated or reloaded | Possibly X |
| 7 | None of these | Not identified |

- The panel gives the reason in plain words: "Likely Ecovacs: this address appears in its code."
- **Host kinds.** `vendor`, `auth`, `telemetry` and `optional` hosts count at step 2. `web` hosts count only as
  Likely, since the integration isn't expected to call them. `selectable` hosts count only if the user's own
  configuration names them.
- **Step 4** runs locally, once per unknown domain, off the event loop. It reads the installed custom integrations,
  the built-in integrations in use and their libraries, and ignores comments and docstrings, as
  `scripts/scan_endpoints.py` does. A library used by several integrations gives "One of X or Y".
- **Step 6** ignores a full Home Assistant restart, because everything starts at once. It is the weakest evidence.
- **Shared cloud hosts** (`kind: shared`, such as `amazonaws.com`) never identify an integration on their own. They
  can still be found at step 4 by their full hostname.

## Learning, then alerting

### Baseline

- Learning lasts 14 days. A day when the DNS server couldn't be read for most of the time doesn't count.
- Attribution runs from the first day; only alerts are held back.
- **A baseline treats what is already happening as normal**, including anything unwanted. So learning ends with a
  summary: "In 14 days Home Assistant looked up 41 domains: 36 matched, 3 likely, 2 not identified."
- The baseline is kept per registrable domain *and* integration. A known domain that a different integration starts
  using counts as new. Shared cloud hosts are kept by full hostname, so one Amazon address doesn't hide the rest.
- Adding an integration later does not restart learning.

### What counts as an anomaly

A new domain, never a change in volume: DNS caching makes counts unreliable.

| Finding | Action |
| --- | --- |
| Matched, or Likely, to an integration that says it is local | **Repair straight away, even while learning** |
| Home Assistant itself, or matched to a cloud integration's known hosts (including One of X or Y) | Record quietly |
| Likely or Possibly X, but not a host known for X | Alert: "X looked up somewhere new" |
| Not identified | Alert, at most one a day covering all of them |
| New shared cloud host, nothing else known | Panel only. These names change often, and an alert would tell the user nothing |

Each domain alerts once. A lookup that happens monthly can miss the learning period and alert once; that is accepted.

### What the user can do

Users are not expected to investigate. There are three choices:

| Choice | Effect |
| --- | --- |
| Expected | Adds it to the baseline |
| Report it | Opens a pre-filled GitHub issue in the browser, showing exactly what it contains (the domain, the suggested integration and the reason). The user decides whether to submit it |
| Not now | Leaves it in the panel's "Not identified" list |

## Known blind spots

| Blind spot | Handling |
| --- | --- |
| Home Assistant OS can fall back to its own DNS provider if the local server fails, bypassing TelltaleDNS | Document it, with the setting that turns the fallback off |
| Home Assistant OS caches lookups | Report presence ("seen in the last 30 days"), never volume. Not seeing a host proves nothing |
| Add-ons can share Home Assistant's address, and their code can't be searched | Not identified, unless the hostname data covers them. The panel says an add-on is possible |
| Hostnames built at runtime | Missed by step 4; `suffix` matches cover the known ones |
| Fixed IP addresses, or an integration using its own encrypted DNS | Invisible to DNS. The documentation says so |
| Devices that contact their maker directly (Echo, Ring) | Out of scope: Home Assistant is not involved |

## Build order

| Step | Scope | Done when |
| --- | --- | --- |
| 3a | Build `endpoints.json`; write the list of Home Assistant's own traffic; matching steps 1 to 3 and 5 | Tests pass on made-up lookups |
| 3b | TelltaleDNS reader, setup screen, baseline, step 4 code search and step 6 timing | Reads the maintainer's cluster and finishes learning |
| 3c | Alerts, repairs and the three choices | A planted new domain alerts once, and only once |
| 3d | Maintainer's trial | 30 days after learning with fewer than 5 unidentified domains |
| 3e | Public release, off by default | README and privacy wording updated |
| Later | Pi-hole and AdGuard Home | Separate decision |

Work stays on `main`. Until 3e the option is hidden in normal releases, and the trial uses pre-releases.

**The trial also measures the evidence.** Record how often steps 4, 5 and 6 are right. If "Possibly X" is mostly wrong,
drop step 6. Every unidentified domain becomes a fix to the hostname data before other users see it.

Tests to add: only the DNS module and `live_medals.py` may open a connection; public addresses and redirects are
refused; rows for other clients are never stored; stored data holds no times or counts.

## Still open

- **Starting values.** 14 days, 15 minutes, 10 minutes and 5 domains are guesses, to adjust in the trial.
- **Learning from history.** TelltaleDNS keeps 30 days of lookups by default, so the baseline could be filled at setup
  instead of waiting 14 days. Quicker, but step 6 would have no timings to work with.
