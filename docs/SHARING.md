# DNS community sharing

One choice, off by default and only offered with DNS lookups on. First released in 0.2.0. Built in 0.2.0b9 as two choices, fully automatic since
0.2.0b11, and one choice since 0.2.0b21 (24 December 2026). **Privacy comes first:** if a change here would trade a home's privacy for better
data, privacy wins.

**Used only to** find and fix the DNS servers it can't read, to check that what homes learn is right, to see how many addresses homes still can't identify, and to add addresses that ten homes agree on to the data every home gets.

| | Report | Learned answers |
| --- | --- | --- |
| When | Once a calendar week, at a random time | Each one once, at its own random time within a week; again after 90 days if it still holds |
| Sent | The fields below | A hash of one domain and one integration |
| Useful from | One home | Ten homes that agree |

**A new use needs new consent.** These uses are written under the switch on the options screen, in the Sharing tab and in the privacy notice.
Change all of them together, and ask people again.

**Why one choice.** Both parts serve DNS lookups alone, and are asked only of people who connected their own server. The cost is that nobody can
send the report without the answers, so the screen that asks says plainly that an answer reveals an integration in use. A yes to only one of the
two earlier choices was not carried over: it goes off.

**Why not without DNS lookups.** The report would hold only a version, and there would be no answers.

## Report

`HEALTH_FIELDS` in `sharing.py` and `HEALTH` in `site/worker/share.js`. Tests pin both, and the site refuses anything else.
**A field stays only if something is decided from it.**

| Field | Values | Decides |
| --- | --- | --- |
| `v` | 2 | |
| `pdm` | Version. An unusual one is `other` | Whether a newer version fixed a server that failed |
| `dns` | `telltale`, `adguard`, `pihole` | Which server to fix |
| `reading` | `waiting`, `ok`, or which kind of error | What to fix |
| `unidentified` | `learning` until learning ends, then how many: `0`, `1-5`, `6-20`, `21-50`, `51+` | Whether homes are left with addresses we should help identify, and so whether to build [the idea below](#idea-for-after-020-addresses-no-home-can-solve-alone) |
| `reload_right`, `reload_wrong` | How learning from reloads does on addresses already known, in the same bands | Whether to keep learning from reloads |

Dropped in 0.2.0b21, because nothing could be decided from them: Home Assistant's version and how it is installed (counted alone, they couldn't
say which one fails), whether learning has finished, how many were matched or likely, and with an answer, whether a reload or turning off
showed it.

The site adds one to four weekly totals (`TOTALS`: homes; version, server and reading together; unidentified; right with wrong) and
discards the report. With few homes, totals can still describe a single one, so they are never published: the Worker
emails them to the maintainer on Mondays.

## Learned answers

