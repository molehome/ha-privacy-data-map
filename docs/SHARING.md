# Sharing with the project

Built in 0.2.0b9 (23 December 2026), in beta versions with DNS lookups. Two choices, each off by default. **Privacy
comes first:** if a change here would trade a home's privacy for better data, privacy wins.

| | Health report | Shared answers |
| --- | --- | --- |
| Used only to | Find and fix the DNS servers and Home Assistant versions it fails on; decide whether learning from reloads is accurate enough to keep; decide when a feature can leave beta | Add an address to the data every home gets; at 50 homes, ask the integration's developer to document it |
| When | Once a calendar week, at a random time | Each one once, at its own random time within a week; again after 90 days if it still holds |
| Sent | The fields below | A hash of one domain and one integration, and whether a reload or turning off showed it |
| Useful from | One home | Ten homes that agree |

**A new use needs new consent.** These uses are written under each switch, in the Sharing tab and in the privacy notice. Change
all of them together, and ask people again.

## Health report

`HEALTH_FIELDS` in `sharing.py` and `HEALTH` in `site/worker/share.js`. Tests pin both, and the site refuses anything else.

| Field | Values |
| --- | --- |
| `v` | 1 |
| `pdm`, `ha` | Versions; Home Assistant's without the patch number. An unusual version of ours is `other` |
| `install` | `os`, `container`, `core`, `other` |
| `dns` | `none`, `telltale`, `adguard`, `pihole` |
| `reading` | `off`, `waiting`, `ok`, or which kind of error |
| `learning` | `off`, `running`, `done` |
| `matched`, `likely`, `unidentified` | How many lookups, in bands: `0`, `1-5`, `6-20`, `21-50`, `51+` |
| `reload_right`, `reload_wrong` | How learning from reloads does on addresses already known, in the same bands |

The site adds one to a weekly total for each field (and for two pairs: server with reading, right with wrong) and
discards the report. With few homes, totals can still describe a single one, so they are never published: the Worker
emails them to the maintainer on Mondays.

## Shared answers

1. A home learns which integration looks up an address ([how](DNS-INTEGRATION.md#learning-from-reloads)).
2. It leaves out anything that could be personal (below), then sends `PBKDF2("domain|integration")`.
3. The site counts networks per hash. At **10** it answers `ask: true`, and that home later sends the two names.
4. The site checks that the names give that hash and that 10 networks sent it. Otherwise it refuses them.
5. `share-leads.yml` (Saturdays) opens one issue per name **in this repository**. At **50** it is confirmed and the issue
   gains a draft for the integration's own project. If homes name different integrations, it is disputed.
6. **A person decides whether to send that draft.** Reports can be faked, a wrong complaint is public, and GitHub's
   rules forbid bulk automated activity.

Left out before hashing, because a hash can be guessed:

- any domain found anywhere in the user's settings, including email addresses, longer text and entry titles;
- names under a shared or dynamic DNS service, such as `myhouse.duckdns.org` or a storage bucket;
- integrations that aren't built in and aren't in `public_integrations.txt` (25 or more installs in Home Assistant's
  public analytics; `scripts/build_integration_list.py`);
- anything already identified by the bundled data, code or settings.

## What protects a home

- **No ID, and nothing links messages.** Each goes separately. The site's fingerprint for an answer is keyed with the
  answer itself, so two answers from one home have unrelated fingerprints. Days are stored, not times or arrival order.
- **Network addresses aren't stored.** Keyed fingerprints only: a day or two for the daily limit (40 messages a network), 8
  days for reports, 100 days for answers.
- **The hash is slow** (100,000 rounds), so guessing costs something.
- **At least an hour's delay** after turning either on, and turning it off stops everything not yet sent.
- **The user sees it all:** the options screen shows the report as it would be sent, and the Sharing tab lists every message.
- **It is in their own record of processing** as a cloud connection.

## How a user can check

Nobody should have to take our word for it.

| Question | How to check |
| --- | --- |
| What would be sent? | The options screen, before turning anything on |
| What was sent? | The Sharing tab. An entry is saved **before** the message leaves, and the saved text is what is sent. It then gains the request's real headers. A test compares both with what a real server received |
| Was anything sent that isn't listed? | The user's own DNS log: each lookup of `privacydatamap.org` by Home Assistant should match an entry, or a daily medal update |
| Does the code do that? | The tab links to `sharing.py` at the version installed |
| What does the site keep? | It replies with each thing it stored and for how long, shown next to the message. This is the one part a user can't verify, and the tab says so. `share.js` is public |

## Limits to be open about

- **A hash is not a lock.** Whoever holds it can test guesses, so a well-known pair can be worked out before ten homes send it.
- **The threshold is the site's promise.** The home trusts the site when it says that ten agree.
- **Cloudflare sees the IP address** in transit, as with any request. We don't log it.
- **It can't be undone.** With no ID, one home's share can't be found and deleted. The options screen says so first.
- **Counting is rough.** One network block counts once per answer, so neighbours can be missed and a home that changes
  provider can count twice.
- **Settings in YAML files aren't checked** for personal domains, only those of integrations set up in the interface.
- **Reports can be faked.** Ten or fifty networks is evidence, not proof.

## Not decided

To settle once the maintainer's learning period ends (about 29 December 2026): whether ten is right, whether this goes
into 0.2.0 as it is, and who checks the consent wording and the controller's duties. This is not legal advice.
