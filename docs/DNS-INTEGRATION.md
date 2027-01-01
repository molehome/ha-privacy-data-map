# DNS integration: design (Phase 3)

Status, 2026-12-24: built, and goes out to everyone in 0.2.0, off by default. It has been reading the maintainer's TelltaleDNS
cluster since 0.2.0b1. 0.2.0b4 added AdGuard Home and Pi-hole, 0.2.0b6 learning from reloads, and 0.2.0b7 the Activity
entity. The maintainer's learning period ends about 29 December (step 3d).

Privacy Data Map reads the DNS lookups made by Home Assistant, works out which integration caused each one, and
raises an alert when something new appears. The hostname data it matches against is described in
[DNS-ENDPOINTS.md](DNS-ENDPOINTS.md).

## Decided

| Question | Decision |
| --- | --- |
| Whose lookups | Home Assistant's own only. Other devices are out of scope |
| DNS servers | TelltaleDNS, AdGuard Home, and Pi-hole 6 or later. One server at a time |
| How they are read | Directly, through the server's own API. No generic log sensor: it would copy lookups into the recorder |
| Other integrations | None needed. It does not depend on a TelltaleDNS, Pi-hole or AdGuard Home integration |
| Alerts | Quiet learning first, then alerts on anomalies |
| Release | Every version from 0.2.0, off by default. Before that, beta versions only |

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
- **Little is stored.** Per hostname: the name, first and last day seen, the integration, the evidence step, whether it
  was blocked, whether it is new and what the user chose; for steps 3 and 6, how many of an integration's reloads it
  followed and how unlikely that is by chance. No raw log, numbers of lookups or times of day; exact times are
  kept in memory only, for two days at most, for steps 6 and 7 below. While learning, it also keeps how many minutes of each day were read.
  At most 25 hostnames are kept per domain and integration, then one `*.domain` line for the rest. Names that aren't
  public, such as `nas.local`, are ignored. Turning the option off deletes everything, the token included.
- **Settings are read only for hostnames.** Step 4 looks for hostnames in integrations' settings, in memory. Nothing
  else in them is used, and nothing from them is stored unless Home Assistant also looked it up.
- **Nothing in the recorder.** No entity carries a domain name.
- **Listed in its own map.** While on, the DNS source appears in the record as a local connection.

This is a separate optional network call, on the local network. The README, SECURITY.md, the options screen and the panel
footer say so, and `tests/test_privacy_guarantees.py` enforces it.

## Reading TelltaleDNS

Checked against the TelltaleDNS source on 2026-12-21 (commit `7311705`), and in use on a real cluster since then.

| Item | Design |
| --- | --- |
| Request | `GET /api/v1/queries` with `client`, `from`, `limit` and `cursor`. `scope` defaults to the whole cluster |
| Token | Scope `querylog:read` only |
| Narrowing the token | A token can be limited to one TelltaleDNS group, and the server then returns only that group's lookups. Recommend a group holding just Home Assistant |
| Fields used | `name`, `client`, `status`, `tsUnixMicros` |
| How often | Every 15 minutes, overlapping the previous read by 5 minutes |
| A node doesn't answer | The reply lists it in `missingNodes`. Read that period again next time rather than treat it as quiet |
| Privacy level | Needs level 0 for Home Assistant's group. Level 1 hides the names, so reading stops and says why. It hides them as it stores them, so those rows stay hidden after the level is put back; reading then passes them by, and that time doesn't count as learned. Levels 2 and 3 return nothing at all |
| Token storage | In the config entry's `data`, so it is also in backups. Never in its `options`, which Home Assistant hands to connected tools; 0.2.0b1 did that. Setup says so, and asks for a token that can only read |

TelltaleDNS's query log does not include the chain of redirected names (CNAMEs), so matching uses the name that was looked up.

## Reading AdGuard Home and Pi-hole

Checked against the source of AdGuard Home 1.0.3 and Pi-hole FTL 6.9.1, and against both running, on 2026-12-22.

