# Privacy Data Map

**Know what leaves your house.** Privacy Data Map is a Home Assistant integration that shows, integration by integration, what personal data leaves your home, which company receives it, and where it goes.

> **Status:** v0.1.1. Until it's listed in the Marketplace by default, install it through a custom repository (below). The inventory, exposures, change alerts and panel are tested on Home Assistant 2026.10 and 2026.12. The knowledge base is drafted from vendors' own policies and is being checked by people at [privacydatamap.org](https://privacydatamap.org).

> **Network calls: none, unless you turn one on.** Out of the box Privacy Data Map never connects to the internet. This version has one you can turn on: [live medal updates](#live-medal-updates-optional-off-by-default). 0.2.0 adds two more, also off by default. [What changes and what doesn't](#coming-in-020)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/src/img/panel-record-dark.webp">
  <img alt="The Privacy panel's Record of processing for a demo home: a new-data alert for BavarianData, 15 integrations, 9 sending data to a cloud, one row per integration with the personal data it handles, the company that receives it and a review medal." src="site/src/img/panel-record-light.webp">
</picture>

_The Privacy panel in a demo home. More on [privacydatamap.org](https://privacydatamap.org)._

## What's new in 0.1.1

Privacy and safety fixes only. No new features, and nothing new is sent anywhere. [Release notes](docs/releases/v0.1.1.md), with what to check after updating.

| Fixed in 0.1.1 | Before |
| --- | --- |
| Scans only read voice assistant settings. Entities you haven't decided about show as "not decided yet" | A scan could save Home Assistant's default for them, usually "not exposed" for Alexa and Google |
| Google Drive backups are called "Google Drive" | Alerts, the stored file and the downloaded report held the account's email address |
| AI agents go by their integration's name in alerts and the downloaded report | They used the name you gave them |
| Medal downloads, if you turned them on, can't carry cookies | They used Home Assistant's shared session |
| Only administrators and automations can run `privacy_data_map.rescan` | Any user could |
| The stored file is private | Other accounts on the same machine could read it |
| Reloading during a scan is safe | It could stop later scans until a restart |

## Coming in 0.2.0

**Not in this version.** 0.2.0 is being tested as a beta.

- **What you send:** a page listing what your own automations, scripts, dashboards, voice commands and AI instructions send out, and to whom, with an alert when that changes.
- **DNS lookups (optional, off by default):** checks the map against your own TelltaleDNS, AdGuard Home or Pi-hole, on your local network.
- **Exposures you can act on:** how to change each one, or mark it as fine with you.
- **Alerts on your phone,** with a ready-made blueprint, and an Activity entity for your own automations.
- **DNS community sharing (optional, off by default):** helps identify addresses nobody could name. You see everything before it is sent.
- **A more complete map:** integrations set up in YAML, services you host yourself, phone notifications and outside AI tools.

**What changes about your data in 0.2.0:**

| | 0.1.1 | 0.2.0 |
| --- | --- | --- |
| Connections you can turn on | Medal downloads | Medal downloads, your own DNS server on your local network, and DNS community sharing with privacydatamap.org |
| Telemetry | None | None, unless you turn on DNS community sharing. It never sends your list of integrations, your settings or an ID, and shows you each message |
| Kept on your Home Assistant | The data flows you have reviewed | Also the names of automations and other things you set up that send data out and, if you use them, DNS results and what was shared |

**What stays the same:** every connection is off until you turn it on. Updating turns nothing on, and saying yes to medals isn't a yes to anything else. It never changes your setup.

[The full list](https://github.com/molehome/ha-privacy-data-map/blob/main/docs/releases/v0.2.0.md)

## Install

Requires Home Assistant 2026.10 or later.

**Marketplace (HACS)**

1. In Home Assistant open **Marketplace** (or HACS), then the menu ⋮ → **Custom repositories**.
2. Add `https://github.com/molehome/ha-privacy-data-map` with type **Integration**.
3. Find **Privacy Data Map**, select **Download**, then restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration → Privacy Data Map**.

**Manual**

Copy `custom_components/privacy_data_map` into your Home Assistant `config/custom_components/` folder, restart, then add the integration as in step 4.

A **Privacy** item appears in the sidebar for administrators. The first scan runs once Home Assistant has finished starting; whatever exists then becomes the baseline, so you are only alerted to *new* data flows after that.

## What you get

| Feature | Details |
| --- | --- |
| Privacy panel (admins only) | Record of processing, Exposures, a breakdown by data category, and **Download report** (Markdown). The report lists your integrations, with counts but no names of entities, accounts or anything you named yourself |
| Sensors | `sensor.privacy_data_map_cloud_integrations`, `..._integrations_with_unknown_connection`, `..._entities_exposed_to_assistants` |
| Change alerts | A repair card ("New data leaving your home") plus the event `privacy_data_map_new_flow` with `flow` and `description` |
| Action | `privacy_data_map.rescan`, for administrators and automations |
| Diagnostics | Counts and settings, with no entity or account names. The file does list your integrations, and Home Assistant adds details such as your time zone, so look through it before posting it in public |
| Regional policies | Each vendor's policy for the country set in Home Assistant, where the vendor publishes different ones ([how](#regions)) |
| Options | One setting, off by default: [live medal updates](#live-medal-updates-optional-off-by-default) |

Example automation for the change alert:

```yaml
automation:
  - alias: Privacy alert
    triggers:
      - trigger: event
        event_type: privacy_data_map_new_flow
    actions:
      - action: notify.notify
        data:
          title: New data leaving the house
          message: "{{ trigger.event.data.description }}"
```

## What it will show

| View | What you get |
| --- | --- |
| Record of processing | One row per integration: cloud, local or internal, the kinds of personal data involved, the company responsible, where it says data is kept, the entry's review medal (select it to review the entry on privacydatamap.org), and a link to the policy |
| Exposures | Settings that send data out: entities exposed to voice assistants and LLM agents, remote access, backups, Companion app sensors, recorder retention |
| Change alerts | A repair issue and an event when something new starts sending data out |
| Report | A dated, plain-language export you can keep |

## How each fact is known

Each integration's connection carries one of these labels. Nothing is guessed.

| Label | Meaning |
| --- | --- |
| Declared | The integration's own manifest says how it connects. Nothing has watched your network |
| From your setup | Your configuration decides it, for example Overkiz set to the cloud API, or analytics sharing turned on |
| Unknown | The integration does not say how it connects |
| Observed | Reserved for traffic seen in your DNS logs (planned) |

Connections are shown as **Cloud** (talks to a company's servers), **Local** (talks to a device on your network), **Internal** (talks to nothing; it only works things out inside Home Assistant, such as Sun or templates; the manifest calls this `calculated`) or **Unknown**.

What a vendor says happens to the data comes from the bundled knowledge base: each statement is linked to the vendor's own policy and dated.

## Regions

Some vendors publish different privacy policies for different places. The knowledge base can hold one per region:
the EU and EEA, the UK, the US, Canada and Australia. Privacy Data Map picks the one that applies to you from the
country set in **Settings → System → General**. It reads that setting locally; nothing is looked up online.

| What you see | Meaning |
| --- | --- |
| No label | The vendor publishes one policy worldwide, or the knowledge base has the policy for your region |
| **Not your region** | The knowledge base doesn't have this vendor's policy for your region yet. The entry shows the policy it does have, labelled with the region it covers, so you can tell it may not apply to you |

Entries on [privacydatamap.org](https://privacydatamap.org) have a tab for each region, and reviews count per region.
Know where a vendor's policy for your region is? [Tell us](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_entry.yml&title=Regional%20policy%3A%20).

## Reviews and medals

Anyone can check an entry against its sources at [privacydatamap.org](https://privacydatamap.org), confirming by email,
or by opening a [review issue](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_review.yml) on GitHub.

| Medal | Points | Meaning |
| --- | --- | --- |
| Needs review | 0 | Drafted from the vendor's policy; no person has checked it |
| ★ Bronze | 1 | Confirmed once |
| ★ Silver | 2 to 4 | Confirmed more than once, or by a GitHub reviewer |
| ★ Gold | 5 or more | Well established |
| Disputed | – | A reviewer found a statement the source doesn't support |

A confirmed email review is worth 1 point and a GitHub review 2. Medals reset when an entry changes. By default the panel shows
medals from a snapshot bundled with the integration, refreshed every two weeks, and only when an entry's medal changes, so the integration never contacts the site.
More reviews that keep an entry at the same medal don't create an update.
[How to contribute an entry](kb/README.md). Missing an integration? [Request an addition](https://privacydatamap.org/request/).

### Live medal updates (optional, off by default)

**It happens only if you turn it on, and it is the only network call in this version.** It is off when you
install, and it stays off unless you open **Settings → Devices & services → Privacy Data Map → Configure** and switch it on.

| | |
| --- | --- |
| What it does | Once a day, at a random minute, and a few minutes after Home Assistant starts, downloads one file of review medal levels from `https://privacydatamap.org/api/live-medals` |
| What it sends | A plain request for that file: no identifier, no version, no query string, nothing about your home or which integrations you use. Everyone downloads the same file. Like any web request it reaches Cloudflare (the site's host) from your IP address; the site doesn't log these requests |
| What it can change | Medal levels only. The file is signed (Ed25519) and checked against a public key shipped in the integration; anything else is ignored. What the map says about data flows still changes only with releases |
| How you'll see it | While on, Privacy Data Map lists itself in your record of processing as a cloud connection, Home Assistant shows the usual "New data leaving your home" repair when you turn it on, and the panel footer says the call is on |
| Turning it off | Switch it off in the same place. Downloads stop immediately and the bundled medals apply again |

The code is in [`live_medals.py`](custom_components/privacy_data_map/live_medals.py); a test checks that no other module opens a connection.

## Design principles

- **No network calls unless you turn one on.** That stays true in every version. This one has no telemetry and no update checks. The knowledge base and medal snapshot ship inside each release. The one you can turn on in this version is [live medal updates](#live-medal-updates-optional-off-by-default): optional, off by default, and listed in your own record of processing while on. Links in the panel only open in your browser when you click them.
- **Read-only.** It never changes your configuration or blocks traffic. Voice assistant settings are read without saving Home Assistant's defaults.
- **Stores labels and counts, never your data.** No entity states, locations or history are copied.
- **Facts, not verdicts.** No privacy score.
- **Not legal advice.**

## Where data is stored

Privacy Data Map writes one file, `.storage/privacy_data_map.baseline`, in Home Assistant's own config folder. It holds the data flows you have reviewed, as keys such as `integration:hive`, `assistant:cloud.alexa` or `backup:cloud:` and a fingerprint, with a label and the date of the first scan. No account names, entity ids, states, locations or history are stored. The full report is built in memory and shown only to administrators. Anyone signed in to your Home Assistant can see the sensors and repair cards, which name integrations and give counts, and Home Assistant keeps their history as it does for any other. Removing the integration deletes the file. This version sends nothing anywhere, unless you turn on live medal updates (see above); live medals are kept in memory only.

## How it works

| Signal | Read from |
| --- | --- |
| Local or cloud | Each integration's manifest `iot_class` (`cloud_*` = cloud, `local_*` = local, `calculated` = internal). Built-in hardware integrations (Green, Yellow, Connect ZBT) count as local. A knowledge-base entry can correct the manifest from your settings, for example Overkiz on the cloud API. Custom integrations that declare nothing show as **Unknown** |
| Data categories | Entity domain and device class: location (`person`, `device_tracker`), images (`camera`), audio (`assist_satellite`), occupancy (`climate`, motion/door/window sensors), energy, security (`lock`, alarm), media, health (weight and health-named sensors) |
| Voice assistants | Home Assistant's exposed-entities settings for Assist, Alexa and Google Assistant via Home Assistant Cloud. Only saved settings are read. An entity without one shows as **not decided yet**: Home Assistant settles it when the assistant first asks |
| LLM agents | Config entries that provide `conversation` or `ai_task` entities, and whether they may control the home (the Assist API) |
| Remote access, backups, Companion apps, recorder | Home Assistant Cloud preferences, backup settings, `mobile_app` registrations, recorder retention |

Analytics only counts as sending data when sharing is switched on.

## Download counts

GitHub counts how many times each release is downloaded. We see only the total, never who, and use it to know roughly how many homes use Privacy Data Map. It sends nothing for this: the Marketplace already fetched releases from GitHub. [More in the privacy notice](https://privacydatamap.org/privacy/#downloads).

## Documentation

- [Where things stand and what's next](docs/NEXT.md)
- [Design](docs/DESIGN.md)
- [Decision log](docs/DECISIONS.md)
- [Knowledge base and how to contribute](kb/README.md)
- [privacydatamap.org site and review service](site/README.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)

## Licence

Code: [MIT](LICENSE). Knowledge base (`kb/`): CC BY 4.0, so other tools can reuse it.
