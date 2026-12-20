# Privacy Data Map

**Know what leaves your house.** Privacy Data Map is a Home Assistant integration that shows, integration by integration, what personal data leaves your home, which company receives it, and where it goes.

> **Status:** in design. Nothing is released yet. Do not install.

## What it will show

| View | What you get |
| --- | --- |
| Record of processing | One row per integration: local or cloud, the kinds of personal data involved, the recipient, regions and retention, and how each fact is known |
| Exposures | Settings that send data out: entities exposed to voice assistants and LLM agents, remote access, backups, Companion app sensors, recorder retention |
| Change alerts | A repair issue and an event when something new starts sending data out |
| Report | A dated, plain-language export you can keep |

## How each fact is known

Every field carries one of three labels. Nothing is guessed.

| Label | Meaning |
| --- | --- |
| Observed | Read from your own Home Assistant setup (or, optionally, your DNS logs) |
| Vendor states | Taken from the vendor's published privacy policy, linked and dated, in the bundled knowledge base |
| Unknown | No knowledge-base entry yet. [Contribute one](kb/README.md) |

## Design principles

- **No network calls.** No telemetry, no update checks. The knowledge base ships inside each release.
- **Read-only.** It never changes your configuration or blocks traffic.
- **Stores labels and counts, never your data.** No entity states, locations or history are copied.
- **Facts, not verdicts.** No privacy score.
- **Not legal advice.**

## Where data is stored

Privacy Data Map writes one file, in Home Assistant's own `.storage` folder, holding integration names, data-category labels and counts. It sends nothing anywhere.

## Documentation

- [Design](docs/DESIGN.md)
- [Decision log](docs/DECISIONS.md)
- [Knowledge base and how to contribute](kb/README.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)

## Licence

Code: [MIT](LICENSE). Knowledge base (`kb/`): CC BY 4.0, so other tools can reuse it.