| Item | AdGuard Home | Pi-hole |
| --- | --- | --- |
| Requests | `GET /control/querylog`, `GET /control/querylog/config` | `GET /api/queries`, `GET /api/info/ftl`, `POST` and `DELETE /api/auth` |
| Sign-in | User name and password, sent with each request. There are no read-only accounts | An app password. It can't change settings unless `webserver.api.app_sudo` is on, and needs no two-factor code |
| Only Home Assistant | `search="<address>"`; the quotes make it exact. It also matches names, so each row's address is checked | `client_ip=<address>`, and each row's address is checked |
| Going back | Newest first, with no start time. See the trap below | `from`, `until` and `cursor`. Memory holds about 24 hours; anything older needs `disk=true` |
| Blocked | `reason` starts with `Filtered`, except safe search | `status` is one Pi-hole counts as blocked |
| Silence that isn't | Query log off, or client addresses anonymised: checked before each run of reads | Privacy level above 0: checked before each run of reads |

- **AdGuard Home's trap.** `older_than` must be the exact time of a logged lookup. For any other, the log file is skipped
  and the answer is empty, with no error. So reading always starts from the newest, uses only times the server
  returned, and remembers them so that past days, read oldest first, don't each start over.
- **AdGuard Home and `limit`.** With one, it searches its whole log for enough rows. Without, it stops after 50,000
  entries and says where. On a log of 600,000 lookups, 14 days took 39 requests and a usual read takes one.
- **Pi-hole's sessions.** It allows 16, for 30 minutes each, so each run of reads signs in once and out at the end.
- **AdGuard Home as a Home Assistant app** listens on `127.0.0.1:45158` with no sign-in, and should see Home Assistant as
  `172.30.32.3`, its DNS service. Setup suggests both. Taken from the app's and Supervisor's code; not tried on a real one.

## Setup

Setup asks which kind of server, then its address, the token or password, and Home Assistant's addresses (detected,
editable). It then makes one test read. If Home Assistant's addresses change, a repair asks the user to confirm the new
ones. Changing to another server keeps what was learned, which is about Home Assistant, but never the saved password.

## Which integration was it?

Checked in this order, stopping at the first match. Only integrations set up on this Home Assistant are candidates in steps 1 to 7; ignored discoveries don't count as set up.

