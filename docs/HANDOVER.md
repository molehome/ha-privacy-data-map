# Handover: start here

Updated 2027-01-02, for whoever (person or AI) picks this up next. [NEXT.md](NEXT.md) has the full state, infrastructure
and queue; this page has what you need first.

## Where it is

| | |
| --- | --- |
| Latest release | **v0.2.1 (2 January, 07:57 UTC).** The [freeze in issue #24](releases/v0.2.1.md), the weight rule and newer data. Issue #24 is answered and stays open until the reporter says it works |
| Next release | Data releases start by themselves from Saturday 16 January at the earliest, but only once the code in `main` is released. **Every release waits for the maintainer's approval.** The next feature version is the maintainer's to number, and starts with a beta: [the panel](NEXT.md#the-panel-in-the-next-feature-version) comes first |
| Waiting in `main` | [A time limit for scans, and two smaller fixes](NEXT.md#waiting-for-the-maintainer) (2 January). **Code, so it holds up data releases** until the maintainer releases it. Nothing is numbered or started |
| Latest beta | v0.2.0b29, now behind the release |
| Running at | The maintainer's own Home Assistant (b29 when this was written), reading his TelltaleDNS cluster |
| Marketplace listing | **In the Marketplace by default** since 29 December (hacs/default #16920, merged). Never move a released tag |

## What to do next

Brought up to date on the afternoon of 1 January 2027.

**If the maintainer says "pick up where we left off", start with these three questions.** He stopped here on 1 January and comes back on 2 January. Everything built so far is pushed and live.

### First: three questions about Claude in the dashboard

Asked on 1 January 2027, **not answered yet**. Ask them again, with the recommendation. Nothing in this table is done until he says yes.

| # | Question | Background | After a yes |
| --- | --- | --- | --- |
| 1 | **Should Claude process reviews only in the US?** | Anthropic stores them in the US either way, and there is no EU-only choice. US-only costs 10% more. Otherwise it can be in the US, Europe, Asia or Australia. Recommended: US-only, because it is simpler to explain and to check. The draft is written that way | He sets "US" in the Claude Console, under Data residency. Claude raises the prices in `MODELS` (`manage/worker/ai.js`) by 10%. After a no: change that sentence in the draft |
| 2 | **Does he approve [the privacy notice draft](PRIVACY-NOTICE-CLAUDE.md)?** | Claude can't be connected before it is on the website. People's reviews of our own entry stop counting with the change | Read Anthropic's terms again that day. Publish the notice and our own entry in one push. Then he makes the API key: [step 11](MANAGE.md#launch). It goes into Cloudflare, never into a chat |
| 3 | **Should we comment on the pull request when a review file is rejected after it was merged?** | Today that person hears nothing, and "nobody gets a no without a reason" is his rule. People who reviewed by email can't be told: we don't keep the address | Build it in `publish_decisions.py`, with the same words as for other rejections ([who hears nothing](MANAGE.md#what-the-sender-is-told-on-github)) |

**When Claude is connected, test it on one real item first.** The code has never called the real service. Anthropic's pages show two ways to send the key (`Authorization: Bearer`, which we use, and `x-api-key`): if the first call
is refused with 401, try the other.

**Also look at on 2 January:** the nightly check at 02:23 UTC should have cleared the five finished links from the queue.

### Then

1. **Look first, change nothing:** open issues and pull requests, the checks on `main`, and our name in his Home Assistant's log. Ask whether he has updated it: at 18:00 on the 31st it still ran b29, which is the same code.
2. **Compare the queues** ([below](#1-1-january-finish-launching-the-management-dashboard)), any time after 02:23 UTC on 1 January.
3. **If the review by pull request has arrived,** check it before he merges it ([how](#3-020-is-out-the-days-after)).
4. Tell him what you found. Then ask what he wants next: [the panel](NEXT.md#the-panel-in-the-next-feature-version), the [morning email](MANAGE.md#morning-email), or [the entries with no medal](#go-back-through-every-entry-with-no-medal).

Two small things are his: switch off the daily task "Learning results and 0.2.0 readiness", and perhaps untick "Pushes" on the GitHub webhook. The dashboard ignores them.

**New on 1 January 2027:** some companies show a different policy in each country, at the same address. Telegram, Sense, Fast.com and Google's 11 entries are split. [What is left](POLICIES-BY-COUNTRY.md): a copy of Telegram's EU policy
from a reviewer there. He has paused his Telegram review until that is in. **Has a policy changed? `python scripts/policy_pages.py check`.** Feedparser's page has, and isn't read again yet: [he still decides whether it stays](#smtp-and-feedparser-waiting-for-his-answer). **How policies are collected, with every obstacle so far, is in [COLLECTING-POLICIES.md](COLLECTING-POLICIES.md): add to it.**

**1 January: the queues were compared from the dashboard's side only.** It held five items, all [links that were dealt with on 30 December](MANAGE.md#links-for-an-entry-that-exists). The old page still has to be looked at. The next nightly check clears them. Also built that day: changing single statements from such a link, [guidance on everything in the queue](MANAGE.md#claudes-guidance-on-everything), which waits for Claude to be connected, and [messages that say why](MANAGE.md#what-the-sender-is-told-on-github).

**Other questions waiting for the maintainer, after the three above:**

1. Feedparser out, and SMTP into the Waste Collection plan? ([facts](#smtp-and-feedparser-waiting-for-his-answer))
2. The [plan for Waste Collection Schedule](#waste-collection-schedule-needs-a-plan): does he agree?
3. The sites that don't allow automated readers: who reads them? ([list](#go-back-through-every-entry-with-no-medal))
4. A form for a missing region's policy: he gets [a plan](#also-asked-for-a-missing-regions-policy-without-github) first.

The dashboard comes first, and none of these hold it up.

### 1. 1 January: finish launching the management dashboard

**Live since 31 December at `manage.privacydatamap.org`, with publishing and Claude off.** Steps 1 to 6 of [the launch](MANAGE.md#launch) are done, and so is the binding of step 7. Step 8 is done too, and so are 2, 3 and 4 below. **Left: compare the queues (1), then 5. Stop
before 9.** Each step that touches the live database, Cloudflare or a secret gets its own yes.

| # | Who | What | How you know it worked |
| --- | --- | --- | --- |
| 1 | Claude, reading only. The maintainer says "compare the queues" | After 02:23 UTC, the first nightly check has filled the queue. It has no button. Compare the queue with the old PDM Management page: the same disputes, comments and held reviews | Health shows "Nightly check" today, and both pages list the same reviews. The setting `ran_nightly` exists |
| 2 | The maintainer | **Done, 31 December.** On "You": every address he reviews with, and his GitHub name. On 31 December, soon after the first sign-in, only one of them was there | "Your own reviews" lists them all. Two addresses and one GitHub name were added before the page could show them: added again, they appear. In `person_identities`: one `email` or more, and one `github` |
| 3 | The maintainer | **Step 8, the webhook: done, 31 December, 16:09 UTC.** Make a random code of 40 characters or more in the password manager. Cloudflare → Workers → `privacydatamap-manage` → Settings → Variables and Secrets → Secret `WEBHOOK_SECRET`. **Then** GitHub → this repository → Settings → Webhooks → Add: `https://manage.privacydatamap.org/hooks/github`, `application/json`, the same code, "Let me select individual events": only Issues and Pull requests, not Pushes | GitHub shows a green tick. Health: "GitHub sent a message" |
| 4 | The maintainer | **Done, 31 December: all fine.** Look at the dashboard on a phone and on a computer | Nothing cut off or hard to use |
| 5 | Claude | Correct whatever step 1 found, and update this page, [MANAGE.md](MANAGE.md) and [NEXT.md](NEXT.md) | Steps 7 and 8 say "Done" |

**Until step 9:**

- **Decide on the old page.** Both pages use the same records, so the daily task can publish what is accepted on the new one.
- Never set `PDM_MANAGE_ENABLED`. The old page and the daily task carry on for about a week, side by side with the new one.
- He types secrets into Cloudflare himself. Never in a chat. `TOTP_KEY` stays: if it is lost or changed, every authenticator app has to be set up again.
- Before anyone is invited, check the live site again for security.

**To undo the connection:** `MANAGE_HOOK` `"off"` in `site/wrangler.jsonc`, and push. More in [Going back](MANAGE.md#going-back).

**Done on 31 December:** the privacy notice ([what to keep to](MANAGE.md#privacy-notice)); Cloudflare's "Email preview" off (copies from before go by about 7 January); approval for feature releases
([how](MANAGE.md#release-approval)); the column `shown` in `person_identities` and `challenges`, 16:29 UTC; the 17 tables, 08:08 UTC (restoring D1 to before then also undoes reviews sent since); both Workers, 13:24 UTC; the first sign-in, with a passkey and an app, and `BOOTSTRAP_TOKEN` deleted; the
binding `MANAGE`; the maintainer's project register.

### Go back through every entry with no medal

Asked for by the maintainer on 30 December: "make sure we did the right thing". He found that some can't be reviewed, some cite documentation or code instead of a policy, and some say "Couldn't check" when
the policy is fine and our reader wasn't. 27 policies have no medal, after he had `mobile_app`, `ios` and `radio_browser` taken out that evening. Not started, except where it says so. **Agree the approach for each group with him first.**

| Group | Entries | What to do |
| --- | --- | --- |
| **The user chooses the provider**, so there is no one policy | `waste_collection_schedule` | Stays, by the maintainer's decision. [It needs a plan](#waste-collection-schedule-needs-a-plan) |
| **The same, not decided** | `smtp`, `feedparser` | [Facts and a suggestion](#smtp-and-feedparser-waiting-for-his-answer). He was asked on 30 December and hasn't answered: leave both as they are until he does |
| **Terms or documentation where a policy should be** | `openai_conversation`, `google_generative_ai_conversation`, `national_grid`, `analytics` | Find the documents that really apply, and read those. For OpenAI: its privacy policies say they don't cover what is sent through the API, and that customer agreements do. So the services agreement and the data processing addendum, and the privacy policy for the account |
| **The page needs a real browser** | `tesla_fleet`, `tesla_custom`, `bureau_of_meteorology`; try `wundergroundpws`, `buienradar`, `tomorrowio`, `smart_meter_texas` | On 30 December Tesla's (Ireland) and the bureau's opened in full in an ordinary browser. The bureau's text is in sections that have to be clicked open. Read all of it, save the text, two separate readings, `readings.py record` |
| **The site doesn't allow automated readers** | `dwd`, `dwd_pollenflug`, `dwd_weather`, `dwd_weather_warnings`, `ecovacs` (all four policies), `nina`, `rtetempo` | **Never with a browser that a program drives**: that is another way into a page that refuses ([AI-REVIEW.md](AI-REVIEW.md#before-reading)). A person has to open and read it. Ask the maintainer how: he, or a reviewer, or leave it and say so |
| **No policy exists that we could find** | `aemet`, `dwains_dashboard` | Search once more. If there is still none, the page should say "publishes no privacy policy", which is a finding, and not ask for a review of answers it doesn't have |
| **Never gets Bronze** | `privacy_data_map` | Right as it is. Only people can check our own |

Also check `anthropic` (Silver, but based on a help article; its privacy policy and commercial terms weren't read) and `dnsip` (Silver, documentation only).

For all of them:

- **GitHub or a manual is never shown as if it were a policy.** If that is all there is, say so at the top.
- **"Couldn't check" has to say whose problem it is:** we couldn't open it, or the site refuses automated readers. Never leave it looking as if the company were silent.
- **No example may come from the maintainer's own setup.** One entry named a real council as its example. Taken out on 30 December, and the entry rewritten to say that there is no single policy. It is still in git history and in released versions.
- A person's review of an entry like these can't mean much. Decide with him whether the review button stays.

On 30 December a session opened two of the refusing sites (Ecovacs and BBK) in a cloud browser by mistake, before reading the notes in the entries. Nothing from them was saved or used. **Read an entry's `gaps` before opening its policy.** It happened again on 1 January with Tomorrow.io, which a sweep opened once in a browser. Nothing was saved or used. Since then `kb/_pages.yaml` says it for each page: **look there first, and open nothing marked `person`.**

**The "top 20" on the website** uses figures from 21 December (`site/data/integrations.json`), and nothing refreshes them. `sonoff` has more installs than most of the 20 but no entry, because its manifest says
it is local. Its own documentation says it uses eWeLink's cloud too. It needs a look, and so does the rule that trusts the manifest.

**Taking an entry out**, as done for those three: the entry and its evidence file, its paragraph in `_about.yaml`, a line in `docs/kb-no-vendor.yaml` and the same name in `YOUR_SETUP` (`kb.py`), a line in
`endpoints/no-entry.yaml` to keep its addresses, and two lines in `site/src/_redirects`, because older versions link to its pages. The panel then says "Depends on your setup", unless it can tell where data goes.

### Waste Collection Schedule needs a plan

The maintainer keeps this one (30 December): many homes have it, and it does send something that points to a home. One entry can't describe it: about 970 source files for councils and waste companies in about 30 countries, each with a policy of its own.
**A proposal to discuss with him, not agreed:**

1. **In the integration: say where it goes in this home.** Its setup stores the source and the country the user chose. So the panel can name the provider and its web address, from the setup alone: no lookup, nothing sent.
   It stays on screen: a council says where someone lives, so it must never be in an entity, a repair card, the download, diagnostics or sharing. Test on invented homes in several countries, with the 2.x and the 3.0 beta of that integration.
2. **On the website: a page of its own kind.** What the integration does, what kind of details it sends, that each provider has its own policy, and how to find yours. No 21 questions full of "Couldn't check", no medal and no review button.
3. **Later, perhaps: a list of providers' privacy notices** that people send in, by country. That is hundreds of policies. Decide first whether it is worth it, and whether a link without a review is enough.

The same kind of page could suit others where the user chooses. Start with this one.

### SMTP and Feedparser: waiting for his answer

| | SMTP | Feedparser |
| --- | --- | --- |
| What it does | Sends emails from Home Assistant, such as an alert with a camera picture | Shows headlines from the news feeds (RSS) someone chooses |
| Who makes it | Built into Home Assistant | A custom integration |
| Homes counted, 30 December | 14,007 | 1,619 |
| What leaves home | The whole email: text, pictures, both addresses, and the sign-in for the mail server | A request for each feed. The publisher sees the internet address and how often |
| Who gets it | The mail provider set up | Each feed's publisher |
| How much it matters | Can be a lot: pictures, alarm states, who is home | Little |
| A policy to review | None of its own | None of its own |

**Suggested, not agreed:**

- **Feedparser: take it out.** It sends very little, and Home Assistant's own `feedreader` is already left out for the same reason.
- **SMTP: keep it, but not as a policy to review.** Give it the same kind of page as Waste Collection Schedule, and let the panel name the mail server that is set up. `imap` is already left out; if SMTP gets a page, ask whether that should too.

**Ask him first:** remove Feedparser, and add SMTP to the Waste Collection plan?

### Also asked for: a missing region's policy, without GitHub

Asked for by the maintainer on 30 December. Not started. When an entry has no policy for the visitor's region, the only way to send one is "Tell us on GitHub" (`site/build.py`, `data-region-missing`). Most people have no account.

- It should be a form on this site. `/api/policy-submissions` does nearly the same already, for integrations with no policy at all: bot check, https only, a limit per network. It needs a region, and to accept entries that have a policy.
- `policy_submissions` gets a column for the region: add it to the live database before the Worker that uses it. `policy-submissions.yml`, the sweep and the dashboard have to understand it.
- The [privacy notice](https://privacydatamap.org/privacy/#policy-links) has to cover it. The maintainer has seen this text, but it waits for the form: "On the No privacy policy found page, or on an entry that has no policy
  for your region, you can send us the link to a service's privacy policy. We keep the link and the region you say it is for, which is published in a public GitHub issue so the change can be tracked, until 90 days after we have dealt with it."
- Keep GitHub as the second choice. Show the maintainer the plan and wait for his yes first: it is a new feature and stores something new.

### Also asked for: the privacy policy guide has to match the 21 questions

Asked for by the maintainer on 31 December. Not started. [How to write a great privacy policy](https://privacydatamap.org/policy-guide/) (`site/src/policy-guide.html`) was written before the fixed questions. A policy that follows it should answer all 21.

- Go through `kb/_questions.yaml` one by one: the advice, the template to copy and "A final check" each have to cover every question.
- An integration that sends nothing out still needs a short way to answer them. Don't make its author write 21 paragraphs.
- Add a test that fails when a question has no place in the guide, so that they stay together.
- Show the maintainer the text first.

### 2. The week after

- Use both pages side by side. The old page doesn't show the analysis of a review held for its servers, and gives the wrong reason. The new one does it properly.
- Build the [morning email](MANAGE.md#morning-email), ready before the switch.
- Then [step 9](MANAGE.md#launch): pause the daily task, turn publishing on.
- After the switch, check that **Close on GitHub** has appeared beside reviews from GitHub, and try it once ([how it works](MANAGE.md#reviews-accepted-on-github)). It is built and tested, but has never closed a real issue.
- **Claude in the dashboard.** The maintainer wants to connect it in the first week of January (said on 1 January). The buttons for [a reason and a note](MANAGE.md#a-reason-or-a-note-from-claude) are built and wait for it. Also, the analyses stop when the daily task does. The privacy notice changes first, with his yes. Then he makes the API key, with its own monthly limit. Try it on one real dispute: this code has never called the API.

### 3. 0.2.0 is out: the days after

1. **Watch for reports**: issues on GitHub, and the maintainer's own system, which ran b29 for only three hours before the release. A fix in code is a feature release: he numbers it.
2. **When the final Home Assistant 2027.1 is out** (planned for 6 January): `python scripts/upgrade_versions.py /tmp/upgrades` and `scripts/demo_home.py` on it. Open the DNS lookups and Sharing tabs too: they show only when a DNS server is set up, and weren't opened on its first beta. That beta showed no problems with b28's code.
3. **One real review by pull request** from a second account ([why](#reviews-by-pull-request)). The maintainer is asking someone (31 December). When it arrives, check the comment and the dashboard's queue before he merges it, and the website after. A real review through the website form is worth sending too: the bot check stopped the test browser on 30 December.
4. **[The panel](NEXT.md#the-panel-in-the-next-feature-version)**, for the next feature version.

### 4. Later

- The dashboard [takes over the fortnightly sweep](MANAGE.md#replacing-the-fortnightly-sweep).
- What else the dashboard can't do yet: [Not built](MANAGE.md#not-built).
- Find someone who runs AdGuard Home, and someone who runs Pi-hole. 0.2.0 came out without it. Both readers pass against the real servers (`scripts/dns_lab.sh`), but nobody is confirmed to have used them at home. Least certain: AdGuard Home as a Home Assistant app. **First sign, 1 January 2027:** [someone runs 0.2.0 beside AdGuard Home](DNS-INTEGRATION.md#still-open). Ask whether they turned DNS lookups on.
- Turn every unidentified domain into a data fix: `endpoints/decisions.yaml` (`_add`) or `endpoints/homeassistant.yaml`, then `scripts/curate_endpoints.py` and `scripts/build_endpoints.py`.
- Delete the branch `next`, with the maintainer's yes. It only holds the detailed history of 30 December.

### Scheduled Claude tasks

They run in the maintainer's Claude account. The instructions are in the tasks, not here.

| Task | When | State |
| --- | --- | --- |
| Disputed reviews | Daily, 19:23 UK | Updated 30 December: also finds reviews held for their servers |
| Learning results and 0.2.0 readiness | Daily, 10:10 UK | Reads and reports only. Its last open question is settled: ten homes. **0.2.0 is out: the maintainer can switch it off** |
| Fortnightly sweep | Saturdays, 09:47 UK | Rewritten 30 December for the 21 questions and two readings, and **not run since**. 2 January only checks access; the first real run is 9 January. Read its report |

## Known, and expected

- **0.2.0b27 can show Bronze where people have reviewed**, if its last medal download was on 30 December before the new website. The next download corrects it.
  Fixed in b28: Bronze in a downloaded file is read as Silver, because only old files have it.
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
  only.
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
- **Nobody handles learned answers.** `share-leads.yml` adds them by itself, and nobody looks at each one before a release, so a listed address must stay weak
  evidence: never Matched, never a "says it's local" repair. Keep that file's name: the site trusts only it.
- **Name no integration in `addresses.py`.** If one is judged wrongly, fix the rule for all like it. A test checks.
- **Hosts from the user's setup stay in memory and in the panel.** Beside the report, never in it. A test checks.
- **Nothing about automations may be shared, or enter the report.** `automations.py` stands beside the report. A test checks sharing, diagnostics and the download.
- **The Sharing tab must show what really went out.** Save first, then send that text. Don't rebuild it for display.
- **Never publish the weekly totals.** With few homes, they describe single ones.
- **Only `live_medals.py`, `dns_source.py` and `sharing.py` may open a connection.** `tests/test_privacy_guarantees.py` enforces it.
- **Changing what a `kb/<domain>.yaml` entry says resets its medal.** A new check date, or files in `kb/endpoints/`, don't.
- **Apply `site/schema.sql` changes to the live database before pushing the Worker code that needs them.** `main` deploys at once.
- **`schema.sql` can't add a column to a live table.** Add it by hand first, as was done for `servers` and `carried_from` on 30 December.
- **When an issue or pull request is dealt with, suggest a credit** for the README's Contributors table. The maintainer says yes or no before anyone is added ([how](../CONTRIBUTING.md#credit)).
- **`main` takes no merge commits.** Rebase, or put the work on top as ordinary commits. Never force-push.
- **Start a workflow once, and wait.** Two "Refresh medals" runs at the same moment: one fails, and the maintainer gets an email.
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
- Live since 30 December, with the columns it needs. No real pull request has been through it yet.
- Try one real pull request from a second account before telling people. GitHub has to give a fork's files through this repository's API: the tests can't show that.
- The issue form stays until the maintainer retires it.

## Release notes for 0.2.0

[releases/v0.2.0.md](releases/v0.2.0.md), published on 31 December. A change to the file doesn't change the release on GitHub.

## How to work on it

Standing instructions for Claude are in [CLAUDE.md](../CLAUDE.md). Commands are in [CONTRIBUTING.md](../CONTRIBUTING.md#development). To publish: set the version in `manifest.json`, add
`docs/releases/v<version>.md`, push to `main` (pull first: data releases are prepared on Saturdays), then run Actions → Release, and approve it on the run's page (Review deployments). It runs every check on that commit first, packs the integration (`scripts/pack_release.py`) and publishes nothing if one fails, so allow about three minutes. It works out whether the
version is a beta. Try it on the newest Home Assistant with `scripts/demo_home.py`, and look for our name in its log: the tests use the version in `requirements_test.txt`, which Dependabot raises. Raise `home-assistant-frontend` by hand in the same change, to what that release pins: Dependabot leaves it alone. `scripts/upgrade_versions.py` updates an invented home from every published version, and back: run it before a normal release. `tests/test_upgrade.py` updates a home from v0.1.0's stored data. Update its data when a new version is what most homes have.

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
| The management dashboard for 0.3.0: deployed, **with publishing and Claude off**. `main` deploys it too. Never set `PDM_MANAGE_ENABLED` outside its launch steps | [MANAGE.md](MANAGE.md), `manage/` |
| Disputed reviews, and the daily run that publishes corrections | [DISPUTES.md](DISPUTES.md), `scripts/disputes.py` |
| Why something is the way it is | [DECISIONS.md](DECISIONS.md) |
| The website, including the [privacy policy guide](https://privacydatamap.org/policy-guide/) | [site/README.md](../site/README.md) |
