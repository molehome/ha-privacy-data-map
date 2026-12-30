# User guide

The detail behind the [README](../README.md). It describes the next version, 0.2.0, which isn't out yet. For 0.1.2, the current version, see [its own page](https://github.com/molehome/ha-privacy-data-map/tree/v0.1.2#readme).

- [How each fact is known](#how-each-fact-is-known)
- [How it works](#how-it-works)
- [Regions](#regions)
- [Alerts and automations](#alerts-and-automations)
- [System options](#system-options)
- [What you send](#what-you-send)
- [Exposures you can act on](#exposures-you-can-act-on)
- [DNS lookups](#dns-lookups-off-by-default)
- [DNS community sharing](#dns-community-sharing-off-by-default)
- [How we count homes](#how-we-count-homes)

## How each fact is known

Each integration's connection carries one of these labels, so you can see what is known and what is worked out.

| Label | Meaning |
| --- | --- |
| Declared | The integration's own manifest says how it connects. Nothing has watched your network |
| From your setup | Your configuration decides it, for example Overkiz set to the cloud API, or analytics sharing turned on |
| Likely | Worked out from the addresses in its setup or its code, which it shows. Nothing proves it. If it is wrong, say so |
| You said | We couldn't be sure where it goes, so this is your answer. You can undo it, and you are asked again if it gets a new address |
| Unknown | The integration does not say how it connects |
| Observed | Your DNS server saw Home Assistant look up an address the integration is known to use, with the date it was last seen. Only with [DNS lookups](#dns-lookups-off-by-default) on |

Connections are shown as **Cloud** (talks to a company's servers), **Local** (talks to a device on your network), **Internal** (talks to nothing; it only works things out inside Home Assistant, such as Sun or templates; the manifest calls this `calculated`) or **Unknown**.

What a vendor says happens to the data comes from the bundled knowledge base: each statement is linked to the vendor's own policy and dated.

## How it works

| Signal | Read from |
| --- | --- |
| Local or cloud | Each integration's manifest `iot_class` (`cloud_*` = cloud, `local_*` = local, `calculated` = internal). Built-in hardware integrations (Green, Yellow, Connect ZBT) count as local. A knowledge-base entry can correct the manifest from your settings, for example Overkiz on the cloud API, or a phone that gets notifications through a push service. Integrations people often host themselves, such as Uptime Kuma, Nextcloud or ntfy, count as local when they are set up with an address on your own network ([the list](../custom_components/privacy_data_map/self_hosted.py)). Nothing is looked up, so your own server under a public name still shows as Cloud, with a note. For the rest, see the next row. What still can't be told shows as **Unknown** until you say where it goes |
| Addresses | For every integration that says it is local or says nothing: the hosts in its settings, in YAML or the interface. If it says nothing, also those in its own code. An internet address means it likely sends data out, whatever it says. Nothing is looked up. Hosts stay in memory and appear only in the panel ([the rules](DESIGN.md#where-an-integration-goes)) |
| Data categories | Entity domain and device class: location (`person`, `device_tracker`), images (`camera`), audio (`assist_satellite`), occupancy (`climate`, motion/door/window sensors), energy, security (`lock`, alarm), media, health (weight and health-named sensors) |
| Integrations set up in YAML | Their names in `configuration.yaml`, read after each start and after a reload. Nothing else in the file is kept, apart from the addresses below |
| What you send | The configuration Home Assistant has loaded for automations, scripts, template helpers, dashboards, alerts, voice commands and AI agents: actions that carry text, pictures or states, and the integration behind each recipient |
| Outside AI tools | Integrations that serve the Model Context Protocol (MCP), and the number of long-lived access tokens, never whose they are or what they are called |
| Voice assistants | Home Assistant's exposed-entities settings for Assist, Alexa and Google Assistant via Home Assistant Cloud. Only saved settings are read, and nothing is saved. An entity without one shows as **not decided yet**: Home Assistant settles it when the assistant first asks |
| LLM agents | Config entries that provide `conversation` or `ai_task` entities, and whether they may control the home (the Assist API) |
| Remote access, backups, Companion apps, recorder | Home Assistant Cloud preferences, backup settings, `mobile_app` registrations, recorder retention |

Analytics only counts as sending data when sharing is switched on.

## Regions

Some vendors publish different privacy policies for different places. The knowledge base can hold one per region:
the EU and EEA, the UK, the US, Canada and Australia. Privacy Data Map picks the one that applies to you from the
country set in **Settings → System → General**. It reads that setting locally; nothing is looked up online.

| What you see | Meaning |
| --- | --- |
| No label | The vendor publishes one policy worldwide, or the knowledge base has the policy for your region |
| **Not your region** | The knowledge base doesn't have this vendor's policy for your region yet. The entry shows the policy it does have, labelled with the region it covers, so you can tell it may not apply to you |

**Selling, AI and your rights** under a company opens what its policy for your region says: whether data is sold or used for advertising, how AI is used, and
what you can ask for. "Not stated" means the policy doesn't say. It doesn't mean you lack the right: the law where you live may give it to you anyway.
"Not yet asked" means we haven't put that question to this policy yet.

A card above the record lists the integrations you use that no person has checked, those with the most entities first. It is worked out on your Home Assistant from the medals it
already has. **Not now** closes it until there is one that wasn't on the list.

To check an entry against its policy, choose **Review this** beside it. That includes our own, which says "This is us".

Entries on [privacydatamap.org](https://privacydatamap.org) have a tab for each region, and reviews count per region.
Know where a vendor's policy for your region is? [Tell us](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_entry.yml&title=Regional%20policy%3A%20).

## Alerts and automations

**The easy way** is the ready-made blueprint. Choose what to be told about and which phone to tell:

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmolehome%2Fha-privacy-data-map%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fprivacy_data_map%2Fprivacy_alert.yaml)

**To build your own**, use `event.privacy_data_map_activity` with the trigger **Event received**:

| Event type | When |
| --- | --- |
| `new_data_flow` | A new cloud integration, voice assistant, AI agent, remote access or backup location |
| `automation_sends` | An automation, script or anything else you set up was added or edited, and now sends something new, or sends it somewhere new. Never names it. |
| `new_lookup` | An integration looked up somewhere new, or nothing explains the address. Not during the 14 days of learning |
| `local_looked_up_vendor` | An integration that says it is local looked up an internet address |

The last two exist only while [DNS lookups](#dns-lookups-off-by-default) are on. Each event has a `count` and a `description` that names integrations, never the address looked up, because Home Assistant's history keeps what entities say and anyone with an account can read them. The same goes for repair cards: which address or automation it was is only in the panel.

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

The event `privacy_data_map_new_flow`, with `flow` and `description`, is there too.

## System options

Home Assistant adds two switches to every integration, under **System options**. Leave both on.

| Switch | On | Off |
| --- | --- | --- |
| Enable newly added entities | Sensors added in a future version start working straight away | They are added but stay disabled until you enable them. Your existing sensors don't change |
| Enable polling for changes | Your setup is rescanned every six hours, inside Home Assistant. Nothing is sent out | It still rescans when your integrations or entities change |

Turning polling off doesn't turn off DNS lookups or live medal updates. Those are under **Configure**. Live medal updates are in the panel too, as **Medal download** on the Medals tab (Sharing if you use DNS lookups), where you choose daily, weekly or a number of days up to 30.

## What you send

The Record of processing describes integrations. **What you send** shows what *you* have set up to send: a doorbell picture to an AI service, a message to a phone, an announcement to a speaker's cloud.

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
  <source media="(prefers-color-scheme: dark)" srcset="../site/src/img/panel-automations-dark.webp">
  <img alt="The What you send page of a demo home: each automation, script, helper, dashboard, alert, voice command or AI instruction, what it sends, such as message text and images, which integration receives it, and whether it was in place at the start." src="../site/src/img/panel-automations-light.webp">
</picture>

| When | What happens |
| --- | --- |
| Install, or updating to a version that reads more | Everything that already sends data out is listed as the baseline. No alerts |
| Something is added | One alert, if it sends data out |
| One is edited | One alert, if it now sends a new kind of data or sends to somewhere new. Rewording a message says nothing |
| Added or edited while turned off | The alert waits until it is turned on |
| One is removed | It is noted in the list, without an alert |

- **Recent changes** are at the top of the page, newest first, with the full list below them. **Clear the list** empties it.
- **It reads how each one is set up, not what it sent.** Message text, prompts and pictures are never stored, and no template is run.
- **"Could also give away"** is what can be told from the trigger or conditions: a fixed message sent when the last person leaves still says that nobody is home.
- **It works in any language**, because it looks at entities, triggers and attachments, never at the words you wrote.
- **Local stays local.** A message to a model or phone reached only on your own network isn't listed.
- **"Can't tell where"** is for shell commands, REST commands, scripts in Python, and recipients worked out by a template.
- **Turning a cloud device on or off isn't listed.** That is part of what the integration does.
- **It is never shared.** Not with the project, even with [DNS community sharing](#dns-community-sharing-off-by-default) on, and not in the downloaded report or the diagnostics file.

It can miss templates that work out names as they run, custom integrations with unusual actions, and tools that act from outside, such as Node-RED or an AI assistant.

## Exposures you can act on

Exposures are settings, not integrations, that send data out or let others in. The page lists the ones that are on, says what each does and how to change it, and has a button to the right page in Home Assistant. What is off, or stays at home, is folded away below.

**I'm fine with this** marks one as looked at. It holds while the exposure stays the same or shrinks, and is asked again if it reaches further: a camera exposed to a voice assistant for the first time, or a backup that is no longer encrypted.

## DNS lookups (off by default)

If you run [TelltaleDNS](https://github.com/paimonsoror/telltaledns), [AdGuard Home](https://github.com/AdguardTeam/AdGuardHome)
or [Pi-hole](https://pi-hole.net) (version 6 or later), Privacy Data Map can read which internet addresses Home Assistant looks up and work out which integration asked. Turn it on in
**Settings → Devices & services → Privacy Data Map → Configure → DNS lookups**.

| | |
| --- | --- |
| Where it connects | Only to the server you enter, and only if it is on your local network. Nothing goes to the internet |
| What it reads | Lookups made by Home Assistant itself, never by your other devices |
| What it needs | **TelltaleDNS:** a token with only `querylog:read`. **Pi-hole:** an app password, which can't change settings unless you allowed it to. **AdGuard Home:** a user name and password; it has no read-only accounts, so this one could do more, but Privacy Data Map only reads. None is needed if your server has no sign-in |
| What it stores | Hostnames, the first and last day seen, the likely integration and what you chose about it, in `.storage/privacy_data_map.dns`. Also how many of an integration's reloads a lookup followed. No times of day, and not how often anything was looked up |
| What it tells you | It learns quietly for 14 days, then lists what it found: each address, and the integration it belongs to. After that, a new address raises a repair card, once, if an integration went somewhere we don't know for it or nothing explains the address. An integration that says it is local but looks up an internet address raises one straight away |
| What you can do | Mark it **Expected**, **Report it** (opens a public GitHub form with the domain only; nothing is posted until you submit it), or choose **Not now** |
| How it learns more | If an address is looked up each time one integration reloads, or stops when you turn that integration off, it is named as **Likely**. This needs nothing from you, and works for integrations we have no data on |
| What it proves | That Home Assistant asked for an address, not that it connected or what it sent |
| How you'll see it | While on, Privacy Data Map lists itself in your record of processing as a local connection, and the panel footer says so |
| Turning it off | Choose **Turn off DNS lookups** in the same place. Everything it learned is deleted, the token or password included |

TelltaleDNS has been used in a real home. AdGuard Home and Pi-hole have been tested against the real servers, but not yet in
someone's home, so please [report](https://github.com/molehome/ha-privacy-data-map/issues/new?template=bug_report.yml) anything odd.

Some set-ups need a little more:

| If | Then |
| --- | --- |
| AdGuard Home runs as a Home Assistant app | Enter `http://127.0.0.1:45158`, no user name or password, and keep `172.30.32.3` in the list of addresses. That is Home Assistant's own DNS service. This comes from the app's published code and hasn't been tried on a real one yet |
| Pi-hole already has an app password | Use the same one. Pi-hole has only one, and making a new one signs other apps out |
| Pi-hole uses the certificate it made for itself | Turn off **Check the security certificate** |
| Home Assistant uses two DNS servers | Only one can be read. Choose the one listed first in Home Assistant's network settings |
| Your server runs in Docker and shows every device as one address | It can't tell Home Assistant apart, so this won't work until it sees real addresses (host networking, for example) |

The code is in [`dns_source.py`](../custom_components/privacy_data_map/dns_source.py) (the connection) and
[`observation.py`](../custom_components/privacy_data_map/observation.py); the design is in [docs/DNS-INTEGRATION.md](DNS-INTEGRATION.md).

## DNS community sharing (off by default)

It needs [DNS lookups](#dns-lookups-off-by-default): without them there is nothing useful to share, so it isn't offered. It is one choice with one purpose, making DNS lookups work better in every home. Turn it on or off with the switch on the panel's **Sharing** tab, or in **Settings → Devices & services → Privacy Data Map → Configure → DNS community sharing**: they are the same setting.

| | How well DNS lookups work, once a week | What your home has learned |
| --- | --- | --- |
| What it sends | The version of Privacy Data Map, the kind of DNS server, whether reading works, how many addresses nothing explains, and how often learning was right, in bands such as "6-20" | A hash of one address and one integration your home worked out, when nobody else could identify it. It says that your home uses that integration |
| What it never sends | Integration names, addresses, country, time zone, cookies, any ID | Your list of integrations, full hostnames, anything from your own settings, private integrations |
| What we keep | Four weekly totals. The report itself is never stored | How many networks sent the same hash. Once ten have, your home may be asked for the two names, which then become public |

It is used only to find and fix the DNS servers it can't read, to check that what homes learn is right, to see how many addresses homes still can't identify, and to add addresses that ten homes agree on to the data every home gets.

- **You see it first.** Before you turn it on, you see the report exactly as it would be sent, and the panel's **Sharing** tab lists everything sent.
- **Turning off DNS lookups turns it off too,** and you are asked again if you add them back. The list of what was sent stays.
- **You can check it yourself.** Each message is saved in that tab before it leaves, as the exact text sent, with the request's headers and what the site said it kept. You can download the list, compare it with your own DNS server's log, and read the code of the version you run.
- **Your network address isn't stored**, only a coded fingerprint so a home isn't counted twice. Like any web request, it does reach Cloudflare, the site's host. What we keep is stored in the EU.
- **It can't be undone.** With no ID, we can't find what one home sent. Turning it off stops anything more.
- **Other homes can be wrong**, so what they work out is shown as Likely, and never on its own says that an integration isn't local. If homes disagree, it isn't used.

The code is in [`sharing.py`](../custom_components/privacy_data_map/sharing.py) and [`site/worker/share.js`](../site/worker/share.js). The design and its limits are in [docs/SHARING.md](SHARING.md), and the [privacy notice](https://privacydatamap.org/privacy/#sharing) covers it.

## How we count homes

GitHub counts how many times each release is downloaded. We see only the total, and use it to know roughly how many homes use Privacy Data Map.

- **Your Home Assistant sends nothing extra.** The Marketplace (or HACS) already fetched each release from GitHub, and still does. Privacy Data Map isn't involved.
- **We never see who.** No addresses, countries or times: one number per release, which [GitHub shows to anyone](https://api.github.com/repos/molehome/ha-privacy-data-map/releases).
- **It isn't linked to anything else**, such as reviews or DNS community sharing. We don't count medal downloads.
