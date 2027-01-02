# Privacy Data Map — design

Last updated: 2026-12-24. Status: v0.1.0 released (Phases 1 and 2); Phase 3, DNS lookups, in 0.2.0

Privacy Data Map is a local-only Home Assistant integration that shows every household what personal data leaves the house, through which integration, to which company and country. It produces a home-scale record of processing, modelled on GDPR Article 30, plus an Exposures view covering voice assistants, LLMs, remote access and backups.

## Problem

- **The only signal today is coarse.** Each integration's manifest has an `iot_class` (for example `cloud_push` or `local_polling`). It says *that* a cloud is involved, not *what* data goes, *where*, or *for how long*.
- **Users have asked for it.** A [forum feature request](https://community.home-assistant.io/t/integration-category-according-security/268277) asked for integration pages to say whether each one works locally or depends on the maker's cloud. The reply pointed to `iot_class`, which is the coarse signal above.
- **Custom integrations are a blind spot.** Marketplace (formerly HACS) code is not reviewed by Home Assistant.
- **New data flows are invisible.** Exposing entities to Alexa, Google or an LLM agent sends their states off-site, but nothing summarises what has been exposed.

Adjacent work: [ha-security-monitor](https://github.com/schadom/ha-security-monitor) covers logins, token use and outbound connections. Privacy Data Map covers the privacy side and doesn't duplicate it.

## Goals

1. Inventory every configured integration: local or cloud, core or custom.
2. Infer the categories of personal data each one handles.
3. Name the recipient (company responsible, regions, transfers, recipients, retention) with a dated source for every statement.
4. Show non-integration exposures.
5. Alert when a change creates a new outbound data flow.
6. Export a readable report.

## Non-goals

- Legal advice or compliance scoring. Households are largely outside GDPR (household exemption); the framing is transparency.
- Blocking traffic or changing configuration.
- Login, token and intrusion monitoring.
- Auditing vendor claims. The knowledge base records what vendors publish.

## Outputs

1. **Record of processing**: one row per integration: integration, connection (Cloud, Local, Internal, Unknown) and how it is known, data categories, the company responsible and where it says data is kept, the review medal, which links to the entry's review page, and a link to the policy.
2. **Exposures view** (below).
3. **What you send**: what this home's automations, scripts, helpers, dashboards, alerts, voice commands and AI instructions send, to which integration, with a baseline and a log of changes. [Below](#what-you-send).
4. **Report**: dated export of the record and exposures.
5. **Change alerts**: a repair issue and an event when a new cloud integration, voice assistant, LLM agent, remote access or off-site backup location adds a flow.

Sensors: `sensor.privacy_data_map_cloud_integrations`, `sensor.privacy_data_map_integrations_with_unknown_connection`, `sensor.privacy_data_map_entities_exposed_to_assistants`, `sensor.privacy_data_map_items_to_review` (open alerts, counts only).

Event entity: `event.privacy_data_map_activity`, one event for each kind of alert in a scan or DNS read (`new_data_flow`, `automation_sends`, and `new_lookup` and `local_looked_up_vendor` while DNS lookups are on). It names integrations, never hostnames, automations or scripts, because the recorder keeps it. The blueprint in `blueprints/automation/privacy_data_map/` uses it.

## Evidence model

| Layer | Label shown | Source | Covers |
| --- | --- | --- | --- |
| Introspection | Declared, or From your setup | Integration manifests; config entries and settings that change the answer | Local vs cloud, core vs custom, data categories, exposures |
| Knowledge base | A medal: Bronze (two AI readings, settled), Silver or Gold (people), or Disputed. "No medal yet" without either | Bundled YAML per domain, each statement linked to its source and dated; medals from a snapshot refreshed every two weeks | Company responsible, regions, transfers, recipients, retention, AI training |
| Observation (optional) | Observed | DNS lookups by the HA host only, read from TelltaleDNS, AdGuard Home or Pi-hole ([design](DNS-INTEGRATION.md)) | Hosts looked up; undeclared flows |

A field with no evidence shows **Unknown**. Connections are shown as Cloud, Local, Internal (manifest `calculated`) or Unknown; built-in hardware integrations count as Local.

### Data category rules

| Entity signal | Category |
| --- | --- |
| `person`, `device_tracker`, `geo_location` | Location |
| `camera`, `image` | Images of people |
| `media_player` | Media and listening habits |
| `assist_satellite`, `stt`, `wake_word` | Audio and voice |
| `climate`, `water_heater`; door, window, motion and presence `binary_sensor` | Occupancy patterns |
| Energy, power, gas and water sensors | Energy and utility use |
| `lock`, `alarm_control_panel` | Home security state |
| Sensors named for health data such as sleep, steps, heart rate or blood pressure | Health (special category) |
| A weight sensor, if its own name or key says body or health, or its device also measures a body (BMI, body fat, impedance, heart rate) | Health (special category) |

Any other weight gets no category. Filament, parcels, pet food and gas bottles are weighed too, and the unit doesn't tell them apart. **Known gap:** a scale for people that
reports only a weight, with nothing in its name, isn't recognised.

**Mismatch flag (Phase 3, only with DNS lookups on):** a lookup of a vendor domain by an integration declared `local_*` raises a repair. After a quiet learning period, a new domain that isn't a known host of a cloud integration raises an alert. See [DNS-INTEGRATION.md](DNS-INTEGRATION.md).

## Where an integration goes

`addresses.py`. One set of rules for every integration, and **no integration is named in them** (a test checks). An integration that says it is a cloud one is a cloud one, apart from the self-hosted list below, and what the knowledge base knows about a vendor's settings comes first. For the rest, in order:

| | Shown | Evidence |
| --- | --- | --- |
| An internet address in its setup (YAML, config entries, options, subentries) | Cloud | Likely |
| It says it is local, and holds no command or templated address | Local | Declared |
| Internet addresses in its own code | Cloud | Likely |
| A DNS lookup is probably its (matched, in its code, same domain, or learned) | Cloud | Likely |
| A command, or an address only a template can tell | Unknown | Unknown |
| An address at home in its setup | Local | Likely |
| Nothing | Unknown | Unknown |

- **What is an address:** any whole URL, or a host in a setting whose name says so (`host`, `broker`, `server` and the like). Not one others use to come in (webhooks), one the browser opens (icons, links) or text.
- **Home:** private addresses, local names, names that embed a private address, names routers answer to, and the domain in Home Assistant's own network settings. Nothing is looked up, so another public name for a server at home can't be recognised. That is why these are Likely, and can be corrected.
- **Code** is read only if an integration says nothing, and only its own files. Its manifest's links, documentation sites and home pages don't count. Checked against Home Assistant 2026.12's built-in ones, this finds an address in 38% of the cloud integrations and 4% of the local ones: a good sign when present, and no proof when absent, so absence alone never means Local. The others keep their addresses in libraries, which hold too many links to be a sign.
- **The user's answer** wins over Likely and Unknown, never over a declaration of cloud. It is stored with fingerprints of what we saw and lapses when there is a new one.
- **Alerts** compare those fingerprints too. A flow that appears while an integration's setup is the same is us learning, not news. This replaces a new entry in `_RELABELLED` for each such correction.

## Exposures

| Exposure | Reported | Why it matters |
| --- | --- | --- |
| Voice assistants | Entities exposed per assistant, with categories, and how many are not decided yet | Exposed states go to Amazon or Google |
| LLM agents and AI Tasks | Agents, whether they can control the home, entities they can see | Entity states go to the model provider |
| Voice pipeline | STT and TTS local or cloud | Recorded speech may leave the house |
| Remote access | Home Assistant Link (Nabu Casa) remote access; whether an `external_url` is set | A path in from outside |
| Backups | Each location, off-site or not, encrypted or not | A full copy of the home's history |
| Companion apps | Each device and the sensors it sends | Location history of each phone user |
| Recorder | `purge_keep_days` | How long local history is kept |

**What counts as active** is decided in `exposures.py`; the panel only describes it, so the number and the list can't differ. Each has facts (kinds of entity, whether an agent has control, encryption off). "I'm fine with this" stores the facts of that moment and holds while the current ones are a subset, so shrinking never asks again and reaching further does. It raises no alerts. Every active exposure must say how to change it.

## Knowledge base

See [kb/README.md](../kb/README.md). One YAML file per domain, schema-checked, every statement sourced and dated; 206 entries so far, drafted from vendors' own policies. `scripts/build_kb.py` bundles them, with the medal snapshot `kb/medals.json`, into `kb.json` inside the integration; CI fails if the bundle is stale. Entries older than 12 months are flagged.

### Reviews ([privacydatamap.org](https://privacydatamap.org))

A Cloudflare Worker in `site/` serves pages built from the knowledge base and runs reviews:

- **Fixed questions:** every policy is asked the 21 in `kb/_questions.yaml`. Statements get the ids `answers.<id>`, besides the older ones. Entries not asked yet keep their statements and version, and show "Not yet asked". A regional block takes answers only from a worldwide policy. `kb/evidence/` holds where each answer is, for links that open at the passage.
- **Order:** `/kb/` lists the most used first, from the opt-in installs in `site/data/integrations.json`, with the top 20 and what to review next.
- **Carried medals:** reviews moved once to the rewritten entries (`reviews.carried_from`). They count, are labelled, and make way when the same person reviews again.
- **Email review (1 point):** the reviewer checks every statement, passes Turnstile and clicks a one-time confirmation link. The address is used only to send that email and is never written to our database (Cloudflare's delivery log keeps it for 31 days); a keyed fingerprint prevents duplicates.
- **GitHub review (2 points):** an issue from the `kb_review` template. `.github/workflows/kb-review.yml` sends it to the site with a GitHub Actions OIDC token, which the Worker verifies (this repository, `main`, that workflow, `issues` event), so no shared secret exists. Accounts must be 30+ days old. This is the older way, kept until the maintainer retires it.
- **Review by pull request (2 points):** one file per person and policy, `reviews/<domain>/<region>/<login>.yaml` ([how](../reviews/README.md)), with an answer to every statement and one on the servers in the code. `review-pr.yml` checks it as data, with `main`'s code and never the pull request's. A person merges it. `review-merged.yml` then sends it to the site with its own OIDC token (`push` event, that workflow only), and takes the reviewer from the merged pull request, not the file. `ref` is `github:reviews/<path>`. A deleted file withdraws the review.
- **Servers verdict:** kept in `reviews.servers`, for the maintainer only. `doesnt_fit` with nothing disputed holds the review (`held_reason` `servers`). It is never published as a dispute.
- **"Not stated" statements:** the form asks whether the page really doesn't say, with only yes and no, because "I can't find it" would agree with the statement but count as a dispute. The entry's hash doesn't change.
- **Disputes:** the form asks for the policy's own words. Claude compares the policy, the reviewer and the entry, and the maintainer decides ([DISPUTES.md](DISPUTES.md)). An accepted correction keeps the review, whose disputed answers become `fixed`.
- **Medals:** points from reviews of the entry's current version (a hash of what a reviewer checks, without `last_checked`, `checked_by`, `reviewed_by` and `status`): Silver 1-4, Gold 5+ from at least 3 networks (or with a GitHub review). Bronze needs no points: it means that two separate AI readings were compared and settled (`settled` in the entry, for each region's policy). `/api/live-medals` and `kb/medals.json` leave Bronze out: homes with 0.1.x say that people checked every medal, and later ones read it from their own copy; any unsupported statement makes it Disputed. A second review from the same network, bursts, and reviews sent too fast or without opening sources are held for a person. So are a reviewer's or network's disputes after the fifth in a day. A withdrawn GitHub review comes back only if its issue is reopened.
- **Answers in the panel:** each row sent to a cloud opens to what the policy for the home's region says about selling, advertising, AI and rights. A card lists the integrations here that no person has checked (Bronze or no medal), from the medals already on the system. Closing it stores their names in the baseline (`reviews_closed`), and it returns only for a new one.
- **In the panel:** `refresh-medals.yml` copies medal levels into `kb/medals.json` every two weeks, and only when an entry's medal changes (more reviews at the same level change nothing); in the panel the medal pill (or "No medal yet") is itself the link to the entry's review page. By default the integration never contacts the site.
- **DNS community sharing (opt-in, off by default, only with DNS lookups on):** a weekly report on DNS lookups, and what the home learned. See [SHARING.md](SHARING.md).
- **Live medal updates (opt-in, off by default):** `live_medals.py` fetches `GET /api/live-medals` once a day at a random time, or every 2 to 30 days (`live_medals_days`): no identifier, version, query string or cookie, fixed `User-Agent: privacy-data-map`, `If-None-Match` so most checks are a 304. The response is `{v, payload, sig}`; the payload (medal levels and `as_of`) is signed with Ed25519 by the Worker (`MEDALS_SIGNING_KEY`, a non-exportable `secret_key` binding) and verified against the public key in `const.py`. Files older than 45 days or not signed by that key are ignored. The signed file and the time of the next download are kept in `.storage/privacy_data_map.live_medals`, so a restart never means an extra request; the signature is checked again on every start, a failed download waits for the next day, and turning it off deletes the file. Live levels win over the bundled snapshot when at least as new; entries themselves only change in releases. While on, the scanner adds Privacy Data Map itself as a cloud flow (with its own knowledge-base entry, `kb/privacy_data_map.yaml`), so turning it on raises the usual new-flow repair. Worker invocation logs are off, so no log of installs' IP addresses builds up. The panel's Medals tab (Sharing, with DNS lookups on) has a switch for this too, applied without a reload.
- **Our own policy:** `kb/privacy_data_map.yaml` is reviewed like any other entry. The privacy notice links to its review form, and the panel, the entry and the form say that we wrote both the policy and the summary. The maintainer's GitHub account can't review it, and a dispute he turns down is published with his reason (`own_decisions`, `/api/own-decisions`). A test fails if the notice gets a new date and the entry doesn't.
- **What each integration does:** a paragraph under the name of every entry, from `kb/_about.yaml`, linked to the integration's own documentation. Website only, and outside the reviewed entry, so changing it resets no medal.
- **No privacy policy found:** `/no-policy/` lists integrations in `kb/_no-policy.yaml` (each must have an `incomplete` entry and the URLs we checked). Anyone can send a policy link (`POST /api/policy-submissions`: Turnstile, https only, 5 per network per day). `policy-submissions.yml` reads them hourly through `/api/policy-submissions/pending` with its OIDC token and keeps one `policy-submission` issue per integration. Links are deleted after 90 days.
- **Privacy policy guide:** `/policy-guide/` explains how to write a privacy policy for an integration, with a template (`site/src/policy-guide.html`). Advice, not legal advice.
- **Requests:** `/request/` lets anyone ask for an integration (Turnstile, no email, no free text). Only domains in `site/data/integrations.json` (built-in device and service integrations, plus custom integrations with 25+ analytics installs; `scripts/build_integration_list.py`) are accepted. D1 `requests` keeps a count per domain; `request_log` keeps a keyed network-block fingerprint for 30 days so each network counts once. `kb-requests.yml` (hourly) opens one `kb-request` issue per requested domain, keeps its count current and closes it when the entry is published.

## What you send

`automation_scan.py` reads them; `automations.py` keeps the baseline and alerts.

A scan runs in Home Assistant's own loop, so it must stay short. Each variable is read once per automation or script, however many others use it, and `MAX_LOOKUPS` ends the reading of one that still needs too much. `MAX_SECONDS` (2) does the same by the clock, for reasons we didn't think of, and Home Assistant gets a turn every `TURN_SECONDS` between two of them. Patterns start only at the beginning of a word, so a very long one doesn't take the square of its length. One that is given up, and whatever calls it, is listed as "Couldn't be read", never as sending nothing.

- **Two questions, two pages.** The record describes an integration and can be reviewed by anyone. This page describes one home and can't. An integration that is handed content (AI, notifications, speech) says "Depends on what you send it" in the record. That is decided by the entities or notify actions it provides, never by its name.
- **What is read.** Each kind becomes the same thing, a list of actions, so one scanner reads them all: automations and scripts; template helpers (`helper`); taps on any dashboard card (`dashboard`); `alert`; `intent_script` (`intent`); and the instructions in AI agents' settings (`agent`), listed only when they hold more than fixed words. The names in brackets are the stored kinds.
- **A kind we start reading later gets its own silent baseline** (`kinds` in the stored file). Otherwise an update would alert everyone about things that were always there.
- **Followed through helpers.** A template or calculated helper counts as what it is made from, through any number of steps. A text helper is named, never interpreted.
- **What counts as sending:** actions that carry content: `notify`, `ai_task`, `conversation`, `tts`, `todo`, `calendar`, `assist_satellite`, and an integration's own actions when they hold text, a picture or a state. Commands to devices don't.
- **Recipient:** entity, device, area, floor, label, group, notify action or agent, resolved to the integration behind it. Whether it leaves the home comes from the record, so the knowledge base's corrections apply. The Companion app is decided phone by phone.
- **Unknown is never "none".** Shell and REST commands, Python scripts, and recipients in templates are listed as "Can't tell".
- **Certain or likely.** Certain: carried by the action (text, attachment, entities in its templates, through variables and scripts). Likely: what triggers and conditions give away. Only certain kinds are compared for alerts.
- **No meaning is read into words**, so it works in every language. The exception is `plate` and similar as names in a template, which only ever count as likely.
- **Alerts:** baseline on the first scan; then one alert when an *edited* or new item sends something new. If the configuration is unchanged but the result differs (our update, or an integration set up later), it is logged as "Newly recognised" without an alert.
- **Not read:** Node-RED, AppDaemon and other tools outside Home Assistant. Only watching actions as they happen would catch them, and that is a different promise.
- **Never shared.** Kept beside the report, not in it, because the report feeds the download, diagnostics and sensors. Tests check that no module with a connection, nor diagnostics, can reach it.

## Architecture

Inputs (config entries and manifests, entity registry, exposure settings, optional DNS logs) and the bundled knowledge base feed a classifier that applies the data-category rules, labels each field with its evidence, and detects changes. Outputs: the record, the Exposures view, sensors and alerts, and the report.

- Manifests via `homeassistant.loader.async_get_integration()`: `iot_class`, `integration_type`, custom or core.
- Entity and device registries: domain, device class, owning config entry.
- Exposures: Assist exposed-entities settings; conversation and AI Task config entries; cloud, backup agents and `mobile_app` registrations — all behind one adapter module.
- Self-hosted services: for a checked list of integrations that declare a cloud (`self_hosted.py`), an address that can only be on the home network makes them Local. All of an integration's servers must be at home. Others with a local address stay Cloud with a note, because calling a cloud local is the worse mistake. DNS lookups go on using what the integration itself declares.
- Integrations set up only in YAML have no config entry. Their names come from `configuration.yaml`, read once for each run and again after a reload; only running ones that connect to something are listed. Where each goes is worked out as [below](#where-an-integration-goes).
- Ways in: integrations that serve MCP to outside AI tools, and a count of long-lived access tokens.
- UI: an admin-only sidebar panel. Setup has a single confirmation step; the options are live medal updates, DNS lookups and, with those on, sharing (all off by default).
- Runs at startup and on registry change events; stores categories and counts, the names of what the user set up that sends data out, plus hostnames while DNS lookups are on.

## Design principles

- No network calls unless the user turns one on; `iot_class: calculated` describes the default. There are three, all off by default: live medal updates, the user's own DNS server on the local network, and [sharing](SHARING.md) with privacydatamap.org.
- Read-only. Reading must not decide anything either: Home Assistant's `async_should_expose` saves its default answer, so exposures come from `async_get_entity_settings`. `tests/test_changes_nothing.py` compares settings before and after a scan.
- No new copies of personal data.
- Facts, not verdicts; no score.
- Every field shows its evidence; unknowns stay visible.
- Plain language.
- Docs kept current: sources, what is stored and where, design and decisions.

## Roadmap

| Phase | Scope | Gate to next |
| --- | --- | --- |
| 1 — Inventory (done) | Cloud vs local, core vs custom; data-category rules; Exposures view; sidebar panel; change alerts; sensors; report | Tested on a throwaway instance and the maintainer's live instance |
| 2 — Knowledge base (released, reviews in progress) | 206 entries drafted; review site, medals and GitHub reviews live; next: regional policies | Entries for the most-installed integrations reviewed |
| 3 — Observation (built, in 0.2.0) | [DNS integration](DNS-INTEGRATION.md): TelltaleDNS, AdGuard Home and Pi-hole, HA host only, learn then alert; contributor tooling; staleness checks in CI | Maintainer's trial: learning over, about a week of alerts looked at, fewer than 5 unidentified domains |

## Risks

| Risk | Mitigation |
| --- | --- |
| Knowledge base goes stale or wrong | Dated statements, staleness flags, review medals that reset when an entry changes, Unknown over guesses |
| Vendors object to how they are described | Quote or closely paraphrase published policy, always linked; no ratings |
| Read as legal advice | Clear disclaimer; no compliance language |
| HA internal APIs change | Minimum HA version, internals kept in one adapter module, automated tests on the newest release with betas checked on a running instance, degrade to Unknown |
| Copycat forks | Releases published only by this repository's public workflow, no-network guarantee anyone can check in the code and tests |
| Maintainer workload | Anyone can review; medals replace maintainer sign-off; automation flags changes |
| A hostile pull request | The check runs with read rights only, on data read through GitHub's API: sizes, YAML features, links, submodules and paths are limited, and it opens only pages `main`'s entry cites, over https, on public addresses. A second job, which reads nothing from the pull request, posts plain text. Nothing is merged by itself |
| Gamed reviews | One per person per entry version, bots blocked, disposable emails refused, one counted review per network, rushed reviews held, email sends capped per address, connection and network, disputes capped per day, withdrawals remembered, limits enforced in the database so simultaneous requests can't pass them, GitHub accounts 30+ days old, any dispute pauses the medal |