| Step | Evidence | Shown as |
| --- | --- | --- |
| 1 | On the list of Home Assistant's own traffic (updates, Marketplace, time servers, connectivity checks) | Home Assistant itself |
| 2 | Matches the hostname data, and one installed integration uses it. If Home Assistant itself and an integration both use it (GitHub), both are named | Matched: X |
| 3 | Matches, but several installed integrations use it (such as Google sign-in) | One of X or Y |
| 4 | The hostname is in an installed integration's settings, else in its code or the code of a library it requires | Likely X |
| 5 | Same registrable domain as a host already linked to X | Likely X |
| 6 | Looked up each time X reloads, or no longer once X was turned off, too often to be chance ([below](#learning-from-reloads)) | Likely X |
| 6b | Ten or more other homes worked it out and shared it ([SHARING.md](SHARING.md#from-answers-to-every-home)) | Likely X |
| 7 | First seen within 10 minutes of X being added, updated or reloaded | Possibly X |
| 8 | A known host of an integration that isn't set up here, such as one that was removed or ignored | Not set up here, naming it (since 0.2.0b12) |
| 9 | None of these | Not identified |

- The panel gives the reason in plain words: "Likely Ecovacs: this address appears in its code."
- **Host kinds.** `vendor`, `auth`, `telemetry` and `optional` hosts count at step 2. `web` hosts count only as
  Likely, since the integration isn't expected to call them. `selectable` hosts count only if the user's own
  configuration names them.
- **Step 4** runs locally, once per unknown hostname each time Home Assistant starts or its integrations change, off
  the event loop. It also looks for the domain alone, which finds hostnames built at runtime. It reads the installed custom integrations,
  the built-in integrations in use, their libraries and the libraries those need (three levels, leaving out Home
  Assistant's own and any shared by more than three integrations), and ignores comments and docstrings, as
  `scripts/scan_endpoints.py` does. A library used by several integrations gives "One of X or Y".
- **Step 6** also settles step 3: if reloads point to one of the candidates, only that one is named.
- **Step 7** ignores a full Home Assistant restart, because everything starts at once. It is the weakest evidence.
- **Shared cloud hosts** (`kind: shared`, such as `amazonaws.com`) never identify an integration on their own. They
  can still be found at step 4 by their full hostname, or be Likely when the hostname data lists that exact host for
  one installed integration.
- **Better data reaches old rows.** After each start, stored hosts with weak evidence are checked again.
- **Not set up here** has its own section in the panel, apart from Not identified. A row leaves it after 30 days without a
  lookup, and comes back if there is one. A new one still alerts, as Not identified does. The weekly report counts both together.
- **Privacy Data Map itself** is named for live medal downloads, and is never flagged as "says it's local".

### Learning from reloads

Every other step needs data or code. This one works for any integration, including new ones, private ones and those
that build their hostnames while running. The code is `timing.py`.

| Event | Counts as a clue when |
| --- | --- |
| An integration finishes loading | The host was looked up between the start of its setup and two minutes after it |
| Its last entry is turned off or removed | A host looked up at least six times before goes quiet for an hour, and for three times its longest usual gap, while other lookups carry on |

- **Weighed against chance.** Each reload clue is scored by how likely a lookup was at that moment anyway, from up to a
  day before it. A host polled every few minutes gives no clue. An hourly one needs three or four reloads, a quiet one two or three.
- **Misses count against it** (since 0.2.0b8). A reload with no lookup takes points off, but not for ever, because
  caching can hide one.
- **A lookup that was due anyway counts for nothing:** one that came when the usual gap since the last one was up.
- **Integrations that reload themselves are left out,** and what they seemed to show is dropped: more than six reloads in
  a day, or four in a row evenly spaced. Their reloads fall into step with other integrations' timers. Diagnostics list
  them as `reloads_often`.
- **Enough evidence** is two reloads or more, at least half of those seen, together 1 in 10,000 by chance, and clearly
  ahead of any other integration. Lookups that stop are enough on their own, unless they come back while it is still off.
- **Left out:** the first five minutes after Home Assistant starts, the two hours after that (nothing to compare with),
  and any two integrations loading at the same time.
- **Limits.** Caching can hide a lookup after a reload, so one missing proves little. Something else that always runs
  at the same moment could still be named by mistake.
- **It never says an integration isn't local.** That repair needs data or code.
- **In simulation** (90 hosts, 40 integrations, two weeks, 120 reloads) it named 26 hosts correctly for every 0.1 wrongly.
  That missed integrations that reload themselves. With one of those added, 0.2.0b6 named about 12 of 80 unrelated hosts
  wrongly; 0.2.0b8 named none, in 14 set-ups run 40 times each.
- **Across different homes** (108 simulated, 8 to 80 integrations, a week each; some restart every two days, hide 40% of
  reload lookups by caching, or have up to four integrations reloading themselves): 0.2.0b8 named 573 hosts correctly and none
  wrongly; 0.2.0b7 named 724 correctly and 221 wrongly. It answers less often, and that is the right trade.
- **First live check (0.2.0b7):** 3 wrong and none right before any deliberate reload, then 4 right and none wrong from
  24 reloads. 0.2.0b8 starts the count again.
- **The trial checks it.** Diagnostics hold `timing_check`: of the hosts whose integration is already known for certain,
  how many it gets `right` and `wrong`, and how many others it has `answered`.

## Learning, then alerting

### Baseline

- Learning lasts 14 days. A day counts if at least 12 hours of it were read. Lookups missed while the server was away
  are read later and do count; time when Home Assistant was off doesn't.
- **Past lookups can fill it.** An option, off by default, learns from up to 14 days the server already has. The timing
  clues (steps 6 and 7) can't work on those.
- Attribution runs from the first day; only alerts are held back.
- **A baseline treats what is already happening as normal**, including anything unwanted. So learning ends with a
  summary in the panel that names every domain, once, under what we know about it (says it's local, unexplained, from an
  integration you no longer have or never had, best guess, matched), and a notification that gives totals only: "In 14 days Home Assistant looked up 41 domains: 36 matched, 3 likely, 2 not identified."
- The baseline is kept per registrable domain *and* integration. A known domain that a different integration starts
  using counts as new. Shared cloud hosts are kept by full hostname, so one Amazon address doesn't hide the rest.
- Adding an integration later does not restart learning.
- **Learning can meet integrations that are already gone**, because past lookups can be older than Privacy Data Map. Lookups are
  matched against what is installed now, so these came out as "not set up here", with no reason. Home Assistant keeps the
  entities of a removed integration for 30 days, with the date, so the panel says "You removed it on 19 Dec, and the lookups stopped the same day".
  Candidates that were never here are dropped. Without such a record (it had no entities, or was never here) it claims nothing.

### What counts as an anomaly

A new domain, never a change in volume: DNS caching makes counts unreliable.

| Finding | Action |
| --- | --- |
| Matched, or Likely, to an integration that says it is local | **Repair straight away, even while learning** |
| Home Assistant itself, or matched to a cloud integration's known hosts (including One of X or Y) | Record quietly |
| Likely or Possibly X, but not a host known for X | Alert: "X looked up somewhere new" |
| Not identified | Alert, at most one a day covering all of them |
| New shared cloud host, nothing else known | Panel only. These names change often, and an alert would tell the user nothing |

Each domain alerts once. There are two repairs, one per kind, each listing its open domains; confirming one marks them
all as Expected. A lookup that happens monthly can miss the learning period and alert once; that is accepted.

The first time a domain alerts, `event.privacy_data_map_activity` also fires (since 0.2.0b7), once per kind for each read.
It names the integration or says "Not identified", never the domain.

### What the user can do

Users are not expected to investigate. There are three choices:

| Choice | Effect |
| --- | --- |
| Expected | Adds it to the baseline |
| Report it | Opens a pre-filled GitHub issue in the browser, showing exactly what it contains (the domain, the suggested integration and the reason, never the full hostname). The user decides whether to submit it |
| Not now | Closes the alert and leaves the row in the panel, still marked |

Expected and Not now can be undone in the panel.

### The Observed label

In the record of processing, a cloud integration changes from Declared to Observed when a host it is known to use
(step 2) is seen, with the date. Weaker evidence doesn't change the label. A local integration that looked up an
internet address keeps Declared and gets a note, until the user marks it Expected.

## Code

| File | Does |
| --- | --- |
| `endpoints/homeassistant.yaml` | Home Assistant's own traffic, by hand |
| `scripts/build_endpoints.py` | Builds `endpoints.json` and `public_suffixes.txt` (the Public Suffix List, to find a name's registrable domain) |
| `endpoints.py`, `code_search.py` | Attribution: steps 1 to 5, offline |
| `dns_source.py` | The only module that contacts the DNS server: one reader for each kind |
| `scripts/dns_lab.sh`, `tests/test_dns_real_servers.py` | Run the readers against a real AdGuard Home and Pi-hole |
| `timing.py` | Step 6: learning from reloads. No network, no Home Assistant code |
| `observation.py` | Schedule, baseline, step 7 and the panel's list |

## Known blind spots

| Blind spot | Handling |
| --- | --- |
| Home Assistant OS can fall back to its own DNS provider if the local server fails, bypassing TelltaleDNS | Document it, with the setting that turns the fallback off |
| Home Assistant OS caches lookups | Report presence ("seen in the last 30 days"), never volume. Not seeing a host proves nothing |
| Add-ons can share Home Assistant's address, and their code can't be searched | Not identified, unless the hostname data covers them. The panel says an add-on is possible |
| Hostnames built at runtime, or reached only through a redirect | Missed by step 4; the hostname data covers the known ones, and step 6 can find the rest |
| Fixed IP addresses, or an integration using its own encrypted DNS | Invisible to DNS. The documentation says so |
| Two DNS servers that don't share a log | Only one is read. The setup screen says to choose the first |
| A server in Docker that sees every device as one address | Home Assistant can't be told apart. The README says so |
| Devices that contact their maker directly (Echo, Ring) | Out of scope: Home Assistant is not involved |

## Build order

| Step | Scope | Done when |
| --- | --- | --- |
| 3a (built) | Build `endpoints.json`; write the list of Home Assistant's own traffic; matching steps 1 to 3 and 5 | Tests pass on made-up lookups |
| 3b (built, 0.2.0b1) | TelltaleDNS reader, setup screen, baseline, step 4 code search and the timing clue (step 7); a basic "DNS lookups" list in the panel | Reads the maintainer's cluster and finishes learning |
| 3c (built, 0.2.0b3) | The full panel view: the "Observed" label in the record of processing, the end-of-learning summary and the collapsed "Not identified" section. Alerts, repairs and the three choices | A planted new domain alerts once, and only once |
| 3d (under way) | Maintainer's trial. *Was 30 days after learning* | Learning has ended, about a week of alerts has been looked at, and fewer than 5 domains are unidentified |
| 3e (ready, 0.2.0) | Normal release, off by default. The beta check is gone | Nothing says beta or "only network call" |
| Added (0.2.0b6) | Learning from reloads (step 6) | The trial shows it is right far more often than wrong |
| Added (0.2.0b9) | Optional sharing of what homes learn ([SHARING.md](SHARING.md)) | Real homes report, and nothing personal leaves |
| Added (0.2.0b11) | What ten homes agree on reaches every home by itself (step 6b) | A real name goes from homes to a release unaided |
| Added (0.2.0b8) | Misses count, and integrations that reload themselves are left out (step 6) | None named wrongly in simulation |
| Added (0.2.0b7) | Alerts as an event entity, a count of open alerts and a blueprint | No hostname reaches an entity |
| Added (0.2.0b4) | AdGuard Home and Pi-hole | Tests pass on the real servers. Still wanted: a user of each, since the maintainer runs neither |
| Added (0.2.0b12) | "Not set up here" apart from Not identified; the scan follows redirects | An address left by a removed integration goes by itself |
| Later | Reading more than one server, for AdGuard Home and Pi-hole | Agreed 2027-01-01, not started. See [NEXT.md](NEXT.md#waiting-for-the-maintainer) |

**The trial also measures the evidence.** Record how often steps 4, 5 and 6 are right. If "Possibly X" is mostly wrong,
drop the step behind it. Every unidentified domain becomes a fix to the hostname data before other users see it.

Tests check that only `dns_source.py`, `live_medals.py` and `sharing.py` may open a connection, that public addresses and redirects are
refused, that rows for other clients are never stored, and that stored data holds no times or numbers of lookups.

## Still open

- **A home with AdGuard Home, and one with Pi-hole.** Both have only been read in tests against the real servers. They go out in 0.2.0, and the guide and release notes say so.
  - **First report, 1 January 2027 (a comment on Reddit).** Someone with AdGuard Home and several block lists installed Privacy Data Map. It "appears to be fully functional", with no conflicts so far. That shows that the two run side by side.
    It **doesn't yet show that the reader works**: they didn't say whether DNS lookups are on and reading AdGuard Home, or whether it runs as a Home Assistant app. If they are on, learning ends around 15 January.
  - Change the guide's "not yet in someone's home" only when someone confirms that lookups are listed.
- **Starting values.** 14 days, 15 minutes, 10 minutes and 5 domains are guesses, to adjust in the trial.
