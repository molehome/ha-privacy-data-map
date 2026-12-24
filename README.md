# Privacy Data Map

[![Release](https://img.shields.io/github/v/release/molehome/ha-privacy-data-map)](https://github.com/molehome/ha-privacy-data-map/releases)
[![Validate](https://github.com/molehome/ha-privacy-data-map/actions/workflows/validate.yml/badge.svg)](https://github.com/molehome/ha-privacy-data-map/actions/workflows/validate.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)

**Know what leaves your house.** Privacy Data Map is a Home Assistant integration that shows, integration by integration, what personal data leaves your home, which company receives it, and what that company says it does with it.

- **Runs on your Home Assistant.** No account, no telemetry, and no network calls unless you turn one on.
- **Changes nothing.** It reads your setup. It never edits your integrations or blocks traffic.
- **Shows its evidence.** Every fact says how it is known, and links to the vendor's own policy where there is one.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/src/img/panel-record-dark.webp">
  <img alt="The Privacy panel's Record of processing for a demo home: a new-data alert for BavarianData, 15 integrations, 9 sending data to a cloud, one row per integration with the personal data it handles, the company that receives it and a review medal." src="site/src/img/panel-record-light.webp">
</picture>

_The Privacy panel in a demo home. More on [privacydatamap.org](https://privacydatamap.org)._

## Install

Requires Home Assistant 2026.10 or later.

**Marketplace (HACS)**

1. Open **Marketplace** (or HACS), then the menu ⋮ → **Custom repositories**.
2. Add `https://github.com/molehome/ha-privacy-data-map` with type **Integration**.
3. Find **Privacy Data Map**, select **Download**, then restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration → Privacy Data Map**. There is nothing to fill in.

**By hand:** copy `custom_components/privacy_data_map` into `config/custom_components/`, restart, then do step 4.

**Privacy** appears in the sidebar for administrators. The first scan runs once Home Assistant has started. What it finds is your starting point, so you are only alerted to *new* data flows after that.

**To remove it:** delete Privacy Data Map under **Settings → Devices & services**, which also deletes everything it stored. Then remove it in the Marketplace and restart.

## What you get

| | |
| --- | --- |
| **Record of processing** | One row per integration: cloud, local or internal, the kinds of personal data involved, the company responsible, where it says data is kept, and a link to its policy |
| **Exposures** | Settings that send data out or let others in: voice assistants, AI agents, remote access, backups, Companion apps and how long history is kept |
| **Alerts** | A repair card, "New data leaving your home", when something new starts sending data out. Also the event `privacy_data_map_new_flow`, with `flow` and `description` |
| **Report** | A dated Markdown export of the whole map, with counts but no entity names |
| **Sensors** | `sensor.privacy_data_map_cloud_integrations`, `..._integrations_with_unknown_connection` and `..._entities_exposed_to_assistants` |
| **Action** | `privacy_data_map.rescan` scans now. It also scans every six hours and when your setup changes |
| **Diagnostics** | Counts and settings, with no entity names, addresses or passwords. The file does list your integrations, and Home Assistant adds your time zone, so look through it before posting it in public |

## How it knows

| Question | Answered from |
| --- | --- |
| Does it leave my home? | What the integration declares, and your own settings where they decide it |
| What kind of data is it? | The entities it provides: location, images, audio, occupancy, energy, security, media, health |
| Who gets it, and what do they do with it? | A knowledge base of more than 200 services that ships with each release. Every statement is dated and links to the vendor's own policy, for [your region](docs/GUIDE.md#regions) where they differ |

**Limits.** It shows how integrations are set up and what vendors say, not what was sent. It is not legal advice, and there is no privacy score. More in [how each fact is known](docs/GUIDE.md#how-each-fact-is-known).

## Reviews and medals

The knowledge base was drafted from vendors' policies, with AI help, and people are checking it. Until someone has, an entry says **Needs review**. Anyone can check one at [privacydatamap.org](https://privacydatamap.org), or with a [review issue](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_review.yml) on GitHub.

| Medal | Points | Meaning |
| --- | --- | --- |
| Needs review | 0 | No person has checked it |
| ★ Bronze | 1 | Confirmed once |
| ★ Silver | 2 to 4 | Confirmed more than once, or by a GitHub reviewer |
| ★ Gold | 5 or more | Well established. Needs reviews from at least three different networks, or one from GitHub |
| Disputed | – | A reviewer found a statement the source doesn't support |

A review confirmed by email is worth 1 point and one from GitHub 2. Medals reset when what an entry says changes, and reach you with each release. Is an integration missing? [Request it](https://privacydatamap.org/request/), or [contribute an entry](kb/README.md).

## Live medal updates (optional, off by default)

**It happens only if you turn it on, and in normal versions it is the only internet connection Privacy Data Map can make.** It is off when you
install, and it stays off unless you open **Settings → Devices & services → Privacy Data Map → Configure** and switch it on.

| | |
| --- | --- |
| What it does | Once a day, at a random minute, downloads one file of review medal levels from `https://privacydatamap.org/api/live-medals` |
| What it sends | A plain request for that file: no identifier, no version, no query string, nothing about your home or which integrations you use. Everyone downloads the same file. Like any web request it reaches Cloudflare (the site's host) from your IP address; the site doesn't log these requests |
| What it can change | Medal levels only. The file is signed (Ed25519) and checked against a public key shipped in the integration; anything else is ignored. What the map says about data flows still changes only with releases |
| How you'll see it | While on, Privacy Data Map lists itself in your record of processing as a cloud connection, Home Assistant shows the usual "New data leaving your home" repair when you turn it on, and the panel footer says the call is on |
| Turning it off | Switch it off in the same place. Downloads stop immediately and the bundled medals apply again |

The code is in [`live_medals.py`](custom_components/privacy_data_map/live_medals.py); a test checks that no other module opens a connection, apart from the two beta options below.

## Your data

| | |
| --- | --- |
| **Network calls** | None, unless you turn on [live medal updates](#live-medal-updates-optional-off-by-default). Links in the panel open in your browser only when you select them |
| **Stored** | One file on your Home Assistant, `.storage/privacy_data_map.baseline`: the data flows you have seen, as keys such as `integration:hive`, with a label and the date of the first scan |
| **Never stored** | Entity states, locations, messages or history |
| **Who can see it** | Administrators only. The full map is built in memory |

Beta versions store and can do more, as described [below](#beta-versions). To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Beta versions

What is coming in 0.2.0, on trial now. To try it, open Privacy Data Map in the Marketplace and turn on beta versions.

| | |
| --- | --- |
| [What you send](docs/GUIDE.md#what-you-send) | What your own automations, scripts, helpers, dashboards, voice commands and AI instructions send, and to whom |
| [Addresses](docs/GUIDE.md#how-it-works) | Integrations that say they are local, or say nothing, are checked against the addresses in their setup. If we can't tell or get it wrong, you can say |
| [Exposures you can act on](docs/GUIDE.md#exposures-you-can-act-on) | How to change each one, or mark it as fine with you |
| [Alerts without YAML](docs/GUIDE.md#alerts-and-automations) | A blueprint, an Activity entity and an "Items to review" sensor |
| [DNS lookups](docs/GUIDE.md#dns-lookups-beta-off-by-default) | Off by default. Checks the map against your own TelltaleDNS, AdGuard Home or Pi-hole, on your local network |
| [DNS community sharing](docs/GUIDE.md#dns-community-sharing-beta-off-by-default) | Off by default, and only offered with DNS lookups on. Helps make them work better in every home. You see exactly what is sent, before and after |

They also store, on your Home Assistant only:

| File in `.storage` | Holds |
| --- | --- |
| `privacy_data_map.baseline` | As above, plus where you said an integration goes, the exposures you are fine with (as kinds of entity, never which ones), and fingerprints of addresses and commands, to notice a change |
| `privacy_data_map.automations` | For each automation, script or other item it reads: its id and a fingerprint. For those that send data out, also the name, recipients, kinds of data and dates |
| `privacy_data_map.dns` | Only with DNS lookups on: the hostnames Home Assistant looked up, the first and last day, the likely integration and your choices |
| `privacy_data_map.sharing` | A log of everything shared, exactly as it was sent |
| `privacy_data_map.live_medals` | Only with live medal updates on: the last signed medals file and when the next download is due. Nothing about your home |

## Documentation

| For | |
| --- | --- |
| Users | [User guide](docs/GUIDE.md) · [Privacy notice](https://privacydatamap.org/privacy/) for the website and anything you turn on |
| Contributors | [Contributing](CONTRIBUTING.md) · [Knowledge base](kb/README.md) · [Writing a privacy policy for your integration](https://privacydatamap.org/policy-guide/) |
| Developers | [Design](docs/DESIGN.md) · [DNS lookups design](docs/DNS-INTEGRATION.md) · [Sharing](docs/SHARING.md) · [Decision log](docs/DECISIONS.md) · [Review site](site/README.md) · [Handover](docs/HANDOVER.md) and [status](docs/NEXT.md) |

## Licence

Code: [MIT](LICENSE). Knowledge base (`kb/`): [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), so other tools can reuse it.
