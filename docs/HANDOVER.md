# Handover: start here

Updated 2026-12-30, for whoever (person or AI) picks this up next. [NEXT.md](NEXT.md) has the full state, infrastructure
and queue; this page has what you need first.

## Where it is

| | |
| --- | --- |
| Latest release | v0.1.2 (29 December): v0.1.1 with new install steps in its README, nothing else. v0.1.1 (same day) was the privacy and safety fixes, on v0.1.0's code. Both made from a temporary branch, because `main` holds 0.2.0 |
| Next release | **0.2.0, possibly within days. Don't build it before the maintainer says so.** `main` is prepared: no beta check, no beta wording, notes written. `manifest.json` stays at a beta version until then, so that nothing can publish it by accident |
| Latest beta | v0.2.0b27 (b26 plus the 21 fixed questions, AI-read Bronze, and what still needs a review in the panel). Before it, b26 (b25 plus an end-of-learning card that lists its findings by name, and says when an integration that isn't installed was removed), 0.2.0 but for its number (feature freeze from b18 to 30 December: fixes, data and documentation only, except how often medals are downloaded, one switch for sharing and a countable release file, which the maintainer asked for): where integrations go worked out from [addresses](DESIGN.md#where-an-integration-goes), answers for unknown connections, an Exposures page you can act on, self-hosted services shown as local, the What you send page ([design](DESIGN.md#what-you-send)), integrations set up in YAML, outside AI tools, optional [sharing](SHARING.md), and DNS lookups from TelltaleDNS, AdGuard Home or Pi-hole, with alerts and an Activity entity for automations. Steps 3a to 3c of [the design](DNS-INTEGRATION.md) are done |
| Running at | The maintainer's own Home Assistant, reading his TelltaleDNS cluster |
| Marketplace listing | **In the Marketplace by default** since 29 December (hacs/default #16920, merged). Never move a released tag |

## What to do next

**First: [what is waiting for the maintainer](NEXT.md#waiting-for-the-maintainer)**, in that order.

1. **0.2.0 is the maintainer's to release.** Learning ended on 29 December with nothing unidentified. The maintainer decides after
   b24 has run and some alerts have been seen. Look for false alerts and for 5 or more unidentified domains first. Automatic data releases start after it.
2. **Watch the trial (step 3d).** Learning needs 14 days with at least 12 hours read. It ends with a summary in the panel and a
   notification.
3. **Turn every unidentified domain into a data fix.** Read the panel's "Not identified" section, find the cause in the
   integration's code, and add it to `endpoints/decisions.yaml` (`_add`) or `endpoints/homeassistant.yaml`. Then run
   `scripts/curate_endpoints.py` and `scripts/build_endpoints.py`, and push.
4. **Record how often "Likely" and "Possibly" are right.** If "Possibly" is mostly wrong, drop the timing step.
   For learning from reloads, read `timing_check` in the diagnostics (0.2.0b8 started it again from zero). To give it something to judge, let Home
   Assistant run for a few hours, then reload integrations one at a time, five minutes apart, three times each.
   No more than three evenly spaced rounds, or it takes them for an integration reloading itself.
5. **Find someone who runs AdGuard Home, and someone who runs Pi-hole.** Both readers pass against the real servers
   (`scripts/dns_lab.sh`), but nobody has used them at home. Least certain: AdGuard Home as a Home Assistant app.
6. **To build 0.2.0, when the maintainer says so:** set `manifest.json` to 0.2.0; take the note at the top and "Which version has what" out of
   the README, and "which isn't out yet" out of the guide; take "the next version" and both "Coming in version 0.2.0" out of `site/build.py`; run the tests; push; then the maintainer
   runs Actions → Release. Afterwards, update "Latest release" here and in [NEXT.md](NEXT.md).

## Known, and expected

- **0.2.0b27 can show Bronze where people have reviewed**, if its last medal download was on 30 December before the new website. The next download corrects it.
  Fixed on `main` after b27: Bronze in a downloaded file is read as Silver, because only old files have it.
- **First run of 0.2.0b3 on the live system:** 58 rows, of which 41 are certain (31 matched, 10 Home Assistant itself), 6
  are "one of" several, 9 likely and 2 not identified. 19 of the 27 integrations that send data show Observed. No alerts.
- **ZHA doesn't raise "says it's local", though it does use the internet.** zigpy, a library it needs, downloads Zigbee
  firmware lists. Home Assistant Hardware needs the same library, so the panel says "One of", which never alerts. On a
  system without Home Assistant Hardware it would alert. Decide in the trial whether "One of" should alert when every
  candidate says it is local.
- **An address reached only through a redirect isn't in any code.** The scan now follows fixed links to files, which is how
  National Grid's storage under `cloudflarestorage.com` was found. A link built while running, or one that needs a sign-in, is
  still missed. Shared cloud hosts never raise an alert.
- **Hive's sign-in host** is listed from a real lookup: its library is told the region at sign-in, so code can't show it.
- **Regions of TelltaleDNS missing** ("part of your cluster didn't answer") are read again next time, not lost.
- **TelltaleDNS privacy level 2 or 3 looks like silence.** Level 1 hides names, which is noticed. Level 2 drops devices'
  addresses and level 3 keeps no log, so nothing comes back, and a token with only `querylog:read` can't ask why. Setup
  then says it found no lookups; if it changes later, the quiet time counts as learned.

## Rules that are easy to break

- **Build for every Home Assistant home, not the maintainer's.** His is one test case. A rule or threshold needs a reason that
  holds anywhere, and a test on homes unlike his: small and large, other DNS servers, frequent restarts, caching, integrations
  that reload themselves. Never tune one to what his system shows.
- **Any signed-in user can read entities, repairs and history.** They may name integrations. Never a hostname, automation, account, or a title someone wrote.
- **Never call `async_should_expose`.** It reads like a question, but saves the answer. A test checks, and another compares settings before and after a scan.
- **No hostname in an entity's state or attributes.** The recorder keeps them. A test checks the Activity entity and sensor.
- **Only the maintainer changes the first two version numbers or makes a beta.** Automation raises the last number, for data
  only. Until 0.2.0 is out it releases nothing.
- **Every release must carry `privacy_data_map.zip`.** `hacs.json` tells the Marketplace to install it, so a release without it can't be installed.
  The Release workflow attaches it: never create a release by hand. Never rename the file: the maintainer's dashboard counts it by name.
- **Never count medal downloads**, not even as a total. The privacy notice says nothing is kept about them.
- **After a normal release, the Marketplace stops offering any beta that came out before it.** Homes on that beta stay as they are, but new testers aren't offered it until the next one. b25 and b26 came out for that reason, b26 with a fix as well.
- **No normal release while a beta is in play.** See [Releases](NEXT.md#releases).
- **Never put the DNS token, password or user name in the config entry's `options`.** Home Assistant hands
  options to connected tools, including AI assistants. They live in `data`. Don't print them, and don't ask for them in a chat.
- **Nothing about the maintainer's home goes in this repository**: no addresses, node names or account-specific hostnames.
- **A DNS reader makes only the requests in its `calls`.** Adding one means changing a test, the README and the design.
- **Never send AdGuard Home an `older_than` it didn't give you.** It answers "nothing" instead of an error.
- **Changing what sharing sends means changing the consent.** Fields are pinned in `sharing.py`, `site/worker/share.js`, tests,
  the options screen, `docs/SHARING.md` and the privacy notice. Lowering the ten-home mark needs fresh consent too.
- **Don't add a field to what is shared unless something is decided from it** (maintainer: "I really don't want any data that isn't highly useful").
- **Nobody handles learned answers.** `share-leads.yml` adds them and releases by itself, so a listed address must stay weak
  evidence: never Matched, never a "says it's local" repair. Keep that file's name: the site trusts only it.
- **Name no integration in `addresses.py`.** If one is judged wrongly, fix the rule for all like it. A test checks.
- **Hosts from the user's setup stay in memory and in the panel.** Beside the report, never in it. A test checks.
- **Nothing about automations may be shared, or enter the report.** `automations.py` stands beside the report. A test checks sharing, diagnostics and the download.
- **The Sharing tab must show what really went out.** Save first, then send that text. Don't rebuild it for display.
- **Never publish the weekly totals.** With few homes, they describe single ones.
- **Only `live_medals.py`, `dns_source.py` and `sharing.py` may open a connection.** `tests/test_privacy_guarantees.py` enforces it.
- **Changing what a `kb/<domain>.yaml` entry says resets its medal.** A new check date, or files in `kb/endpoints/`, don't.
- **Apply `site/schema.sql` changes to the live database before pushing the Worker code that needs them.** `main` deploys at once.
- **`reviews.carried_from` has to be added to the live database by hand** before the Worker that reads it is pushed: `schema.sql` can't add a column.
  Then carry the medals across, once. See [site/README.md](../site/README.md#carried-reviews).
- **`scripts/evidence.py` may need nothing but PyYAML.** Cloudflare builds the site with it.
- **Never settle a dispute, or change wording the maintainer accepted.** Claude analyses, he decides. See [DISPUTES.md](DISPUTES.md).
- **Never delete a held GitHub review from the database.** Close its issue as "not planned", or an edit brings it back. For a review file, delete the file on `main`.
- **Never remove a dispute about our own entry without a published reason.** See [DISPUTES.md](DISPUTES.md#disputes-about-our-own-policy).
- **Changed the privacy notice? Check `kb/privacy_data_map.yaml` against it.** It is our own entry, and people review it. A test compares the dates.
- **A new `kb/<domain>.yaml` needs a paragraph in `kb/_about.yaml`**, saying what the integration does. A test fails without it.
- `main` deploys the website by itself. A website change needs no release.

- **Never check out, import or run anything from a pull request in `review-pr.yml`.** It runs with this repository's rights. Never give its first job the right to write.
- **Never rename `review-merged.yml`.** The site trusts only that file, as with `kb-review.yml` and `share-leads.yml`.
- **Never publish what a reviewer said about the servers**, on the site, in an issue or in a workflow's log. It is for the maintainer.

## Reviews by pull request

Built on 30 December for 0.2.0. People review with Claude Code, Codex or by hand, and send one file: [reviews/README.md](../reviews/README.md).

- `scripts/review_file.py` shows the questions, makes the file and checks it. It decides what is valid, here and on GitHub.
- `review-pr.yml` checks a pull request and comments. A person merges. Merging by itself waits for 0.3.0 ([what it needs](DISPUTES.md#merging-by-itself)).
- `review-merged.yml` sends merged files to the site. If it fails, run it again.
- **Before the Worker code goes live**, add the column to the live database: `ALTER TABLE reviews ADD COLUMN servers TEXT NOT NULL DEFAULT '';`.
  Without it, both kinds of GitHub review fail.
- The maintainer's dashboard has to show `reviews.servers`, and reviews held for `servers`.
- Try one real pull request from a second account before telling people. GitHub has to give a fork's files through this repository's API: the tests can't show that.
- The issue form stays until the maintainer retires it.

## Release notes for 0.2.0

[releases/v0.2.0.md](releases/v0.2.0.md) is ready, and written for people coming from 0.1.1 or 0.1.0 who never saw a beta. If anything changes
before the release, change it too. The release workflow uses the file named after the version in `manifest.json`.

## How to work on it

Standing instructions for Claude are in [CLAUDE.md](../CLAUDE.md). Commands are in [CONTRIBUTING.md](../CONTRIBUTING.md#development). To publish: set the version in `manifest.json`, add
`docs/releases/v<version>.md`, push to `main` (pull first: data releases publish themselves on Saturdays), then run Actions → Release. It runs every check on that commit first, packs the integration (`scripts/pack_release.py`) and publishes nothing if one fails, so allow about three minutes. It works out whether the
version is a beta. Try it on the newest Home Assistant with `scripts/demo_home.py`, and look for our name in its log: the tests use an older one. `tests/test_upgrade.py` updates a home from v0.1.0's stored data. Update its data when a new version is what most homes have.

To install a beta: Marketplace → Privacy Data Map → Redownload, pick the version, then restart Home Assistant.

To read the live DNS results without exposing anything secret, use the `privacy_data_map/report` websocket command.

## Where things are

| Looking for | File |
| --- | --- |
| DNS design, alert rules, evidence steps | [DNS-INTEGRATION.md](DNS-INTEGRATION.md) |
| Hostname data and how it is made | [DNS-ENDPOINTS.md](DNS-ENDPOINTS.md) |
| Learning, storage, alerts, choices | `custom_components/privacy_data_map/observation.py` |
| Sharing: what is sent and why it is safe | [SHARING.md](SHARING.md), `sharing.py`, `site/worker/share.js` |
| Which integration was it | `endpoints.py`, `code_search.py` |
| The panel | `www/privacy-data-map-panel.js` |
| What Bronze takes, and its records | [AI-REVIEW.md](AI-REVIEW.md), `scripts/readings.py`, `kb/readings.json` |
| Reviews by pull request | [reviews/README.md](../reviews/README.md), `scripts/review_file.py`, `.github/scripts/review_pr.py`, `review_merged.py` |
| The management dashboard for 0.3.0: built, **not live**. Never deploy it, apply `manage/schema.sql` or set `PDM_MANAGE_ENABLED` outside its launch steps | [MANAGE.md](MANAGE.md), `manage/` |
| Disputed reviews, and the daily run that publishes corrections | [DISPUTES.md](DISPUTES.md), `scripts/disputes.py` |
| Why something is the way it is | [DECISIONS.md](DECISIONS.md) |
| The website, including the [privacy policy guide](https://privacydatamap.org/policy-guide/) | [site/README.md](../site/README.md) |
