# Privacy Data Map

**Know what leaves your house.** Privacy Data Map is a Home Assistant integration that shows, integration by integration, what personal data leaves your home, which company receives it, and where it goes.

> **Status:** Phase 1 (early). The inventory, exposures, change alerts and panel work and are tested on Home Assistant 2026.10 and 2026.12. The vendor knowledge base (who receives the data, where, for how long) is Phase 2, so every cloud row currently says "Not in knowledge base yet".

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
| Privacy panel (admins only) | Record of processing, Exposures, a breakdown by data category, and **Download report** (Markdown, counts only) |
| Sensors | `sensor.privacy_data_map_cloud_integrations`, `..._integrations_with_unknown_connection`, `..._entities_exposed_to_assistants` |
| Change alerts | A repair card ("New data leaving your home") plus the event `privacy_data_map_new_flow` with `flow` and `description` |
| Action | `privacy_data_map.rescan` |
| Diagnostics | Domains, counts and settings only: safe to attach to a public issue |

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
| Record of processing | One row per integration: local or cloud, the kinds of personal data involved, the recipient, regions and retention, and how each fact is known |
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

What a vendor says happens to the data comes from the bundled knowledge base: each statement is linked to the vendor's own policy and dated, and entries no person has checked yet are labelled "Needs review". [Contribute an entry](kb/README.md).

## Design principles

- **No network calls.** No telemetry, no update checks. The knowledge base ships inside each release.
- **Read-only.** It never changes your configuration or blocks traffic.
- **Stores labels and counts, never your data.** No entity states, locations or history are copied.
- **Facts, not verdicts.** No privacy score.
- **Not legal advice.**

## Where data is stored

Privacy Data Map writes one file, `.storage/privacy_data_map.baseline`, in Home Assistant's own config folder. It holds the data flows you have reviewed, as keys such as `integration:hive`, `assistant:cloud.alexa` or `backup:cloud.cloud`, with a label and the date of the first scan. No entity ids, states, locations or history are stored. The full report is built in memory and shown only to administrators. Removing the integration deletes the file. It sends nothing anywhere.

## How it works

| Signal | Read from |
| --- | --- |
| Local or cloud | Each integration's manifest `iot_class` (`cloud_*` = cloud, `local_*` = local). Custom integrations that don't declare one show as **Unknown** |
| Data categories | Entity domain and device class: location (`person`, `device_tracker`), images (`camera`), audio (`assist_satellite`), occupancy (`climate`, motion/door/window sensors), energy, security (`lock`, alarm), media, health (weight and health-named sensors) |
| Voice assistants | Home Assistant's exposed-entities settings for Assist, Alexa and Google Assistant via Home Assistant Cloud |
| LLM agents | Config entries that provide `conversation` or `ai_task` entities, and whether they may control the home (the Assist API) |
| Remote access, backups, Companion apps, recorder | Home Assistant Cloud preferences, backup settings, `mobile_app` registrations, recorder retention |

Analytics only counts as sending data when sharing is switched on.

## Documentation

- [Design](docs/DESIGN.md)
- [Decision log](docs/DECISIONS.md)
- [Knowledge base and how to contribute](kb/README.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)

## Licence

Code: [MIT](LICENSE). Knowledge base (`kb/`): CC BY 4.0, so other tools can reuse it.
