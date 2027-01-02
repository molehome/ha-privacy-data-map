# Where things stand and what's next

Last updated: 2027-01-02. **v0.2.2 is the latest release**, out since 11:16 UTC that day. The feature freeze was lifted on 30 December for the [fixed questions](#waiting-for-the-maintainer) only. New here? Read
[HANDOVER.md](HANDOVER.md) first.

## Waiting for the maintainer

**The website, the fixed questions and the new medals went live on 30 December 2026.** Ten reviews were carried across (nine, and Discord's), all Silver. Rollback
points: Worker version `85579ee2`, and D1 time travel to just before 20:16 UTC that day. The detailed history is in the branch `next`; `main` takes no merge commits.

Still to do, in this order, with the detail in [HANDOVER.md](HANDOVER.md#what-to-do-next):

1. **The management dashboard**, live with publishing and Claude on since 2 January: what is left of the [launch steps](MANAGE.md#launch).
2. **[Every entry with no medal](HANDOVER.md#go-back-through-every-entry-with-no-medal)**, checked again: did we do the right thing?
3. **One real review by pull request** from a second account.
4. **[The panel](#the-panel-in-the-next-feature-version)**, for the next feature version.

Also asked for: [sending a missing region's policy on this site](HANDOVER.md#also-asked-for-a-missing-regions-policy-without-github), not only on GitHub.

Added 1 January 2027: [policies that change with the country](POLICIES-BY-COUNTRY.md). Left: the pages not checked yet. Every new version was read twice, Telegram's EU one on 2 January.

Added 1 January 2027: **[make collecting policies repeatable](COLLECTING-POLICIES.md#what-a-repeatable-version-needs)**. The list of pages and the change check are built. Next: a browser for the 40 pages that need one. Each needs his yes.

Idea from a reviewer, 1 January 2027, **not decided**: keep in the review file which policy the
reviewer saw: its date, and the country it was opened from. A review already opens the policy fresh, and `review_file.py code` reads the newest code.

Backlog for the dashboard: a reply to people whose review file is rejected after it was merged ([who hears nothing](MANAGE.md#what-the-sender-is-told-on-github), 1 January 2027), and a [morning email](MANAGE.md#morning-email) when work is waiting, which each person can turn on or off.

Backlog for the screenshots: `scripts/demo_home.py` makes a home with few integrations. Those in the pictures (Ring, Hive, Tado and others) were added by hand on 1 January 2027, with the country set to GB. Put them in the script, so that the pictures can be taken again (1 January 2027).

**0.2.1 came out on 2 January 2027.** Brought forward from 9 January because of [issue #24](https://github.com/molehome/ha-privacy-data-map/issues/24): a scan could freeze Home Assistant. It carries that fix, [the weight rule](DECISIONS.md) and the data on `main`.

**0.2.2 came out on 2 January 2027.** What issue #24 taught us ([notes](releases/v0.2.2.md)):

- In `left.entity`, `entity` is no longer taken for a variable of that name.
- A scan gives up on one automation after two seconds, whatever the reason, and lets Home Assistant work in between.
- One very long word, such as a code for an infrared remote, no longer stalls a scan (20,000 characters took about a second).
- An automation with numbers, `null` and words as keys in one mapping was listed as "Couldn't be read". It is read now. **The NSPanel blueprint is one**: the reporter of issue #24 saw it on 0.2.1, with four panels and no freeze.
- What becomes readable after an update, or later, is listed as "Newly recognised" without an alert.
- `tests/test_awkward_input.py`, and `scripts/try_blueprints.py` in the Release workflow.

Backlog for testing, from the same review (2 January 2027), agreed by the maintainer as backlog, not started:

1. **A real Home Assistant on slow hardware**, loaded with real blueprints, measuring how long we keep it waiting. All times so far are from fast machines. The limit of two seconds should be checked there.
2. **Home Assistant betas by themselves.** Now by hand only. All tests passed on 2027.1.0b0 on 2 January; the final is expected around 6 January.
3. **The panel in a real browser**, on a phone too, and with very long lists. No test does that.
4. **Node-RED, Pyscript and AppDaemon.** They do their own sending, which we may not see. The question is what we miss, not speed. Watching live actions was left for later on 24 December.

Backlog for the scanner, from the same issue (2 January 2027), not decided: a variable set in several branches counts as all of them, so what an automation sends can be overstated. A fix has to work out which branch runs, and a mistake there could hide something that is sent.

Backlog for the data categories, from the same report (1 January 2027), none decided:

- Every `camera` and `image` is "Images of people". A 3D printer's picture of the model to print is one too. It needs a rule that holds for any integration.
- "Sleep" and "steps" in a name count as health. Machines have a sleep mode too, such as a litter box.
- A user's ideas for the downloaded report: one table for local and one for cloud, and a risk score by policy, such as GDPR.

Backlog for DNS lookups, from a Pi-hole user's questions on Reddit (1 January 2027), not started:

- **Read two DNS servers, in any mix** of TelltaleDNS, AdGuard Home and Pi-hole, such as a Pi-hole with TelltaleDNS as its backup. Agreed by the maintainer on 1 January 2027. **The design is written and waits for his approval, with four questions at the end: [TWO-DNS-SERVERS.md](TWO-DNS-SERVERS.md).** Don't build it before. Still to find out: how often Home Assistant really uses the second server, and whether members of a Pi-hole 7.0 cluster share a query log.
- **Suggest `172.30.32.3` for Pi-hole too.** Setup adds Home Assistant's own DNS service to the list of addresses for AdGuard Home (`_may_share_machine` in `config_flow.py`), but not for Pi-hole, which can also run on the same machine. It can be typed in by hand today. Not decided. Wait until a user says which address their Pi-hole sees, then add the suggestion, a test, and a row in the [guide](GUIDE.md#dns-lookups-off-by-default).

## What keeps it useful

Asked for by the maintainer on 1 January 2027: for future releases, find what has lasting value. The report stays at the centre, but it changes slowly. **Ideas, none agreed. Each needs his yes.** None needs a new network call.

| | Idea | What we have | What is missing |
| --- | --- | --- | --- |
| 1 | **A company you use changed its policy.** "It now says it uses your data to train AI. Before, the policy didn't say." Only for integrations in this home | The fixed answers ship with each release, so an update can be compared with the one before. `policy_pages.py check` finds changed pages | A mark in each entry that says whether the company changed something or we corrected ourselves. Without it, our own fixes would look like the company's |
| 2 | **You removed an integration, but the company still has your data.** What it says about deleting it, and how to ask | Answers 9 (how long), 17 (delete) and 21 (how to ask), by region | Noticing a removal, and a card that isn't an alarm |
| 3 | **Still connected, but not used.** Cloud integrations whose entities have been unavailable for weeks, or that nothing uses | The list of cloud integrations | A rule that holds in any home. Wrong advice to remove something is worse than none |
| 4 | **A short summary, monthly or quarterly.** What was added, removed and changed since last time. Silent when nothing has | The baseline keeps dates for some things | A history of changes, kept on the Home Assistant. That is something new to store |
| 5 | **Look before you install.** What an integration would send, before adding it | The entries on the website, and the addresses in the code | A way to search them from the panel without telling us what is searched for |

Suggested order: 1, 2, then 4, which brings them together. Number 1 first needs the mark in the entries, and the sooner it is there, the sooner there are changes to show.

**What people say they used** (add to this, with the date):

- 1 January 2027, a comment on Reddit: on the day they installed it, a user found many duplicate access tokens that needed removing. That is the **Long-lived access tokens** card on Exposures. They also want to move off the cloud, and use the map to see what can be made local. One person, but both are things to act on, not only to read.
- 1 January 2027: the Reddit post about 0.2.0 had 198 upvotes, 10 comments and 63,000 views by 19:39 UTC. That is interest, not use: compare it with the downloads.

**How we know it works:** downloads of a new release in its first week, compared with all downloads of the one before. That counts homes that stayed.

## The panel in the next feature version

Agreed by the maintainer on 31 December 2026, not started. A beta comes first. No new network calls, and nothing new is stored or sent.

1. **The DNS lookups tab always shows.** Not set up: what it does, that it is off and stays on the local network, and a button **Set up DNS lookups**. Set up: **Change settings** and **Remove**.
2. **The form stays Home Assistant's own**, because it asks for a password or token. The buttons open it. Check first how a panel can open it directly. If it can't, they go to the integration's page.
3. **Remove asks first** and says what goes: what was learned, the saved token or password, and DNS community sharing, which can't do without it.
4. **Medal downloads and DNS community sharing are turned on and off in the panel only**, on one tab, each with what it sends. They leave Configure. Someone who had them on keeps them on.
5. Configure keeps the DNS form, and says where the rest is. So does the text shown at first setup, the README, the guide, the website and the privacy notice, wherever they mention Configure.
6. **Leave room for two servers** on the DNS tab ([design](TWO-DNS-SERVERS.md), waiting for approval).
7. Test on invented homes: nothing set up, only medals, DNS with and without sharing, and updating from 0.2.0 with each of them on.

## State

| Part | State |
| --- | --- |
| Integration (`custom_components/privacy_data_map`) | v0.2.2 released 2027-01-02, after v0.2.1 the same day, v0.2.0 on 2026-12-31, v0.1.2 and v0.1.1 on 2026-12-29 and v0.1.0 on 2026-12-21; in the Marketplace by default since 2026-12-29 (hacs/default #16920). New in 0.2.0: What you send, optional DNS lookups from TelltaleDNS, AdGuard Home or Pi-hole ([design](DNS-INTEGRATION.md)) and optional [sharing](SHARING.md), alerts and an Activity entity. Next: [the panel](#the-panel-in-the-next-feature-version) |
| Knowledge base (`kb/`) | 206 entries, 296 policies counting each region's, every one asked the [21 fixed questions](../kb/_questions.yaml), most on 2026-12-30. Two independent AI readings, with the differences settled from the page ([how](READING-POLICIES.md)). 18 are incomplete: the policy couldn't be opened, stops early or doesn't exist, and their `gaps` say which. 24 were read through a web reader, not a saved copy, and say so. 267 policies are Bronze, each with a record in `kb/readings.json` ([the standard](AI-REVIEW.md)) |
| What each integration does | A paragraph under the name of all 206 entries on the site, in `kb/_about.yaml` (2026-12-25). A new entry needs one: a test checks |
| Queue | [KB-QUEUE.md](KB-QUEUE.md): top 500 integrations by installs. Every cloud integration has an entry, except 18 with no single vendor; none need the maintainer. Next: regional policies for the 49 entries whose policy covers only some regions |
| Site ([privacydatamap.org](https://privacydatamap.org)) | Live, with a "Request an addition" page, panel screenshots on the home page, live-medals sections in "How reviews work" and the privacy notice, [how to write a privacy policy](https://privacydatamap.org/policy-guide/) |
| No privacy policy found | `/no-policy/`: 2 integrations, listed in `kb/_no-policy.yaml`. Owners can send a link; `policy-submissions.yml` opens an issue. First five links, all real policies, handled 2026-12-29. Add a service to `kb/_no-policy.yaml` only after a real search |
| Requests | `/api/requests` (Turnstile, domain allow-list, one per network); `kb-requests.yml` hourly opens one `kb-request` issue per requested integration (threshold 1) |
| Entries sent in | The GitHub form opens a `knowledge-base` issue. The fortnightly sweep checks every statement, rewrites, credits the sender, replies and closes it ([rules](../kb/README.md#entries-sent-through-github-issues)). First five, from jabone, published 2026-12-24 |
| Live medals | `/api/live-medals`, Ed25519-signed, edge-cached with ETag. Verified end to end against the shipped public key on 2026-12-21 |
| Reviews | Email and GitHub both live. GitHub path tested end to end on 2026-12-21 (issue #3, withdrawn); the withdrawal message bug it found is fixed |
| Disputed reviews | [The dashboard](MANAGE.md) since 2027-01-02: Claude advises, the maintainer decides, a workflow publishes every hour. Before that, a daily scheduled task ([how](DISPUTES.md)), now paused |
| Management dashboard (`manage/`) | Built 2026-12-30 for 0.3.0, deployed 2026-12-31, **publishing and Claude on since 2027-01-02**: [launch steps and what isn't built](MANAGE.md#launch). Later it [takes over the fortnightly sweep](MANAGE.md#replacing-the-fortnightly-sweep) |
| DNS endpoints | [DNS-ENDPOINTS.md](DNS-ENDPOINTS.md). First deep scan done 2026-12-21: now 899 vendor and sign-in hosts for 206 of 209 integrations, three of them without an entry, every host decided (`endpoints/decisions.yaml`). Bundled as `endpoints.json` for DNS lookups; not on the site. The fortnightly Saturday task rescans changed integrations, follows their file links to see where they redirect, and decides new hosts, then runs `python scripts/build_endpoints.py` |
| CI | Green. Tests run on HA 2026.12.4 with the official `pytest-homeassistant`. 2026.10, the oldest version we support, is no longer tested by itself. Tried by hand on 31 December with beta 29's code: every test passed on 2026.10.4 and 2026.11.3. CodeQL scans everything except `tests/` and `site/test/` |

## Releases

Decided by the maintainer on 2 January 2027, when the knowledge base turned out to change slowly:

- **One planned release a quarter**, at the end of March, June, September and December. New data alone isn't a reason for a release in between.
- **Fixes don't wait.** A critical bug or a security problem goes out as fast as before, and a lesser bug when he thinks it is worth it. The data on `main` goes with it.
- **Every release waits for his approval**, as before.

**Version numbers from the end of March 2027: `year.quarter.fix`, starting with 1.1.0.**

| Number | Meaning | Example |
| --- | --- | --- |
| First | The year, counted from 2027, or a major release | 1 in 2027 |
| Second | The quarter | 1.1.0 at the end of March, 1.2.0 at the end of June |
| Last | Fixes in between | 1.1.1 |

Until then, fixes are 0.2.x. He decides every number. Not decided: what the quarters are called after a major release in the middle of a year.

**To publish:** set the version in `manifest.json`, add `docs/releases/v<version>.md`, push, run Actions → Release, and he approves it on the run's page ([why](MANAGE.md#release-approval)). `python scripts/shared_answers.py notes`, before the version is raised, lists what is new in the data. A version like `1.1.0b1` goes out as a pre-release.

Nothing is released by itself. `share-leads.yml` (Saturdays, 14:41 UTC) and the fortnightly sweep only push data. Entries are on the site at once, and in homes with the next release.
0.2.0 came out on 31 December 2026, 0.2.1 on 2 January 2027. 0.2.2 followed the same day. Next planned: 1.1.0 at the end of March.

**While a beta is in play, there is no normal release**, by hand or automatic. New entries reach the site at once, and homes with
the next beta or the release after it. There were two exceptions: 0.1.1, fixes only, for the Marketplace review, and 0.1.2, new install steps only, once it was listed.

**Downloads** of `privacy_data_map.zip` are the count of homes, from 0.2.0b23 on. Each home fetches a release once, so one release's
total is roughly the homes that moved to it. Reinstalls and bots add to it, and homes that skip a version are missing from it.

## Infrastructure

| Item | Detail |
| --- | --- |
| Domains | `privacydatamap.org` (main), `privacydatamap.com` and `www.` redirect. Cloudflare Registrar, locked, auto-renew, WHOIS privacy |
| DNSSEC | Active on both domains (checked 2026-12-22). Do not toggle it |
| Certificate alerts | On for both domains: Cloudflare emails the maintainer when a certificate is issued |
| TLS | Full (strict), min TLS 1.2, HSTS 1 year with subdomains (not preloaded) |
| Worker | `privacydatamap`, custom domain only (no workers.dev, no previews). Secrets: `TURNSTILE_SECRET`, `PEPPER`, `MEDALS_SIGNING_KEY` (Ed25519 `secret_key`, sign only, generated inside Cloudflare, never exported). Invocation logs off |
| Dashboard's Worker | `privacydatamap-manage` at `manage.privacydatamap.org`, custom domain only, since 2026-12-31. Deployed by Workers Builds from `main`: root `manage`, build `pip install --quiet --require-hashes --only-binary :all: -r build-requirements.txt && npm ci && python3 build_data.py`, deploy `npx wrangler deploy`. Secret: `TOTP_KEY`. The site's Worker reaches it through the binding `MANAGE`. Invocation logs off |
| Database | D1 `privacydatamap-reviews-eu`, restricted to the EU (jurisdiction `eu`, set at creation, can't be added later; since 2026-12-23). It replaced `privacydatamap-reviews`, deleted the same day; Cloudflare can restore that one until 2026-12-30. Tables `reviews`, `dispute_analysis`, `withdrawn`, `requests`, `request_log`, `policy_submissions`, and for sharing `share_totals`, `share_seen`, `share_answers`, `share_names`, `share_rate`. Since 2026-12-31 also the dashboard's 17 (`manage/schema.sql`), empty until it is live. Apply `site/schema.sql` changes before pushing the Worker code that needs them |
| Analytics | Cloudflare Web Analytics, no cookies, script tag added by `site/build.py` (since 2026-12-21). Automatic insertion stays off |
| Bot check | Turnstile widget for `privacydatamap.org` (public site key in `site/build.py`) |
| Email out | Cloudflare Email Service from `review@privacydatamap.org` (DKIM, return path `cf-bounce`). **"Email preview" stays off** (since 2026-12-31): on, Cloudflare keeps a copy of every email for about 7 days, links and sign-in codes included, and the privacy notice would be wrong. It is on by default for a new sending domain. The delivery log, with addresses, stays for 31 days whatever we set. New domain: Outlook.com sent the first message to Junk. Quota 200 a day (checked 2026-12-20 via `GET /accounts/{id}/email/sending/limits`); it rises automatically with reputation, or on request. Workers Paid includes 3,000 a month, then $0.35 per 1,000. Reputation healthy; suspension risk at 2% complaints, 70% bounces or 40% spam rejections (after 100 sends) sustained for 168 h. If the quota rises, raise `MAX_EMAILS_PER_DAY` to about 75% of it |
| Email in | `privacy@privacydatamap.org` and `dmarc@privacydatamap.org` forward to the maintainer; everything else is dropped. DMARC is `p=reject`, with daily reports to `dmarc@` (since 2026-12-22) |
| GitHub | Cloudflare Workers and Pages app has access to this repository (needed for automatic deploys). Labels `kb-review`, `held-reviews`, `kb-request`, `policy-submission` and `knowledge-base` are used by the workflows and issue forms |
| Build command | `pip install --quiet --require-hashes --only-binary :all: -r build-requirements.txt && python3 build.py`. The versions and hashes are in `site/build-requirements.txt` and `manage/build-requirements.txt`, which say how to make them again. `.npmrc` in both folders stops packages running scripts |

## Decided, so don't reopen

- One branch: `main`.
- The integration makes no network calls unless the user turns on live medal updates, adds their own DNS server or turns on sharing, all off by default; bundled medals ship as a snapshot.
- Users restart when Marketplace asks; no reload-in-place for knowledge-base updates.
- Medals: Bronze from two AI readings, settled; Silver 1-4 points and Gold 5+ from people; Disputed on any unsupported statement, until the maintainer settles it. Email 1 point, GitHub 2.
- Medal snapshot every two weeks, only on a level change.
- Gold also needs breadth: reviews from at least 3 different networks, or one GitHub review. Otherwise 5+ points shows Silver.
- Network block fingerprint (IPv4 /24, IPv6 /48) is kept 90 days; only the keyed hash, never the address. One counted review per network per entry version.
- At most 5 disputes a day count from one reviewer or network; the rest are held.
- Bot Fight Mode is off on purpose: it could block Home Assistant's medal downloads and the GitHub workflows.

## Security and privacy review, 2026-12-24 (all of 0.2.0, before release; all fixed)

By Claude, which also wrote most of the code, so not an independent review. Nothing critical or high.

| Finding | Fix |
| --- | --- |
| M1 The id of a Google Drive backup holds the account's email address. It was in alerts, the event, history, phone notifications, storage and the downloaded report. Mostly in v0.1.0 too | `backup_key`; stored ids are replaced on update |
| M2 Any signed-in user can read repair cards, which named automations and addresses looked up | They name integrations only |
| M3 Requests to the site used Home Assistant's shared session, which keeps cookies, so a cookie could have linked two messages. The site sets none | `fresh_session` |
| L1 The README said only administrators see anything, and the download held titles people wrote | Text corrected, titles left out |
| L2 An impossible time from a Pi-hole or TelltaleDNS stopped a read without saying so | Left out, or shown as an error |
| L3 `privacy_data_map.baseline` was readable by other accounts on the machine | `private=True`, as for the others |
| L4 An address such as `134744072` skipped the local-network check. aiohttp refused it | Refused by `clean_url` |
| L5 The medal refresh installed packages in a job that can write here. So did publishing shared answers | The first installs none; the second one package, by its hash |
| L6 The Worker read a whole request before checking its size | `readText` stops at the limit |

Tests: `tests/test_no_personal_data.py`, `tests/test_upgrade.py`, `tests/test_privacy_guarantees.py`. Held up: hostile names in the panel, access by
non-administrators, sharing's fields, signed medals, SQL, OIDC endpoints, no secrets in the history. Accepted: ten networks can be faked, so shared answers stay weak evidence.

## Security review, 2026-12-22 (code, Worker, live site and Cloudflare settings)

Nothing critical or high. No way found to reach email addresses, secrets or the signing key.

| Finding | Fix |
| --- | --- |
| M1 The hourly limit counted single IPv6 addresses, so one home could use up the day's 150 confirmation emails | Counts an IPv6 /64; at most 20 emails a day per network block |
| M2 Editing a closed issue brought a withdrawn review back | Edits to closed issues are ignored; `withdrawn` remembers them; only reopening restores one |
| M3 One GitHub account could mark every entry Disputed | 5 disputes a day count per reviewer or network; the rest are held |
| L1 Links or requests handled at the same moment could count twice or pass a limit | Unique index `reviews_once`; limits and holds decided inside the database |
| L2 Every `/api/medals` and `/api/requests` call queried the database | Cached for 60 s in each Cloudflare location |
| L3 The medal refresh committed whatever the site sent | Entry names and medal levels are checked first |
| L4 Names such as `constructor`, or a `null` body, caused a 500 | Answered with 400 or 404 |
| L5 The privacy notice was wrong about where Turnstile runs and how soon unconfirmed reviews go | Corrected, with network fingerprints and withdrawn reviews described |
| L6 Any Home Assistant user could call `rescan` | Administrators only, since 0.2.0b6 and 0.1.1 |
| L7 No alert when a certificate is issued | Turned on for both domains |
| L8 Spoofed mail was rejected but never reported | DMARC reports go to `dmarc@privacydatamap.org` |

## Security review, 2026-12-20 (all fixed)

| Finding | Fix |
| --- | --- |
| M1 Form could mail-bomb an address, or exhaust the daily email allowance | Max 3 unclicked links per address per 24 h; site-wide 150 emails per 24 h (Cloudflare allows 200) |
| M2 Several email addresses from one person could make Gold | Network fingerprint, one counted review per network per entry; reviews under 60 s or with no source opened are held; Gold needs 3 networks or GitHub |
| L1 Bot comments echoed the issue's domain as typed | Only echoed if it matches `^[a-z0-9_]{1,64}$` |
| L2 Unpinned PyYAML in the deploy build | Pinned to 6.0.3 in the Cloudflare build trigger |
| L3 Held reviews sat unseen | `held-reviews.yml` is scheduled daily at 07:23 UTC (GitHub often starts it hours late), asks `POST /api/held` (OIDC, that workflow only) and opens, updates or closes the "Reviews waiting for you" issue |

Accepted, not fixed: HSTS not preloaded; anyone with `PEPPER` plus the database could test guessed addresses; the Origin check only stops browser CSRF (Turnstile is the real control). Someone with five addresses on five networks can still make Gold; a single dispute pauses it.

## Next, in order

1. **Knowledge base: keep working through [KB-QUEUE.md](KB-QUEUE.md).** Same process: draft from the vendor's own
   policy (fetched to text; Chrome for script-rendered pages), every statement linked to its source, a second check
   that names and numbers appear in the source, build, deploy. Regenerate the queue with `python scripts/kb_queue.py`.
2. **Regional policies**: add EU/UK/US/Canada/Australia blocks to entries whose `scope` isn't `global`.
3. DNS endpoints: scan the eufy-security-ws add-on (the one integration with no hosts).
4. **DNS lookups**: finish the trial, step 3d in [DNS-INTEGRATION.md](DNS-INTEGRATION.md#build-order).
5. Later: Tier 3 generated "stays local" stubs.

## Knowledge base: how big it should get

Counted 2026-12-20 from Home Assistant core `main`, the HACS default list, and Home Assistant's public analytics
(`data.json`, `custom_integrations.json`; opt-in installs only, so treat counts as a ranking, not a total).

| Pool | Count |
| --- | --- |
| Core component folders | 1,604 |
| …plumbing, no data flow of its own (virtual 170, system 98, entity 47, helper 30, hardware 6) | 351 |
| Core device, service and hub integrations | about 1,250 |
| …cloud (`cloud_polling`, `cloud_push`) | about 510 |
| …local (`local_*`, `assumed_state`) | about 720 |
| HACS / Marketplace default list (integrations) | 6,690 |
| Custom integrations seen in analytics | 7,909 |

Coverage of cloud-integration installs by number of core cloud entries: 30 → 83%, 50 → 89%, 100 → 95%,
200 → 99%, 300 → 99.7%. Custom integrations have a long tail: top 100 → 56%, top 300 → 75%; 315 have 1,000+ installs.

Target, about 300 hand-written entries plus about 720 generated:

| Tier | Scope | How |
| --- | --- | --- |
| 1 | Top 200 core cloud integrations | Hand-written, Bronze after two readings |
| 2 | Custom integrations with 2,000+ installs (about 170), cloud ones only (probably 80-100) | Hand-written. Many of the biggest are local and drop out (localtuya, frigate, spook, adaptive_lighting, alarmo) |
| 3 | About 720 core local integrations | Generated from `manifest.json` as "stays local" stubs, marked auto-classified, not sent for review |
| 4 | Everything else | Fallback from the manifest's `iot_class`, shown as "Unknown"; users can request an entry |

Biggest gaps on 2026-12-20, by installs: `co2signal`, `google`, `speedtestdotnet`, `home_connect`, `lg_thinq`,
`telegram_bot`, `openweathermap`, `open_meteo`, `google_assistant`, `ios`, `google_drive`, `caldav`, `onedrive`,
`miele`, `switchbot_cloud`, `tibber`, `ecovacs`, `alexa`, `blink`, `ezviz`.

Caveat: `iot_class` is the developer's own label. A "local" integration found to call a cloud gets a hand-written entry.
