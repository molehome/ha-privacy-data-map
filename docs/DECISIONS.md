# Decision log

Newest first.

| Date | Decision | Why |
| --- | --- | --- |
| 2026-12-24 | Medals can be downloaded daily, weekly or every 1 to 30 days, chosen beside the switch. An exception to the feature freeze, in 0.2.0b19 | Maintainer asked for it. 30 is the limit because a signed file is ignored after 45 days |
| 2026-12-24 | The signed medals file and the next download time are kept on disk while the option is on. *Amends "in memory" from 21 December* | They were lost at every restart, so each restart downloaded again and "weekly" wouldn't have been true. It holds nothing about the home, and is deleted when the option goes off |
| 2026-12-24 | The health report and shared answers keep separate switches | One switch would bundle two consents: the report says how well the software works, an answer says something about the home. Maintainer agreed |
| 2026-12-24 | The medal download has its own card and switch on the Sharing tab, under a separate heading, "Downloaded from the project". A clarity fix, allowed during the freeze | Maintainer: with two similar cards there, it wasn't clear whether either was the download. It brings a file in and shares nothing, so it isn't listed with the two that send |
| 2026-12-24 | A medal belongs to what an entry says, not to when we last checked it. The four reviews affected were moved to the new hash after comparing the reviewed version with today's | A recheck that found nothing wiped every medal on the site. Reviews of facts that changed stay reset |
| 2026-12-24 | **Feature freeze** from 0.2.0b18 until 0.2.0: fixes, data and documentation only. New ideas wait for 0.3.0 | Maintainer: stop adding while DNS learning finishes and 0.2.0 is prepared |
| 2026-12-24 | Sharing has switches on its tab too: green with a tick for on, grey for off, never red | Maintainer: it must be very evident, and encourage without alarming anyone |
| 2026-12-24 | The README describes the release and is short. Detail and betas are in `docs/GUIDE.md` | Marketplace reviewers and new users read it first, and it was 4,300 words, mostly about betas |
| 2026-12-24 | Where an integration goes is worked out by rules that name none. *Replaces the list of REST and command integrations from the same day* | Maintainer: "how would anybody else resolve this? We need to solve it mechanistically." A list only helps those on it, and local-by-manifest integrations pointed at the internet showed as Local |
| 2026-12-24 | An address makes it Likely, never certain, and the user can correct it | A server at home can have a public name, and nothing is looked up |
| 2026-12-24 | Learning more about an unchanged integration never alerts | It would be news about us, not the home |
| 2026-12-24 | Tabs: Record of processing, What you send, Exposures, DNS lookups, Sharing | Maintainer's order |
| 2026-12-24 | The Exposures page lists what is active with a way to change it, or to say "I'm fine with this"; the rest is folded away | Maintainer: it said 5 active, showed 13 boxes, and gave nothing to do |
| 2026-12-24 | "I'm fine with this" holds for kinds of entity, not each one | Asking again for every new light would teach people to click it away. A first camera or lock is worth asking about |
| 2026-12-24 | REST addresses are read from YAML, host only, and shown only in the panel | They answer the question, but a path can hold a postcode or key, and hosts describe one home |
| 2026-12-24 | The user can say where an unknown integration goes, but not simply hide it | Hiding would make the record less true. An answer makes it more complete, and is labelled as theirs |
| 2026-12-24 | Held reviews are still checked once a day; the issue now points to the maintainer's PDM Management page | Four times a day was tried and dropped the same day: GitHub starts scheduled runs hours late, and the page is always live |
| 2026-12-24 | The review comment box is taller, grows as you write, and takes 5,000 characters instead of 1,000 | A reviewer asked for room to answer completely |
| 2026-12-24 | The release workflow runs every check itself and publishes nothing if one fails, for automatic releases too | 0.2.0b15 was published while a test was failing. The test was wrong, not the code, but a reminder to look is no safeguard |
| 2026-12-24 | A checked list of self-hosted integrations counts as local when set up with a home address ([#5](https://github.com/molehome/ha-privacy-data-map/issues/5)) | Uptime Kuma at home was shown as sending data out. A rule for every integration would call Telegram, Dexcom and Namecheap local: they keep a local webhook address or a short code there. Mail servers are left out because they pass messages on |
| 2026-12-24 | An AI agent that runs at home isn't a data flow | Same mistake: Ollama raised "New data leaving your home" |
| 2026-12-24 | 0.2.0 waits for the DNS learning period (about 29 December) and a few days of real alerts; planned for shortly after New Year | Alerts after learning have never run in a real home |
| 2026-12-24 | The page is called "What you send" and covers template helpers, dashboards, `alert`, `intent_script` and AI instructions. *Replaces "Automations"* | Maintainer asked whether automations were everything a user could make. They aren't: a template button can do all an automation can |
| 2026-12-24 | Text helpers are named, not interpreted | We can't tell what is in one without reading meaning into words. The user can |
| 2026-12-24 | Each new kind we read gets a silent baseline of its own | Nothing changed in the home; we got better at looking |
| 2026-12-24 | Integrations set up only in YAML are in the record | They were missing altogether, some of them cloud services |
| 2026-12-24 | Outside AI tools that can connect in are an exposure, with a count of long-lived tokens | They can read a home and send it to their company, though no integration "sends" anything. Token names could identify people, so only the number is read |
| 2026-12-24 | Watching live actions is left for later | It would catch Node-RED, but means observing activity instead of reading settings |
| 2026-12-24 | What automations and scripts send gets its own page, before Sharing. *Not extra columns in the record* | Maintainer's question. The record describes an integration and holds for everyone; this describes one home |
| 2026-12-24 | The project never receives it, whatever is turned on. It stays out of the report, diagnostics and sensors, and tests check | Maintainer's decision: the project has no interest in this data |
| 2026-12-24 | Baseline at install, shown on the page; then one alert for each addition or change, logged there | Maintainer's decision |
| 2026-12-24 | An edit alerts only if it changes what is sent or where | One on every save would soon be ignored |
| 2026-12-24 | The Activity entity doesn't name the automation | It is kept in history and often sent to a phone through Google |
| 2026-12-24 | The Companion app counts as cloud when a phone has a push address. Its label change raises no alert | It declares `local_push`, but notifications go through Google. Nothing changed in anyone's home |
| 2026-12-24 | "None detected" is replaced by "Depends on what you send it" or "None found in its entities" | It read as an all-clear for AI agents that were being sent camera pictures |
| 2026-12-24 | Entries sent through the GitHub form (`knowledge-base` label) are welcome, but every statement is checked against its source and rewritten before publishing; the sender is credited in `checked_by`, with no medal. The fortnightly sweep handles them | Maintainer's choice, after the first five drafts arrived. A well-formed draft can still cite the wrong page. The sweep didn't look at that label before |
| 2026-12-24 | The form and CONTRIBUTING say that text sent is published under CC BY 4.0 | `kb/` has that licence, and the form didn't say so |
| 2026-12-23 | Known addresses of an integration that isn't set up get their own section, "Not set up here", and leave it after 30 quiet days. *Replaces counting them as Not identified* | They are identified. Mixed in with real unknowns, they looked like work to do |
| 2026-12-23 | The endpoint scan asks fixed file links where they redirect, headers only | National Grid's download is handed to storage that no code names, so it stayed unexplained |
| 2026-12-23 | The site's database is restricted to the EU (new D1 database with jurisdiction `eu`, data copied across) | It happened to be in London with nothing holding it there. A privacy project should be able to say where its data is stored |
| 2026-12-23 | No normal release while a beta is in play. *Replaces releasing a new beta after each normal one* | Maintainer's decision. Nobody on a beta can be offered an older feature set |
| 2026-12-23 | Automatic releases raise only the last version number, every two weeks, for data only, and never during a beta. The maintainer sets the first two | Maintainer's decision. 0.2.0 is his, due in the first week of January; 0.2.1 is the first automatic one |
| 2026-12-23 | Shared answers go into every home's data with nobody in between, data-only releases included | Maintainer's decision: he won't handle issues. So a listed address is only ever Likely, can't raise the "says it's local" repair, waits a week and gives way to disagreement |
| 2026-12-23 | Developers are no longer asked to document an address. *Replaces the drafts at 50 homes* | It needs someone to answer the replies. Using answers for less needs no new consent |
| 2026-12-23 | Users can see every message exactly as sent, saved before it leaves, with what the site kept and ways to check independently | Maintainer's direction: users can't be asked to take our word for it |
| 2026-12-23 | Build optional sharing now, both parts, as a beta; decide about 0.2.0 when the maintainer's learning period ends | Maintainer's decision. It replaces the plan to wait for DNS lookups to reach a normal release. Amends "no telemetry": still none unless you turn it on |
| 2026-12-23 | Two switches, both off; every message sent separately at a random time | The two say different things about a home, and nothing should tie one message to another |
| 2026-12-23 | A health report is counted and discarded, and its totals are emailed, not published | A stored row would describe a home, and with few homes a total does too |
| 2026-12-23 | Names only after 10 networks, confirmed at 50. Drafts for other projects stay in this repository until a person sends them | Raising the number later is easy; lowering it would need consent again. A wrong complaint is public |
| 2026-12-23 | Diagnostics are no longer called safe to post in public | They list every integration in the home |
| 2026-12-23 | Design and test for the whole Home Assistant install base; the maintainer's home is one test case | Maintainer's direction. Thresholds fitted to one home would fail in others |
| 2026-12-23 | Step 6 counts misses, ignores lookups that were due, and leaves out integrations that reload themselves. Clues from 0.2.0b6 and b7 are dropped | Live, it got 3 known hosts wrong before any deliberate reload. In simulation a self-reloading integration caused about 12 wrong answers in 80 |
| 2026-12-22 | CodeQL skips `tests/` and `site/test/` | Its URL check flagged six test assertions that only look for a domain name in a result. Real alerts should stand out. Everything that ships is still scanned |
| 2026-12-22 | The review form asks about a "Not stated" statement the other way round: does the page really not say? | "I can't find it" counted as a dispute even though it agreed with us, on about 450 statements |
| 2026-12-22 | An Activity event entity, an "Items to review" sensor and a blueprint, so alerts need no YAML | Maintainer's request. The bus event stays, for existing automations |
| 2026-12-22 | The Activity entity names integrations, never the address looked up, and groups each kind into one event | The recorder keeps entity attributes, and one scan can find several things: one notification is enough |
| 2026-12-22 | Home Assistant's System options are explained on our Configure screen and in the README | The dialog is Home Assistant's own and can't be changed by an integration |
| 2026-12-22 | Learn which integration asked from reloads, weighed against chance | The data covers about 200 integrations and code search can't see hostnames built while running. This works for any integration, now or later, and stays in the home |
| 2026-12-22 | Score that method on hosts already identified | It gives the trial a real error rate before anyone relies on it for the unidentified ones |
| 2026-12-22 | One reviewer or network can have five disputes counted in 24 hours; the rest are held | One account could mark every entry Disputed, and live medals would carry that into homes. A single dispute still pauses a medal, as decided on 20 December |
| 2026-12-22 | A withdrawn GitHub review is remembered for a year, and only reopening the issue restores it. A maintainer's withdrawal also blocks a new issue from that account for the same entry version | Editing the closed issue used to bring the review back |
| 2026-12-22 | The hourly limit counts an IPv6 /64, not one address, and a network block can send 20 confirmation emails a day | A home has a huge number of IPv6 addresses, so one person could use up the site's 150 emails |
| 2026-12-22 | Review limits are enforced inside database statements and by a unique index, as well as checked first | Requests sent at the same moment all passed the checks |
| 2026-12-22 | Bot Fight Mode stays off for privacydatamap.org | It could challenge Home Assistant's live medal downloads and the GitHub workflows, which aren't browsers |
| 2026-12-22 | `privacy_data_map.rescan` is for administrators; automations still work | The panel and its commands already are |
| 2026-12-22 | Hidden names stop reading only while they are the latest thing seen | TelltaleDNS stores them hidden, so waiting for old rows to become readable would never end |
| 2026-12-22 | AdGuard Home and Pi-hole added during the trial, not after it | Maintainer's choice. They share everything but the reader, so the trial still tests the rest |
| 2026-12-22 | Each DNS reader lists the only requests it can make, and any other is refused before it is sent | AdGuard Home has no read-only accounts, so the limit has to be on our side. A test pins the list |
| 2026-12-22 | AdGuard Home's log is read only from times it returned itself, never from one we choose | From any other time it skips its log file and answers "nothing", with no error. Confirmed on 1.0.3 |
| 2026-12-22 | Sign out of Pi-hole after every run of reads | It allows 16 sessions, each lasting 30 minutes. Leaving them open locked its owner out in testing |
| 2026-12-22 | The readers are tested against the real servers with `scripts/dns_lab.sh` | The maintainer runs neither, so a stand-in alone would only test our own assumptions |
| 2026-12-22 | Credentials saved by Home Assistant's own AdGuard Home and Pi-hole integrations are not reused | They were given to another integration. The user should choose to give them to this one |
| 2026-12-21 | v0.1.0 released and submitted to the HACS default list, with 202 entries | Maintainer's call: the knowledge base now covers every cloud integration in the top 500 that has a single vendor |
| 2026-12-21 | Cloudflare Web Analytics on privacydatamap.org: no cookies, script tag added by our build, privacy notice updated | Maintainer's request. Adding it ourselves keeps `no-transform` and the strict CSP |
| 2026-12-21 | A vendor's known host for an integration that isn't set up is named, but still counts as Not identified | It is often a removed or ignored integration, which is useful to know, but it is not proof |
| 2026-12-21 | "Report it" fills in the registrable domain only, never the full hostname | Hostnames can hold an account or serial number |
| 2026-12-21 | Hosts in the libraries of libraries count as evidence, up to three levels, unless more than three integrations share them | ZHA's firmware check is in zigpy, which ZHA requires only through another library |
| 2026-12-21 | Ignored discoveries are left out of the record, and disabled integrations are shown as not sending | Neither runs, so neither sends anything |
| 2026-12-21 | The site has a guide to writing a privacy policy for an integration | Maintainer's request. Better policies make better entries, and fewer services end up on the "no policy" list |
| 2026-12-21 | The DNS token lives in the config entry's `data`, not its `options` | 0.2.0b1 kept it in the options, and a connected MCP server returned it to an AI chat |
| 2026-12-21 | The DNS trial runs in the public repository, as beta versions; normal releases hide the option | Maintainer's choice: simpler than a second repository, and installs through the Marketplace. Anyone who turns on betas can join |
| 2026-12-21 | The release workflow marks a version like `0.2.0b1` as a pre-release by itself | A beta can't be published as a normal release by mistake |
| 2026-12-21 | DNS integration covers Home Assistant's own lookups only | Maintainer's choice. Other devices' lookups are the household's browsing |
| 2026-12-21 | Read DNS servers directly, TelltaleDNS only at first; no generic log sensor. The maintainer runs it before release *Amended 22 December: AdGuard Home and Pi-hole added* | Maintainer wants to run it himself for a while. A sensor would copy lookups into the recorder |
| 2026-12-21 | DNS alerts: quiet learning, then alert on new domains. An integration that says it is local but looks up its vendor's cloud is flagged even while learning | Maintainer's choice of learn-then-alert. The exception and an end-of-learning summary stop a baseline hiding what was already happening |
| 2026-12-21 | Tie lookups to integrations in ordered evidence steps, each with its own label (Matched, One of, Likely, Possibly, Not identified). Design in [DNS-INTEGRATION.md](DNS-INTEGRATION.md) | Users can't be expected to investigate hostnames; weak evidence must not look like proof |
| 2026-12-21 | Public "No privacy policy found" page (`kb/_no-policy.yaml`), with a form for anyone to send the policy link; links go to a `policy-submission` issue, shown as code, and the issue closes when the integration leaves the list | Maintainer's request. A service is only listed after a real search, with where we looked and the date; the page says plainly it isn't an accusation |
| 2026-12-21 | Site menu item reads "Request an addition" | Maintainer's wording |
| 2026-12-21 | Knowledge-base scope: the top 500 integrations by installs; only cloud ones get hand-written entries; anything needing the maintainer goes in `docs/kb-needs-you.yaml` | Maintainer's direction; local and internal integrations are already shown correctly from their manifests |
| 2026-12-21 | HTML5 push, Opower, CalDAV, IMAP, Scrape, Feedreader, Remote Calendar, Certificate Expiry and Uptime Kuma get no vendor entry | They talk to a server or company the user chooses, so there is no single policy to cite |
| 2026-12-21 | **Opt-in live medal updates**, amending "no network calls": off by default; when on, one daily `GET /api/live-medals` at a random minute, no identifier, version, query string or cookie, fixed User-Agent | Maintainer agreed, on condition that every doc and the options screen say plainly it is the only network call and only if you want it |
| 2026-12-21 | Live medals are signed with Ed25519; the private key was generated inside Cloudflare and exists only as a non-exportable Worker `secret_key`; the public key ships in `const.py` | A compromised or spoofed site can't change what installs show, and the key never passed through anyone's machine |
| 2026-12-21 | Live medals can change medal levels only, in memory; entries still change only in releases; a file older than 45 days is ignored | Remote data can change a badge, never what the map says about data flows |
| 2026-12-21 | While live medals are on, Privacy Data Map lists itself as a cloud flow, with its own knowledge-base entry (`privacy_data_map`) | It must not hide from its own map; turning it on raises the usual new-flow repair |
| 2026-12-21 | `iot_class` stays `calculated` | It describes the default behaviour; the opt-in call is documented and shown in the panel instead |
| 2026-12-21 | Worker invocation (per-request) logs switched off; only the Worker's own warnings, which never contain addresses, are kept | No log of visitors' or installs' IP addresses builds up anywhere we control |
| 2026-12-21 | Requests: Turnstile only, no email, no account, **no free text**; only domains from Home Assistant's own lists (`site/data/integrations.json`) | Nothing personal is collected, and nothing arbitrary can reach the public list or a GitHub issue |
| 2026-12-21 | Request threshold 1: every requested integration gets one `kb-request` issue, updated with its count and closed when the entry is published; at most 15 new issues per hourly run | Maintainer's choice; the domain allow-list and per-network counting stop it being used to spam issues |
| 2026-12-21 | One counted request per network block per integration, fingerprint kept 30 days; max 10 requests per network per hour | Same approach as reviews: no cookies or browser fingerprinting |
| 2026-12-21 | No release yet: v0.1.0 (with everything built on 21 December) waits until the knowledge base is bigger *Superseded: released the same day* | Maintainer's call; the release workflow is ready (Actions → Release → Run workflow) |
| 2026-12-21 | Regional policies: each entry has a main block with a `scope` and optional `by_region` blocks (EU/EEA, UK, US, Canada, Australia). The integration picks the block from Home Assistant's configured country, locally; the site guesses the visitor's region in the browser (time zone, language) and remembers a manual choice in browser storage only | Users anywhere need the policy that applies to them, not the one the maintainer happened to read. No network call or server-side geolocation is added |
| 2026-12-21 | Each region's policy is reviewed and earns its own medal (`domain@us`); the main block keeps its existing review hash so medals already earned still count | A review means "checked against the policy that applies where I live" |
| 2026-12-21 | Retired the `bmw_connected_drive` entry; its site pages redirect to `bavariandata` | Home Assistant removed that integration in 2026.10, and this integration needs 2026.10 or later, so no user can have it |
| 2026-12-20 | Minimum Home Assistant version 2026.10 | Config flows and websocket schemas moved from voluptuous to probatio; supporting older releases would need two code paths |
| 2026-12-20 | The first scan is the baseline; only later additions raise an alert | Alerting on everything at install would be noise |
| 2026-12-20 | Only flow keys (domains, assistant ids, backup agent ids) are stored; the report lives in memory | Keeps the promise of storing no personal data |
| 2026-12-20 | Analytics counts as sending data only when sharing is on | It is a cloud integration that does nothing until the user opts in |
| 2026-12-20 | The panel is a plain web component with no external libraries | No network requests beyond Home Assistant's own websocket |
| 2026-12-20 | Automated tests run on 2026.10 (newest test harness); 2026.12 is checked on a running instance | The test harness does not yet support 2026.12 |
| 2026-12-20 | Name: **Privacy Data Map**; repo `molehome/ha-privacy-data-map`; integration domain `privacy_data_map` | Plain description of what it does |
| 2026-12-20 | One repository for everything, including the knowledge base (`kb/`) | Simpler to maintain; the knowledge base is still licensed separately (CC BY 4.0) for reuse |
| 2026-12-20 | Phased delivery: Phase 1 inventory and exposures (no knowledge base), Phase 2 knowledge base and report, Phase 3 DNS observation | Phase 1 is useful on its own and proves the adapters first |
| 2026-12-20 | No release until Phase 1 is tested on a throwaway Home Assistant instance and approved | Avoid shipping untested code to users |
| 2026-12-20 | Knowledge base pilot: 25 entries on the `kb-pilot` branch, not merged until Phase 1 is tested live. *Superseded: merged into `main` the same day* | Keeps `main` installable while the schema settles |
| 2026-12-20 | Work on one branch: the knowledge base is merged into `main` and `kb-pilot` is deleted; entries stay labelled AI draft until reviewed, and nothing is released until then | Two branches were confusing; the draft label and the no-release rule do the job the branch did |
| 2026-12-20 | Connection evidence is labelled Declared (manifest), From your setup (config changes the answer) or Unknown; Observed is kept for DNS evidence | "Observed" implied traffic had been watched when it had not |
| 2026-12-20 | Unreviewed entries show "Needs review" instead of "AI draft · not reviewed"; the tooltip and `checked_by` still say who drafted it | Shorter and points at the action; provenance stays visible |
| 2026-12-20 | The `iot_class` value `calculated` is shown as "Internal" | Says what it means: talks to nothing outside Home Assistant |
| 2026-12-20 | Built-in integrations of type `hardware` with no `iot_class` count as Local | Green, Yellow and Connect ZBT describe local hardware; at most they check GitHub for firmware |
| 2026-12-20 | Anyone can review; medals by points: Bronze 1, Silver 2-4, Gold 5+; Disputed when any statement is unsupported | 1,000+ entries can't depend on one reviewer |
| 2026-12-20 | Email review 1 point, GitHub review 2; email confirmed by one-time link; address never stored, keyed fingerprint only | Most users have no GitHub account; confirmation proves a real inbox without keeping personal data |
| 2026-12-20 | Review site at privacydatamap.org (.com redirects), Cloudflare Worker + D1 + Turnstile + Email Service, built from `site/` on every push to `main` | One repository, one branch; the site can't drift from the knowledge base |
| 2026-12-20 | GitHub reviews authenticated with the workflow's OIDC token, not a shared secret | Nothing to leak or rotate |
| 2026-12-20 | Medals reach the integration as a bundled snapshot of medal levels only, refreshed every two weeks and only when a level changes | Keeps the no-network-calls promise without an update, and a restart, for every extra review |
| 2026-12-20 | Site serves `no-transform` and a strict CSP *Amended 21 December: we add the beacon ourselves* | Stops Cloudflare injecting its analytics beacon, which the privacy notice rules out |
| 2026-12-20 | Schema stores sourced statements (`statement` + `source`), not ratings; "Not stated in the policy" is a valid answer | Silence in a policy is a finding; scores would be opinion |
| 2026-12-20 | Entries carry `status` (draft, incomplete, reviewed); only a named person can mark one reviewed. *Superseded the same day by review medals* | AI drafts are useful but must be labelled as such in the panel |
| 2026-12-20 | YAML is the source; `scripts/build_kb.py` bundles it to `kb.json`, and CI fails if the two differ | No YAML parsing or schema library at runtime; the integration only reads one JSON file |
| 2026-12-20 | `connection_override` lets an entry correct a wrong manifest `iot_class` from config entry data (Overkiz cloud API) | The manifest describes the best case; the entry describes this home's setup |
| 2026-12-20 | AI services are described by their API/commercial terms, not consumer terms | Home Assistant uses the user's own API key |
| 2026-12-20 | Keep a keyed hash of each review's network block (IPv4 /24, IPv6 /48) for 90 days; one counted review per network per entry; Gold needs 3 networks or a GitHub review | Stops one person making Gold with several email addresses, without cookies or browser fingerprinting |
| 2026-12-20 | Cap unclicked confirmation links at 3 per address per day, and all confirmation email at 150 per day | Stops the form being used to spam a stranger or exhaust the email allowance |
| 2026-12-20 | In the panel, the medal pill is the link to review the entry; the separate "Review this entry" link is gone; medal pills use the theme's text colour for contrast in dark mode | One less line per row; the medal is where people look |

## Open

- Report format: the panel exports Markdown today; decide whether PDF is needed
