# Handover: where things stand and what's next

Last updated: 2026-12-20, end of the first build session (after the security review and its fixes).

## State

| Part | State |
| --- | --- |
| Integration (`custom_components/privacy_data_map`) | Phase 1 complete, running on the maintainer's live Home Assistant from `main`. No release tagged yet |
| Knowledge base (`kb/`) | 40 entries: 38 draft, 2 incomplete (`netatmo`, `smartthings`). Covers all 25 cloud integrations on the maintainer's instance plus 15 more |
| Site ([privacydatamap.org](https://privacydatamap.org)) | Live. Built from `site/` by Cloudflare Workers Builds on every push to `main` |
| Reviews | Email (1 point) and GitHub (2 points) both live. One real review so far: `alexa_devices`, Bronze |
| Medals in the panel | The medal pill (or "Needs review") links to the entry's review page; there is no separate review link. Snapshot `kb/medals.json`, refreshed every other Monday by `refresh-medals.yml`, only when a medal level changes |
| Review protections | Security review done 2026-12-20; all findings fixed (see below) |
| CI | `validate.yml` (hassfest, HACS, tests, lint, bundle check, site build, Worker tests), CodeQL, Dependabot (actions, pip, npm in `site/`) |

## Infrastructure

| Item | Detail |
| --- | --- |
| Domains | `privacydatamap.org` (main), `privacydatamap.com` and `www.` redirect. Cloudflare Registrar, locked, auto-renew, WHOIS privacy |
| DNSSEC | Turned on 2026-12-20, pending at the time of writing. Do not toggle it; check it went active |
| TLS | Full (strict), min TLS 1.2, HSTS 1 year with subdomains (not preloaded) |
| Worker | `privacydatamap`, custom domain only (no workers.dev, no previews). Secrets: `TURNSTILE_SECRET`, `PEPPER` |
| Database | D1 `privacydatamap-reviews` |
| Bot check | Turnstile widget for `privacydatamap.org` (public site key in `site/build.py`) |
| Email out | Cloudflare Email Service from `review@privacydatamap.org` (DKIM, return path `cf-bounce`). New domain: Outlook.com sent the first message to Junk. Quota 200 a day (checked 2026-12-20 via `GET /accounts/{id}/email/sending/limits`); it rises automatically with reputation, or on request. Workers Paid includes 3,000 a month, then $0.35 per 1,000. Reputation healthy; suspension risk at 2% complaints, 70% bounces or 40% spam rejections (after 100 sends) sustained for 168 h. If the quota rises, raise `MAX_EMAILS_PER_DAY` to about 75% of it |
| Email in | `privacy@privacydatamap.org` forwards to the maintainer; everything else is dropped |
| GitHub | Cloudflare Workers and Pages app has access to this repository (needed for automatic deploys). Labels `kb-review`, `held-reviews` exist |
| Build command | `pip install --quiet pyyaml==6.0.3 && python3 build.py` (PyYAML pinned; bump it here and in the Cloudflare trigger together) |

## Decided, so don't reopen

- One branch: `main`.
- The integration makes no network calls; medals ship as a snapshot.
- Users restart when Marketplace asks; no reload-in-place for knowledge-base updates.
- Medals: Bronze 1, Silver 2-4, Gold 5+, Disputed on any unsupported statement. Email 1 point, GitHub 2.
- Medal snapshot every two weeks, only on a level change.
- Gold also needs breadth: reviews from at least 3 different networks, or one GitHub review. Otherwise 5+ points shows Silver.
- Network block fingerprint (IPv4 /24, IPv6 /48) is kept 90 days; only the keyed hash, never the address. One counted review per network per entry version.

## Security review, 2026-12-20 (all fixed)

| Finding | Fix |
| --- | --- |
| M1 Form could mail-bomb an address, or exhaust the daily email allowance | Max 3 unclicked links per address per 24 h; site-wide 150 emails per 24 h (Cloudflare allows 200) |
| M2 Several email addresses from one person could make Gold | Network fingerprint, one counted review per network per entry; reviews under 60 s or with no source opened are held; Gold needs 3 networks or GitHub |
| L1 Bot comments echoed the issue's domain as typed | Only echoed if it matches `^[a-z0-9_]{1,64}$` |
| L2 Unpinned PyYAML in the deploy build | Pinned to 6.0.3 in the Cloudflare build trigger |
| L3 Held reviews sat unseen | `held-reviews.yml` runs daily at 07:23 UTC, asks `POST /api/held` (OIDC, that workflow only) and opens, updates or closes the "Reviews waiting for you" issue |

Accepted, not fixed: HSTS not preloaded; DNSSEC pending; anyone with `PEPPER` plus the database could test guessed addresses; the Origin check only stops browser CSRF (Turnstile is the real control). Someone with five addresses on five networks can still make Gold; a single dispute pauses it.

## Next, in order

1. **Requests from the site.** Somewhere on privacydatamap.org for anyone to ask for an integration to be added
   (proposal below). Not built yet.
2. **Show the panel on the site.** The site explains the knowledge base but never shows what the integration
   looks like in Home Assistant (proposal below). Not built yet.
3. **Decide: first release before or after expanding the knowledge base.** Recommendation: tag v0.1.0 first.
4. **Fix the two incomplete entries**: `smartthings` (now live on the maintainer's instance) and `netatmo`.
5. **Expand the knowledge base, batch 3**: about 50 of the most-installed cloud integrations without an entry,
   using Home Assistant's public install counts. Same process as batches 1 and 2: draft from the vendor's own
   policy, check every statement against its source a second time, fix, build, deploy. Long-term target and
   tiers: see "Knowledge base: how big it should get" below.
6. **Test a real GitHub review** end to end (open an issue from the `kb_review` template).
7. **Merge open Dependabot pull requests.**
8. **Decide: opt-in live medal updates** (proposal below). Not built; would amend the "no network calls" decision.
9. Later: Phase 3 (DNS observation via TelltaleDNS), default Marketplace listing, Home Assistant brands entry.

## Proposal: showing the panel on the site

Requested by the maintainer on 2026-12-20: the website needs an example of the dashboard to show what this
actually does.

| Question | Proposal |
| --- | --- |
| Where | On the home page, straight after the hero: a "See it in Home Assistant" section. The same images can go at the top of the README |
| What | Screenshots of the panel: the Record of processing table (the main one), plus Exposures and the data-category breakdown. Each with one line saying what it shows |
| Whose data | The test Home Assistant instance in the workspace, set up with a believable demo home (Alexa, Ring, Nest, Octopus Energy, a BMW, a local Zigbee hub). **Never the maintainer's live instance**: it would show his integrations, devices and counts |
| How it's made | Captured with Playwright from the test instance, in light and dark themes, at 2x for sharp text; saved as WebP and AVIF in `site/src/img/`, self-hosted (the content security policy allows only the site's own images) |
| Accessibility | Full alt text describing what each screenshot shows; the light or dark image picked by `prefers-color-scheme` |
| Keeping it current | A script (`site/scripts/screenshots.mjs`) re-captures them, so they can be refreshed whenever the panel changes, rather than going stale |
| Not doing | No live or interactive demo: it would need a hosted Home Assistant, and a static image tells the story |
| Optional | An annotated version of the Record of processing shot, with three numbered callouts: the connection, the company and region, the medal you can select to review the entry |

## Proposal: requesting an integration

- A "Request an integration" form on the knowledge-base page and on a page of its own.
- Fields: integration domain or name (required), optional link to its Home Assistant docs page, optional note.
  No email and no account: Turnstile only, so no personal data is collected.
- Requests for the same domain add up, giving a public "Most requested" list that also sets the order of work.
- Stored in a new D1 table `requests` (domain, count, first and last requested, a network fingerprint per request
  for rate limiting, cleared after 30 days). Rate limited per network.
- A scheduled workflow could read the public list and open a GitHub issue once a request passes a threshold
  (for example 3), using the workflow's own token. The Worker holds no GitHub credentials, and shouldn't.
- GitHub users can still use the existing `kb_entry` issue template.
- The privacy notice needs a line for requests.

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
| 1 | Top 200 core cloud integrations | Hand-written, "Needs review" until reviewed |
| 2 | Custom integrations with 2,000+ installs (about 170), cloud ones only (probably 80-100) | Hand-written. Many of the biggest are local and drop out (localtuya, frigate, spook, adaptive_lighting, alarmo) |
| 3 | About 720 core local integrations | Generated from `manifest.json` as "stays local" stubs, marked auto-classified, not sent for review |
| 4 | Everything else | Fallback from the manifest's `iot_class`, shown as "Unknown"; users can request an entry |

Biggest gaps on 2026-12-20, by installs: `co2signal`, `google`, `speedtestdotnet`, `home_connect`, `lg_thinq`,
`telegram_bot`, `openweathermap`, `open_meteo`, `google_assistant`, `ios`, `google_drive`, `caldav`, `onedrive`,
`miele`, `switchbot_cloud`, `tibber`, `ecovacs`, `alexa`, `blink`, `ezviz`.

Caveat: `iot_class` is the developer's own label. A "local" integration found to call a cloud gets a hand-written entry.

## Proposal: opt-in live medal updates

Asked by the maintainer on 2026-12-20: could users who want faster review updates switch on pulling medals from
privacydatamap.org, instead of waiting for the bundled snapshot? Yes; `GET /api/medals` already exists and
`kb/medals.json` already names it as its `source`. Not built.

| Question | Proposal |
| --- | --- |
| Default | Off. Opt-in in the options flow, with a plain description of what is sent and to whom |
| What's fetched | The whole medals file, never a per-integration query (that would tell Cloudflare which integrations someone runs) |
| What's sent | A bare GET: no identifier, no version, no query string. `If-None-Match` with the ETag, so most polls are a 304 |
| How often | Daily, at a random minute per install |
| Integrity | Response signed with Ed25519; public key shipped in the integration; anything unsigned or invalid is ignored |
| Scope | Medals and review status only. Knowledge-base entries still ship only in releases, so remote data can change a badge but never what the map says about data flows |
| Failure | Silent fallback to the bundled `medals.json`; use whichever `as_of` is newer |
| Apply | In memory through the coordinator, no restart (bundled updates still use the restart decision) |
| Honesty | When on, the integration lists itself as a flow in its own map: Privacy Data Map → Cloudflare (global) → IP address, daily |
| Site side | Sign the response, add an ETag and `Cache-Control` so the edge serves most requests. Exclude `/api/medals` from Workers Logs or lower `head_sampling_rate` (now 1), so no log of Home Assistant users' IPs builds up |
| Privacy notice | Add a paragraph on `/api/medals` requests: what is logged and for how long |
| Size | About an evening, mostly signing and tests |
