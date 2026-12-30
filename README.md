# Privacy Data Map

[![Release](https://img.shields.io/github/v/release/molehome/ha-privacy-data-map)](https://github.com/molehome/ha-privacy-data-map/releases)
[![Validate](https://github.com/molehome/ha-privacy-data-map/actions/workflows/validate.yml/badge.svg)](https://github.com/molehome/ha-privacy-data-map/actions/workflows/validate.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)

**Know what leaves your house.** Privacy Data Map is a Home Assistant integration that shows, integration by integration, what personal data leaves your home, which company receives it, and what that company says it does with it.

- **Runs on your Home Assistant.** No account. No telemetry and no network calls, unless you turn them on.
- **Changes nothing.** It reads your setup. It never edits your integrations or blocks traffic.
- **Shows its evidence.** Every fact says how it is known, and links to the vendor's own policy where there is one.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/src/img/panel-record-dark.webp">
  <img alt="The Privacy panel's Record of processing for a demo home: a new-data alert for BavarianData, 20 integrations, 10 sending data to a cloud, one row per integration with the personal data it handles, the company that receives it and a review medal." src="site/src/img/panel-record-light.webp">
</picture>

_The Privacy panel in a demo home. More on [privacydatamap.org](https://privacydatamap.org)._

> **This page describes 0.2.0, which isn't out yet.** The Marketplace installs 0.1.2, and [its own page](https://github.com/molehome/ha-privacy-data-map/tree/v0.1.2#readme) describes that.

## Which version has what

**0.1.2, the current version:** the record of processing, exposures, alerts, the report and optional medal updates, with privacy and safety fixes over 0.1.0. It works exactly like 0.1.1: only the install steps changed. [What 0.1.1 fixed](docs/releases/v0.1.1.md)

| Fixed in 0.1.1 | Before |
| --- | --- |
| Scans only read voice assistant settings. Entities you haven't decided about show as "not decided yet" | A scan could save Home Assistant's default for them, usually "not exposed" for Alexa and Google |
| Google Drive backups are called "Google Drive" | Alerts, the stored file and the downloaded report held the account's email address |
| AI agents go by their integration's name in alerts and the downloaded report | They used the name you gave them |
| Medal downloads, if you turned them on, can't carry cookies | They used Home Assistant's shared session |
| Only administrators and automations can run `privacy_data_map.rescan` | Any user could |
| The stored file is private | Other accounts on the same machine could read it |
| Reloading during a scan is safe | It could stop later scans until a restart |

**0.2.0, the next version,** has those fixes and adds:

- **What you send:** a page listing what your own automations, scripts, dashboards, voice commands and AI instructions send out, and to whom, with an alert when that changes.
- **DNS lookups (optional, off by default):** checks the map against your own TelltaleDNS, AdGuard Home or Pi-hole, on your local network.
- **Exposures you can act on:** how to change each one, or mark it as fine with you.
- **Alerts on your phone,** with a ready-made blueprint, and an Activity entity for your own automations.
- **DNS community sharing (optional, off by default):** helps identify addresses nobody could name. You see everything before it is sent.
- **A more complete map:** integrations set up in YAML, services you host yourself, phone notifications and outside AI tools.

**What changes about your data in 0.2.0:**

| | 0.1.2 | 0.2.0 |
| --- | --- | --- |
| Connections you can turn on | Medal downloads | Medal downloads, your own DNS server on your local network, and DNS community sharing with privacydatamap.org |
| Telemetry | None | None, unless you turn on DNS community sharing. It never sends your list of integrations, your settings or an ID, and shows you each message |
| Kept on your Home Assistant | The data flows you have reviewed | Also the names of automations and other things you set up that send data out and, if you use them, DNS results and what was shared |

**What stays the same:** every connection is off until you turn it on. Updating turns nothing on, and saying yes to medals isn't a yes to anything else. It never changes your setup.

[Everything new in 0.2.0](docs/releases/v0.2.0.md)

## Install

Requires Home Assistant 2026.10 or later.

**Marketplace (HACS)**

1. Open **Marketplace** (or HACS).
2. Search for **Privacy Data Map**, select **Download**, then restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Privacy Data Map**. There is nothing to fill in.

**By hand:** copy `custom_components/privacy_data_map` into `config/custom_components/`, restart, then do step 3.

**Privacy** appears in the sidebar for administrators. The first scan runs once Home Assistant has started. What it finds is your starting point, so you are only alerted to *new* data flows after that.

**To remove it:** delete Privacy Data Map under **Settings → Devices & services**, which also deletes everything it stored. Then remove it in the Marketplace and restart.

## What you get

| | |
| --- | --- |
| **Record of processing** | One row per integration: cloud, local or internal, the kinds of personal data involved, the company responsible, where it says data is kept, and a link to its policy |
| **[What you send](docs/GUIDE.md#what-you-send)** | What your own automations, scripts, helpers, dashboards, voice commands and AI instructions send, and to whom |
| **[Exposures](docs/GUIDE.md#exposures-you-can-act-on)** | Settings that send data out or let others in: voice assistants, AI agents and tools, remote access, backups, Companion apps and how long history is kept. How to change each one, or mark it as fine with you |
| **[Alerts](docs/GUIDE.md#alerts-and-automations)** | A repair card when something new starts sending data out. A ready-made blueprint sends it to your phone, and an Activity entity and the event `privacy_data_map_new_flow` are there for your own automations |
| **[DNS lookups](docs/GUIDE.md#dns-lookups-off-by-default)** | Optional, off by default. Checks the map against your own TelltaleDNS, AdGuard Home or Pi-hole, on your local network |
| **Report** | A dated Markdown export of the whole map, with counts but no names of entities, accounts, or anything you named yourself. It does list your integrations |
| **Sensors** | `sensor.privacy_data_map_cloud_integrations`, `..._integrations_with_unknown_connection`, `..._entities_exposed_to_assistants` and `..._items_to_review` |
| **Action** | `privacy_data_map.rescan` scans now. It also scans every six hours and when your setup changes |
| **Diagnostics** | Counts and settings, with no entity names, addresses or passwords. The file does list your integrations, and Home Assistant adds your time zone, so look through it before posting it in public |

## How it knows

| Question | Answered from |
| --- | --- |
| Does it leave my home? | What the integration declares, and your own settings where they decide it. One that says it is local, or says nothing, is checked against the [addresses in its setup](docs/GUIDE.md#how-it-works). If we can't tell or get it wrong, you can say |
| What kind of data is it? | The entities it provides: location, images, audio, occupancy, energy, security, media, health |
| Who gets it, and what do they do with it? | A knowledge base of more than 200 services that ships with each release. Every statement is dated and links to the vendor's own policy, for [your region](docs/GUIDE.md#regions) where they differ |

**Limits.** It shows how integrations are set up and what vendors say, not what was sent. It is not legal advice, and there is no privacy score. More in [how each fact is known](docs/GUIDE.md#how-each-fact-is-known).

## Reviews and medals

AI reads each policy twice, separately, and the differences are settled from the policy. That is **Bronze**. People then check it, for **Silver** and **Gold**. ([what Bronze takes](docs/AI-REVIEW.md)). **A medal shows how much checking there was. It isn't a guarantee** that an entry is right, or that a company does what it says. Anyone can check one at [privacydatamap.org](https://privacydatamap.org), or [with a pull request](reviews/README.md) on GitHub, where Claude Code or Codex can do the reading and you confirm each answer. That includes [our own privacy policy](https://privacydatamap.org/review/privacy_data_map/).

| Medal | Points from people | Meaning |
| --- | --- | --- |
| No medal yet | 0 | The policy couldn't be read, or hasn't been read twice |
| ★ Bronze | 0 | Read twice by AI, with the differences settled. No person has checked it |
| ★ Silver | 1 to 4 | At least one person confirmed every statement |
| ★ Gold | 5 or more | Several people confirmed it. Needs reviews from at least three different networks, or one from GitHub |
| Disputed | – | A reviewer found a statement the source doesn't support |

A review confirmed by email is worth 1 point and one from GitHub 2. Medals reset when what an entry says changes, and reach you with each release. Is an integration missing? [Request it](https://privacydatamap.org/request/), or [contribute an entry](kb/README.md).

## Live medal updates (optional, off by default)

**It happens only if you turn it on.** It is off when you install, and it stays off unless you switch it on, on the panel's
**Medals** tab (**Sharing** if you use DNS lookups) or in **Settings → Devices & services → Privacy Data Map → Configure**.

| | |
| --- | --- |
| What it does | Once a day, or as often as you choose up to every 30 days, downloads one file of review medal levels from `https://privacydatamap.org/api/live-medals` |
| What it sends | A plain request for that file: no identifier, no version, no cookie, no query string, nothing about your home or which integrations you use. Everyone downloads the same file. Like any web request it reaches Cloudflare (the site's host) from your IP address; the site doesn't log these requests |
| What it can change | Medal levels only. The file is signed (Ed25519) and checked against a public key shipped in the integration; anything else is ignored. What the map says about data flows still changes only with releases |
| How you'll see it | While on, Privacy Data Map lists itself in your record of processing as a cloud connection, Home Assistant shows the usual "New data leaving your home" repair when you turn it on, and the panel footer says the call is on |
| Turning it off | Switch it off in the same place. Downloads stop immediately and the bundled medals apply again |

The code is in [`live_medals.py`](custom_components/privacy_data_map/live_medals.py).

## DNS community sharing (optional, off by default)

**It happens only if you turn it on,** and it is only offered if you use DNS lookups. It helps DNS lookups work better in every home:
once a week, how well they work, and what your home learned about addresses nobody could identify. It never sends your list of
integrations, anything from your own settings, or an ID. You see exactly what is sent, before and after.
[What it sends and what it's used for](docs/GUIDE.md#dns-community-sharing-off-by-default).

## Your data

**Network calls.** None, unless you turn one on:

| You turn on | It connects to | Code |
| --- | --- | --- |
| Live medal updates | privacydatamap.org, to download one file | [`live_medals.py`](custom_components/privacy_data_map/live_medals.py) |
| DNS lookups | Your own DNS server, on your local network only | [`dns_source.py`](custom_components/privacy_data_map/dns_source.py) |
| DNS community sharing | privacydatamap.org, to send what the Sharing tab shows | [`sharing.py`](custom_components/privacy_data_map/sharing.py) |

A test checks that no other module opens a connection. Links in the panel open in your browser only when you select them.

**Stored, on your Home Assistant only:**

| File in `.storage` | Holds |
| --- | --- |
| `privacy_data_map.baseline` | The data flows you have seen, as keys such as `integration:hive`, with a label and the date of the first scan; where you said an integration goes; the exposures you are fine with (as kinds of entity, never which ones); and fingerprints of addresses and commands, to notice a change |
| `privacy_data_map.automations` | For each automation, script or other item it reads: its id and a fingerprint. For those that send data out, also the name, recipients, kinds of data and dates |
| `privacy_data_map.dns` | Only with DNS lookups on: the hostnames Home Assistant looked up, the first and last day, the likely integration and your choices |
| `privacy_data_map.sharing` | Only if you have turned on sharing: a log of everything sent, exactly as it was sent. It stays if you turn sharing off |
| `privacy_data_map.live_medals` | Only with live medal updates on: the last signed medals file and when the next download is due. Nothing about your home |

**Never stored:** entity states, locations, messages or history.

**Who can see it:** only administrators can open the panel, and the full map is built in memory. Anyone with an account on your Home
Assistant can read its sensors, Activity entity and repair cards. Those name integrations, never your automations, the addresses looked
up or your accounts.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Documentation

| For | |
| --- | --- |
| Users | [User guide](docs/GUIDE.md) · [Privacy notice](https://privacydatamap.org/privacy/) for the website and anything you turn on |
| Contributors | [Contributing](CONTRIBUTING.md) · [Reviewing with an AI tool or by hand](reviews/README.md) · [Knowledge base](kb/README.md) · [Writing a privacy policy for your integration](https://privacydatamap.org/policy-guide/) |
| Developers | [Design](docs/DESIGN.md) · [DNS lookups design](docs/DNS-INTEGRATION.md) · [Sharing](docs/SHARING.md) · [Decision log](docs/DECISIONS.md) · [Review site](site/README.md) · [Handover](docs/HANDOVER.md) and [status](docs/NEXT.md) |

## Licence

Code: [MIT](LICENSE). Knowledge base (`kb/`): [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), so other tools can reuse it.
