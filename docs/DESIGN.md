# Privacy Data Map — design

Last updated: 2026-12-20 · Status: Phase 1 built

Privacy Data Map is a local-only Home Assistant integration that shows every household what personal data leaves the house, through which integration, to which company and country. It produces a home-scale record of processing, modelled on GDPR Article 30, plus an Exposures view covering voice assistants, LLMs, remote access and backups.

## Problem

- **The only signal today is coarse.** Each integration's manifest has an `iot_class` (for example `cloud_push` or `local_polling`). It says *that* a cloud is involved, not *what* data goes, *where*, or *for how long*.
- **Users have asked for it.** A [forum feature request](https://community.home-assistant.io/t/integration-category-according-security/268277) asked for integrations to be grouped by whether data is synchronised with an external site. The usual answer is that it is a vendor-by-vendor question.
- **Custom integrations are a blind spot.** Marketplace (formerly HACS) code is not reviewed by Home Assistant.
- **New data flows are invisible.** Exposing entities to Alexa, Google or an LLM agent sends their states off-site, but nothing summarises what has been exposed.

Adjacent work: [ha-security-monitor](https://github.com/schadom/ha-security-monitor) covers logins, token use and outbound connections. Privacy Data Map covers the privacy side and links to it rather than duplicating it.

## Goals

1. Inventory every configured integration: local or cloud, core or custom.
2. Infer the categories of personal data each one handles.
3. Name the recipient (vendor legal entity, regions, sub-processors, retention) with a dated source for every claim.
4. Show non-integration exposures.
5. Alert when a change creates a new outbound data flow.
6. Export a readable report.

## Non-goals

- Legal advice or compliance scoring. Households are largely outside GDPR (household exemption); the framing is transparency.
- Blocking traffic or changing configuration.
- Login, token and intrusion monitoring.
- Auditing vendor claims. The knowledge base records what vendors publish.

## Outputs

1. **Record of processing**: one row per integration — integration, connection, data categories, data subjects, recipient, regions and sub-processors, retention, flags, source.
2. **Exposures view** (below).
3. **Report**: dated export of the record and exposures.
4. **Change alerts**: a repair issue and an event when a new integration, exposed entity or LLM agent adds a flow.

Sensors: `sensor.privacy_cloud_integrations`, `sensor.privacy_unknown_integrations`, `sensor.privacy_exposed_entities`.

## Evidence model

| Layer | Label shown | Source | Covers |
| --- | --- | --- | --- |
| Introspection | Declared, or From your setup | Integration manifests; config entries and settings that change the answer | Local vs cloud, core vs custom, data categories, exposures |
| Knowledge base | Vendor states | Bundled YAML per domain, each claim linked and dated | Recipient, regions, sub-processors, retention |
| Observation (optional) | Observed | DNS logs (Pi-hole, AdGuard Home, TelltaleDNS) filtered to the HA host | Actual destinations; undeclared flows |

A field with no evidence shows **Unknown**.

### Data category rules

| Entity signal | Category |
| --- | --- |
| `person`, `device_tracker`, GPS attributes | Location |
| `camera`, `image` | Images of people |
| `media_player`, `assist_satellite` | Listening and media habits; audio |
| Energy, `climate`, occupancy and motion `binary_sensor` | Occupancy patterns |
| `lock`, `alarm_control_panel` | Home security state |
| Weight, body composition, blood pressure, sleep sensors | Health (special category) |

**Mismatch flag:** traffic to a vendor domain from an integration declared `local_*`, or to a domain no installed integration accounts for, is flagged for review.

## Exposures

| Exposure | Reported | Why it matters |
| --- | --- | --- |
| Voice assistants | Entities exposed per assistant, with categories | Exposed states go to Amazon or Google |
| LLM agents and AI Tasks | Agents, whether they can control the home, entities they can see | Entity states go to the model provider |
| Voice pipeline | STT and TTS local or cloud | Recorded speech may leave the house |
| Remote access | Nabu Casa remote UI; other tunnels via `external_url` | A path in from outside |
| Backups | Each location, off-site or not, encrypted or not | A full copy of the home's history |
| Companion apps | Each device and the sensors it sends | Location history of each phone user |
| Recorder | `purge_keep_days`, database size | How long local history is kept |

## Knowledge base

See [kb/README.md](../kb/README.md). One YAML file per domain, schema-checked, every claim sourced and dated. Seeded with the top ~100 cloud integrations by install count; AI-drafted entries need a named reviewer; entries older than 12 months are flagged; bundled with each release.

## Architecture

Inputs (config entries and manifests, entity registry, exposure settings, optional DNS logs) and the bundled knowledge base feed a classifier that applies the data-category rules, labels each field with its evidence, and detects changes. Outputs: the record, the Exposures view, sensors and alerts, and the report.

- Manifests via `homeassistant.loader.async_get_integration()`: `iot_class`, `integration_type`, custom or core.
- Entity and device registries: domain, device class, owning config entry.
- Exposures: Assist exposed-entities settings; conversation and AI Task config entries; cloud, backup agents and `mobile_app` registrations — all behind one adapter module.
- UI: sidebar panel plus config-flow options.
- Runs at startup and on registry change events; stores categories and counts only.

## Design principles

- No network calls; `iot_class: calculated`.
- Read-only.
- No new copies of personal data.
- Facts, not verdicts; no score.
- Every field shows its evidence; unknowns stay visible.
- Plain language.
- Docs kept current: sources, what is stored and where, design and decisions.

## Roadmap

| Phase | Scope | Gate to next |
| --- | --- | --- |
| 1 — Inventory | Cloud vs local, core vs custom; data-category rules; full Exposures view; sidebar panel; no knowledge base | Tested on a throwaway HA instance and approved |
| 2 — Knowledge base | Top ~100 cloud integrations; report export; change alerts and sensors; public Marketplace release | Top 100 entries reviewed and sourced |
| 3 — Observation | DNS log correlation; mismatch flags for custom integrations; contributor tooling; staleness checks in CI | — |

## Risks

| Risk | Mitigation |
| --- | --- |
| Knowledge base goes stale or wrong | Dated claims, staleness flags, named reviewers, Unknown over guesses |
| Vendors object to how they are described | Quote or closely paraphrase published policy, always linked; no ratings |
| Read as legal advice | Clear disclaimer; no compliance language |
| HA internal APIs change | Pin minimum HA version, CI against beta, degrade to Unknown |
| Copycat forks | Signed releases, clear provenance, checkable no-network guarantee |
| Maintainer workload | Community PRs and AI-drafted entries from day one |
