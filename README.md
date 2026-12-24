# Privacy Data Map

**Know what leaves your house.** Privacy Data Map is a Home Assistant integration that shows, integration by integration, what personal data leaves your home, which company receives it, and where it goes.

> **Status:** the latest release is v0.1.0; DNS lookups and the [What you send](#what-you-send) page are on trial in beta versions. It has been submitted to the Marketplace (HACS) default list. Until it's accepted, install it through a custom repository (below). The inventory, exposures, change alerts and panel are tested on Home Assistant 2026.10 and 2026.12. The knowledge base is drafted from vendors' own policies and is being checked by people at [privacydatamap.org](https://privacydatamap.org).

> **Network calls: none, unless you ask for one.** Out of the box Privacy Data Map never connects to the internet. Normal versions have one optional exception, [live medal updates](#live-medal-updates-optional-off-by-default), which is off by default and runs only if you turn it on. Beta versions add two more, also off by default: reading [your own DNS server](#dns-lookups-beta-off-by-default) on your local network, and [sharing with the project](#sharing-with-the-project-beta-off-by-default).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/src/img/panel-record-dark.webp">
  <img alt="The Privacy panel's Record of processing for a demo home: a new-data alert for BavarianData, 15 integrations, 9 sending data to a cloud, one row per integration with the personal data it handles, the company that receives it and a review medal." src="site/src/img/panel-record-light.webp">
</picture>

_The Privacy panel in a demo home. More on [privacydatamap.org](https://privacydatamap.org)._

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
| Privacy panel (admins only) | Record of processing, Exposures, [What you send](#what-you-send), a breakdown by data category, and **Download report** (Markdown, counts only) |
| Sensors | `sensor.privacy_data_map_cloud_integrations`, `..._integrations_with_unknown_connection`, `..._entities_exposed_to_assistants`. Beta versions add `..._items_to_review` |
| Change alerts | A repair card ("New data leaving your home") plus the event `privacy_data_map_new_flow` with `flow` and `description`. Beta versions add an Activity entity and a blueprint for easy [automations](#alerts-and-automations) |
| Action | `privacy_data_map.rescan`, for administrators and automations (in v0.1.0, any signed-in user can run it) |
| Diagnostics | Counts and settings, with no entity names, addresses or passwords. The file does list your integrations, and Home Assistant adds your time zone and custom integrations, so look through it before posting it in public |
| Regional policies | Each vendor's policy for the country set in Home Assistant, where the vendor publishes different ones ([how](#regions)) |
| Options | One setting, off by default: [live medal updates](#live-medal-updates-optional-off-by-default). Beta versions add [DNS lookups](#dns-lookups-beta-off-by-default) and [sharing](#sharing-with-the-project-beta-off-by-default) |

### Alerts and automations

The Activity entity, the "Items to review" sensor and the blueprint need beta 0.2.0b7 or later. The event `privacy_data_map_new_flow` and the other sensors are in every version.

**The easy way** is the ready-made blueprint. Choose what to be told about and which phone to tell:

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmolehome%2Fha-privacy-data-map%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fprivacy_data_map%2Fprivacy_alert.yaml)

**To build your own**, use `event.privacy_data_map_activity` with the trigger **Event received**:

| Event type | When |
| --- | --- |
| `new_data_flow` | A new cloud integration, voice assistant, AI agent, remote access or backup location |
| `automation_sends` | An automation, script or anything else you set up was added or edited, and now sends something new, or sends it somewhere new. Never names it. Needs beta 0.2.0b13 |
| `new_lookup` | An integration looked up somewhere new, or nothing explains the address. Not during the 14 days of learning |
| `local_looked_up_vendor` | An integration that says it is local looked up an internet address |

The last two exist only while [DNS lookups](#dns-lookups-beta-off-by-default) are on. Each event has a `count` and a `description` that names integrations, never the address looked up, because Home Assistant's history keeps what entities say.

```yaml
alias: Privacy alert
triggers:
  - trigger: event.received
    target:
      entity_id: event.privacy_data_map_activity
    options:
      event_type:
        - new_data_flow
        - local_looked_up_vendor
actions:
  - action: notify.notify
    data:
      title: Privacy Data Map
      message: "{{ trigger.to_state.attributes.description }}"
```

`sensor.privacy_data_map_items_to_review` counts the alerts still open. It goes back to 0 once you have dealt with them.

**Imported the blueprint before 0.2.0b13?** Import it again to be offered the new alert: Home Assistant doesn't update blueprints by itself.

### System options

Home Assistant adds two switches to every integration, under **System options**. Leave both on.

| Switch | On | Off |
| --- | --- | --- |
| Enable newly added entities | Sensors added in a future version start working straight away | They are added but stay disabled until you enable them. Your existing sensors don't change |
| Enable polling for changes | Your setup is rescanned every six hours, inside Home Assistant. Nothing is sent out | It still rescans when your integrations or entities change |

Turning polling off doesn't turn off DNS lookups or live medal updates. Those are under **Configure**.

## What it will show

| View | What you get |
| --- | --- |
| Record of processing | One row per integration: cloud, local or internal, the kinds of personal data involved, the company responsible, where it says data is kept, the entry's review medal (select it to review the entry on privacydatamap.org), and a link to the policy |
| What you send (beta) | What your own automations, scripts, helpers, dashboards, voice commands and AI instructions send, and to which integration |
| Exposures | Settings that send data out or let others in, what you can do about each, and which you are fine with (beta): entities exposed to voice assistants and LLM agents, outside AI tools that can connect in and long-lived access tokens (beta), remote access, backups, Companion app sensors, recorder retention |
| Change alerts | A repair issue and an event when something new starts sending data out |
| Report | A dated, plain-language export you can keep |

## What you send

*Needs beta 0.2.0b14 or later. 0.2.0b13 had it for automations and scripts only.* The Record of processing describes integrations. **What you send** shows what *you* have set up to send: a doorbell picture to an AI service, a message to a phone, an announcement to a speaker's cloud.

It reads:

| Set up by you | For example |
| --- | --- |
| Automations and scripts | From the editor, YAML, packages or blueprints |
| Template helpers | A template button, switch or lock that runs actions |
| Dashboards | A button that sends a message when you tap it, on built-in and most custom cards |
| Alerts and voice commands | `alert` and `intent_script` in YAML |
| AI agents' instructions | A prompt that includes who is at home |

Data is followed through helpers. A message with a template sensor made from a person's location counts as location. Text you keep in a text helper is named ("From Household cars"), because we can't tell what's in it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/src/img/panel-automations-dark.webp">
  <img alt="The What you send page of a demo home: each automation, script, helper, dashboard, alert, voice command or AI instruction, what it sends, such as message text and images, which integration receives it, and whether it was in place at the start." src="site/src/img/panel-automations-light.webp">
</picture>

| When | What happens |
| --- | --- |
| Install, or updating to a version that reads more | Everything that already sends data out is listed as the baseline. No alerts |
| Something is added | One alert, if it sends data out |
| One is edited | One alert, if it now sends a new kind of data or sends to somewhere new. Rewording a message says nothing |
| Added or edited while turned off | The alert waits until it is turned on |
| One is removed | It is noted in the list, without an alert |

- **It reads how each one is set up, not what it sent.** Message text, prompts and pictures are never stored, and no template is run.
- **"Could also give away"** is what can be told from the trigger or conditions: a fixed message sent when the last person leaves still says that nobody is home.
- **It works in any language**, because it looks at entities, triggers and attachments, never at the words you wrote.
- **Local stays local.** A message to a model or phone reached only on your own network isn't listed.
- **"Can't tell where"** is for shell commands, REST commands, scripts in Python, and recipients worked out by a template.
- **Turning a cloud device on or off isn't listed.** That is part of what the integration does.
- **It is never shared.** Not with the project, even with [sharing](#sharing-with-the-project-beta-off-by-default) on, and not in the downloaded report or the diagnostics file.

It can miss templates that work out names as they run, custom integrations with unusual actions, and tools that act from outside, such as Node-RED or an AI assistant.

## How each fact is known

Each integration's connection carries one of these labels. Nothing is guessed.

| Label | Meaning |
| --- | --- |
| Declared | The integration's own manifest says how it connects. Nothing has watched your network |
| From your setup | Your configuration decides it, for example Overkiz set to the cloud API, or analytics sharing turned on |
| Likely | Worked out from the addresses in its setup or its code, which it shows (beta). Nothing proves it. If it is wrong, say so |
| You said | We couldn't be sure where it goes, so this is your answer (beta). You can undo it, and you are asked again if it gets a new address |
| Unknown | The integration does not say how it connects |
| Observed | Your DNS server saw Home Assistant look up an address the integration is known to use, with the date it was last seen. Beta versions with [DNS lookups](#dns-lookups-beta-off-by-default) on |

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
| ★ Gold | 5 or more | Well established. Needs reviews from at least three different networks, or one from GitHub |
| Disputed | – | A reviewer found a statement the source doesn't support |

A confirmed email review is worth 1 point and a GitHub review 2. Medals reset when an entry changes. By default the panel shows
medals from a snapshot bundled with the integration, refreshed every two weeks, and only when an entry's medal changes, so the integration never contacts the site.
More reviews that keep an entry at the same medal don't create an update.
[How to contribute an entry](kb/README.md). Missing an integration? [Request an addition](https://privacydatamap.org/request/).

### Live medal updates (optional, off by default)

**It happens only if you turn it on, and in normal versions it is the only internet connection Privacy Data Map can make.** It is off when you
install, and it stays off unless you open **Settings → Devices & services → Privacy Data Map → Configure** and switch it on.

| | |
| --- | --- |
| What it does | Once a day, at a random minute, downloads one file of review medal levels from `https://privacydatamap.org/api/live-medals` |
| What it sends | A plain request for that file: no identifier, no version, no query string, nothing about your home or which integrations you use. Everyone downloads the same file. Like any web request it reaches Cloudflare (the site's host) from your IP address; the site doesn't log these requests |
| What it can change | Medal levels only. The file is signed (Ed25519) and checked against a public key shipped in the integration; anything else is ignored. What the map says about data flows still changes only with releases |
| How you'll see it | While on, Privacy Data Map lists itself in your record of processing as a cloud connection, Home Assistant shows the usual "New data leaving your home" repair when you turn it on, and the panel footer says the call is on |
| Turning it off | Switch it off in the same place. Downloads stop immediately and the bundled medals apply again |

The code is in [`live_medals.py`](custom_components/privacy_data_map/live_medals.py); a test checks that no other module opens a connection, apart from the DNS reader and the sharing module below.

### DNS lookups (beta, off by default)

Only in beta versions. If you run [TelltaleDNS](https://github.com/paimonsoror/telltaledns), [AdGuard Home](https://github.com/AdguardTeam/AdGuardHome)
or [Pi-hole](https://pi-hole.net) (version 6 or later), Privacy Data Map can read which internet addresses Home Assistant looks up and work out which integration asked. Turn it on in
**Settings → Devices & services → Privacy Data Map → Configure → DNS lookups**.

| | |
| --- | --- |
| Where it connects | Only to the server you enter, and only if it is on your local network. Nothing goes to the internet |
| What it reads | Lookups made by Home Assistant itself, never by your other devices |
| What it needs | **TelltaleDNS:** a token with only `querylog:read`. **Pi-hole:** an app password, which can't change settings unless you allowed it to. **AdGuard Home:** a user name and password; it has no read-only accounts, so this one could do more, but Privacy Data Map only reads. None is needed if your server has no sign-in |
| What it stores | Hostnames, the first and last day seen, the likely integration and what you chose about it, in `.storage/privacy_data_map.dns`. Also how many of an integration's reloads a lookup followed. No times of day, and not how often anything was looked up |
| What it tells you | It learns quietly for 14 days, then shows a summary. After that, a new address raises a repair card, once, if an integration went somewhere we don't know for it or nothing explains the address. An integration that says it is local but looks up an internet address raises one straight away |
| What you can do | Mark it **Expected**, **Report it** (opens a public GitHub form with the domain only; nothing is posted until you submit it), or choose **Not now** |
| How it learns more | If an address is looked up each time one integration reloads, or stops when you turn that integration off, it is named as **Likely**. This needs nothing from you, and works for integrations we have no data on |
| What it proves | That Home Assistant asked for an address, not that it connected or what it sent |
| How you'll see it | While on, Privacy Data Map lists itself in your record of processing as a local connection, and the panel footer says so |
| Turning it off | Choose **Turn off DNS lookups** in the same place. Everything it learned is deleted, the token or password included |

Some set-ups need a little more:

| If | Then |
| --- | --- |
| AdGuard Home runs as a Home Assistant app | Enter `http://127.0.0.1:45158`, no user name or password, and keep `172.30.32.3` in the list of addresses. That is Home Assistant's own DNS service. This comes from the app's published code and hasn't been tried on a real one yet |
| Pi-hole already has an app password | Use the same one. Pi-hole has only one, and making a new one signs other apps out |
| Pi-hole uses the certificate it made for itself | Turn off **Check the security certificate** |
| Home Assistant uses two DNS servers | Only one can be read. Choose the one listed first in Home Assistant's network settings |
| Your server runs in Docker and shows every device as one address | It can't tell Home Assistant apart, so this won't work until it sees real addresses (host networking, for example) |

The code is in [`dns_source.py`](custom_components/privacy_data_map/dns_source.py) (the connection) and
[`observation.py`](custom_components/privacy_data_map/observation.py); the design is in [docs/DNS-INTEGRATION.md](docs/DNS-INTEGRATION.md).

### Sharing with the project (beta, off by default)

Only in beta versions. Privacy Data Map can't be tested in every kind of home, so you can choose to tell us how it does in yours. There are two separate choices, both off, in **Settings → Devices & services → Privacy Data Map → Configure → Share with the project**.

| | Weekly health report | Shared answers |
| --- | --- | --- |
| What it sends | Versions, kind of DNS server, whether reading works, and results in bands such as "6-20" | A hash of one address and one integration your home worked out, when nobody else could identify it |
| What it never sends | Integration names, addresses, country, time zone, any ID | Your list of integrations, full hostnames, anything from your own settings, private integrations |
| What it's used for | Only to find and fix the DNS servers and Home Assistant versions it fails on, to decide whether learning from reloads is accurate enough to keep, and when a feature can leave beta | Only to add the address to the data every home gets, automatically, once ten homes agree |
| What we keep | Weekly totals. The report itself is never stored | How many networks sent the same hash. Once ten have, your home may be asked for the two names |

- **You see it first.** The options screen shows the report exactly as it would be sent, and the panel's **Sharing** tab lists everything sent.
- **You can check it yourself.** Each message is saved in that tab before it leaves, as the exact text sent, with the request's headers and what the site said it kept. You can download the list, compare it with your own DNS server's log, and read the code of the version you run.
- **Your network address isn't stored**, only a coded fingerprint so a home isn't counted twice. Like any web request, it does reach Cloudflare, the site's host. What we keep is stored in the EU.
- **It can't be undone.** With no ID, we can't find what one home sent. Turning it off stops anything more.
- **Other homes can be wrong**, so what they work out is shown as Likely, and never on its own says that an integration isn't local. If homes disagree, it isn't used.

The code is in [`sharing.py`](custom_components/privacy_data_map/sharing.py) and [`site/worker/share.js`](site/worker/share.js). The design and its limits are in [docs/SHARING.md](docs/SHARING.md), and the [privacy notice](https://privacydatamap.org/privacy/#sharing) covers it.

## Design principles

- **No network calls unless you ask.** No telemetry and no update checks unless you turn them on. The knowledge base and medal snapshot ship inside each release. In normal versions the single exception is [live medal updates](#live-medal-updates-optional-off-by-default): optional, off by default, and listed in your own record of processing while on. Beta versions add two more on the same terms: your own DNS server on your local network, and [sharing with the project](#sharing-with-the-project-beta-off-by-default). Links in the panel only open in your browser when you click them.
- **Read-only.** It never changes your configuration or blocks traffic.
- **Stores labels and counts, never your data.** No entity states, locations, messages or history are copied. Beta versions also store the names of the automations, scripts and other things you set up that send data out, on your Home Assistant only. With DNS lookups on (beta), it also stores the hostnames Home Assistant looked up.
- **Facts, not verdicts.** No privacy score.
- **Not legal advice.**

## Where data is stored

Privacy Data Map writes one file, `.storage/privacy_data_map.baseline` (and, in beta versions, `.storage/privacy_data_map.dns` while [DNS lookups](#dns-lookups-beta-off-by-default) are on `.storage/privacy_data_map.sharing` for the log of anything you share, and `.storage/privacy_data_map.automations` for the baseline and changes on the What you send page), in Home Assistant's own config folder. It holds the data flows you have reviewed, as keys such as `integration:hive`, `assistant:cloud.alexa` or `backup:cloud.cloud`, with a label and the date of the first scan. In beta versions it also holds where you said an unknown integration goes, and fingerprints of the addresses and commands in each integration's setup, to notice a change, and the exposures you are fine with, with the kinds of entity they reached (such as `light`), never which ones. The automations file holds the id of each automation, script or other item it reads and a fingerprint of its configuration and, for those that send data out, its name, recipients, kinds of data and dates. No states, locations, messages or history are stored. The full report is built in memory and shown only to administrators. Removing the integration deletes them all. It sends nothing anywhere, unless you turn on live medal updates or sharing (see above); live medals are kept in memory only.

## How it works

| Signal | Read from |
| --- | --- |
| Local or cloud | Each integration's manifest `iot_class` (`cloud_*` = cloud, `local_*` = local, `calculated` = internal). Built-in hardware integrations (Green, Yellow, Connect ZBT) count as local. A knowledge-base entry can correct the manifest from your settings, for example Overkiz on the cloud API, or a phone that gets notifications through a push service. Integrations people often host themselves, such as Uptime Kuma, Nextcloud or ntfy, count as local when they are set up with an address on your own network ([the list](custom_components/privacy_data_map/self_hosted.py), beta). Nothing is looked up, so your own server under a public name still shows as Cloud, with a note. For the rest, see the next row. What still can't be told shows as **Unknown** until you say where it goes (beta) |
| Addresses (beta) | For every integration that says it is local or says nothing: the hosts in its settings, in YAML or the interface. If it says nothing, also those in its own code. An internet address means it likely sends data out, whatever it says. Nothing is looked up. Hosts stay in memory and appear only in the panel ([the rules](docs/DESIGN.md#where-an-integration-goes)) |
| Data categories | Entity domain and device class: location (`person`, `device_tracker`), images (`camera`), audio (`assist_satellite`), occupancy (`climate`, motion/door/window sensors), energy, security (`lock`, alarm), media, health (weight and health-named sensors) |
| Integrations set up in YAML | Their names in `configuration.yaml`, read after each start and after a reload (beta). Nothing else in the file is kept, apart from the addresses below |
| What you send | The configuration Home Assistant has loaded for automations, scripts, template helpers, dashboards, alerts, voice commands and AI agents: actions that carry text, pictures or states, and the integration behind each recipient |
| Outside AI tools | Integrations that serve the Model Context Protocol (MCP), and the number of long-lived access tokens, never whose they are or what they are called |
| Voice assistants | Home Assistant's exposed-entities settings for Assist, Alexa and Google Assistant via Home Assistant Cloud |
| LLM agents | Config entries that provide `conversation` or `ai_task` entities, and whether they may control the home (the Assist API) |
| Remote access, backups, Companion apps, recorder | Home Assistant Cloud preferences, backup settings, `mobile_app` registrations, recorder retention |

Analytics only counts as sending data when sharing is switched on.

## Documentation

- [Handover: start here to pick up the work](docs/HANDOVER.md) and [where things stand](docs/NEXT.md)
- [Design](docs/DESIGN.md) and [DNS lookups design](docs/DNS-INTEGRATION.md)
- [Decision log](docs/DECISIONS.md)
- [Knowledge base and how to contribute](kb/README.md)
- [privacydatamap.org site and review service](site/README.md)
- [Contributing](CONTRIBUTING.md)
- [Privacy notice](https://privacydatamap.org/privacy/) for the website and live medal updates
- [How to write a great privacy policy for an integration](https://privacydatamap.org/policy-guide/)
- [Security](SECURITY.md)

## Licence

Code: [MIT](LICENSE). Knowledge base (`kb/`): CC BY 4.0, so other tools can reuse it.