1. A home learns which integration looks up an address ([how](DNS-INTEGRATION.md#learning-from-reloads)).
2. It leaves out anything that could be personal (below), then sends `PBKDF2("domain|integration")`.
3. The site counts networks per hash. At **10** it answers `ask: true`, and that home later sends the two names.
4. The site checks that the names give that hash and that 10 networks sent it. Otherwise it refuses them.
5. `share-leads.yml` (Saturdays) adds the pair to `endpoints/observed.json`, rebuilds `endpoints.json`, runs the tests and
   publishes. Nobody reads or approves anything.

### From answers to every home

The rules are in `scripts/shared_answers.py`.

| Situation | What happens |
| --- | --- |
| Ten networks agree, and have for a week | Added. The week lets homes that see it differently answer |
| Homes name different integrations | Not added, and removed if already listed, unless one has five times as many as the next |
| The normal data already covers it, now or later | Not added, or removed |
| More than 20 new names in a week | The 20 with the most homes; the rest wait. A flood is more likely an attack |

**What a listed address can do is limited, because ten networks can be faked.** It is shown as Likely, with "At least ten
other homes worked this out and shared it". Anything a home knows or learns itself comes first. It never raises the
repair for an integration that says it is local. No knowledge-base entry changes: those come only from a vendor's own policy.

A home that learned a pair itself keeps answering every 90 days, so a wrong listing can be outvoted. No code check is
needed: homes already search the installed integration's code, and only answer when that finds nothing.

**Releases.** The same workflow prepares a data release every two weeks, which the maintainer approves: see [Releases](NEXT.md#releases). While the version is a
beta, the data is committed and waits for the maintainer's next release.

**We don't contact other projects.** An earlier plan was to ask developers to document an address at 50 homes. Nobody would
be there to answer them, and GitHub's rules forbid bulk automated activity.

**Report totals** need no action. They are emailed for information.

Left out before hashing, because a hash can be guessed:

- any domain found anywhere in the user's settings, including email addresses, longer text and titles. That is every integration's entry, its parts (subentries), the
  account it is for (unique ID), and all of `configuration.yaml`. If that file can't be read, nothing learned is shared until it can (since 0.2.0b29);
- names under a shared or dynamic DNS service, such as `myhouse.duckdns.org` or a storage bucket;
- integrations that aren't built in and aren't in `public_integrations.txt` (25 or more installs in Home Assistant's
  public analytics; `scripts/build_integration_list.py`);
- anything already identified by the bundled data, code or settings.

## What protects a home

- **No ID, and nothing links messages.** Each goes separately. The site's fingerprint for an answer is keyed with the
  answer itself, so two answers from one home have unrelated fingerprints. Days are stored, not times or arrival order.
- **No cookies.** Each request has a session of its own (`fresh_session`). Home Assistant's shared one keeps cookies, which could tie messages together.
- **Network addresses aren't stored.** Keyed fingerprints only: a day or two for the daily limit (40 messages a network), 8
  days for reports, 100 days for answers.
- **The hash is slow** (100,000 rounds), so guessing costs something.
- **At least an hour's delay** after turning it on, and turning it off stops everything not yet sent.
- **Two places, one setting.** The Sharing tab's switch changes the same option as the options screen, and asks in the same words: the panel reads them from the same translation, and turns nothing on if it can't show them. Green with a tick is on, grey is off; never red, because off is a fine choice.
- **The medal download is on the tab too, but isn't sharing.** It has its own heading and switch (`live_medals_set`), changes the same option as **Live medal updates** under Configure, and asks in that screen's words.
- **The user sees it all:** both places show the report as it would be sent, and the Sharing tab lists every message.
- **It is in their own record of processing** as a cloud connection.
- **It goes when DNS lookups go**, and is asked again if they come back (`_settle_sharing`). The log of what was sent stays.

## How a user can check

Nobody should have to take our word for it.

| Question | How to check |
| --- | --- |
| What would be sent? | The Sharing tab or the options screen, before turning anything on |
| What was sent? | The Sharing tab. An entry is saved **before** the message leaves, and the saved text is what is sent. It then gains the request's real headers. A test compares both with what a real server received |
| Was anything sent that isn't listed? | The user's own DNS log: each lookup of `privacydatamap.org` by Home Assistant should match an entry, or a medal download |
| Does the code do that? | The tab links to `sharing.py` at the version installed |
| What does the site keep? | It replies with each thing it stored and for how long, shown next to the message. This is the one part a user can't verify, and the tab says so. `share.js` is public |

## Limits to be open about

- **A hash is not a lock.** Whoever holds it can test guesses, so a well-known pair can be worked out before ten homes send it.
- **The threshold is the site's promise.** The home trusts the site when it says that ten agree.
- **Cloudflare sees the IP address** in transit, as with any request. We don't log it. What is kept is stored in the EU, but the
  request may pass through a Cloudflare location elsewhere.
- **It can't be undone.** With no ID, one home's share can't be found and deleted. Both places that ask say so first.
- **100 days, not longer.** A home that still holds an answer sends it again every 90 days, so it stays counted for as long as it takes part. A longer
  time would add only homes that have left, and would count one home again each time its network address changes, so ten could be far fewer homes.
- **Counting is rough.** One network block counts once per answer, so neighbours can be missed and a home that changes
  provider can count twice.
- **Settings in YAML files aren't checked** for personal domains, only those of integrations set up in the interface.
- **Reports can be faked.** Ten networks is evidence, not proof, so a listed address has little power (above).

## Idea for after 0.2.0: addresses no home can solve alone

**Not built, and not agreed.** Today a home must work an answer out by itself; others only confirm it. An address that nobody can solve alone stays
unidentified. Comparing homes could solve it: the right integration is in every home that looks the address up, and others fall away.

**Not by sending a list.** A home's full list of integrations is close to a fingerprint, and a stray address is the kind most likely to be personal.
The notice promises that we never receive that list.

**Instead, one hash per possible answer:**

1. A home has had an address it can't explain for some weeks, after learning ended.
2. For each integration that could be responsible, it sends the usual hash of address and integration, marked as possible, not as an answer. Each
   goes on its own at a random time, and nothing links them. Everything left out of answers today is left out here too.
3. The site compares how many homes sent each pair. It also needs to know how many homes see the address, or an integration nearly
   everyone has would look right. How to count that without linking messages is open.
4. Names are asked for only once ten networks agree, as now.

**Costs.** Dozens of messages for one address instead of one; each says that a home uses an integration, to anyone who can guess the pair; more use of
the daily limit; and it is a new use, so everyone must be asked again.

**Build it only if it is needed.** The test is `unidentified` in the weekly totals, which counts only once a home's learning has ended. If homes are typically
left with several, it is. If most have none or a few, fix those in the hostname data instead. It also needs ten homes with the same address.

## Not decided

It goes into 0.2.0 as it is (24 December 2026). Still open: whether ten is right, and who checks the consent wording and the
controller's duties. This is not legal advice.
