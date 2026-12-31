# privacydatamap.org

The public site for the knowledge base and its reviews. Static pages are built from `../kb/*.yaml`;
a Cloudflare Worker serves them and runs the review API.

| Path | What |
| --- | --- |
| `build.py` | Builds `dist/` from the knowledge base |
| `../kb/_about.yaml` | What each integration does: the paragraph under its name |
| `src/` | Styles, page script, headers, redirects, privacy notice, panel screenshots, self-hosted fonts (OFL) |
| `src/policy-guide.html` | `/policy-guide/`: how to write a privacy policy for an integration, with a template. Advice, not legal advice |
| `worker/index.js` | The API: reviews, medals, live medals, integration requests, policy links; daily clean-up |
| `worker/manage-hook.js` | Tells the management dashboard about reviews, and makes fingerprints for it. On since 2026-12-31; `MANAGE_HOOK` `"off"` stops both: [docs/MANAGE.md](../docs/MANAGE.md) |
| `worker/share.js` | Opt-in sharing from Home Assistant: weekly totals, answers, names, the Monday summary ([design](../docs/SHARING.md)) |
| `schema.sql` | D1 schema (`privacydatamap-reviews-eu`) |
| `data/integrations.json` | Integrations that can be requested |
| `data/disposable-domains.txt` | Disposable email domains (ivolo/disposable-email-domains, MIT) |

## Local development

```sh
cd site
npm ci
pip install pyyaml
printf 'TURNSTILE_SECRET=1x0000000000000000000000000000000AA\nPEPPER=local\nTURNSTILE_HOSTNAME=\nSITE_ORIGIN=http://privacydatamap.org\n' > .dev.vars   # wrangler dev rewrites Origin to the route host
npx wrangler d1 execute privacydatamap-reviews-eu --local --file schema.sql
TURNSTILE_SITEKEY=1x00000000000000000000AA npm run dev
```

## Production

- Deployed by Cloudflare Workers Builds from `main` (root `site`, build `pip install --quiet --require-hashes --only-binary :all: -r build-requirements.txt && python3 build.py`, deploy `npx wrangler deploy`). Packages are installed by hash, and none may run a script of its own (`.npmrc`).
- Secrets on the Worker: `TURNSTILE_SECRET`, `PEPPER`, `MEDALS_SIGNING_KEY`. `PEPPER` keys every fingerprint; rotating it resets duplicate detection.
- No email address is ever stored. See `src/privacy.html`.
- The database, `privacydatamap-reviews-eu`, was created with `--jurisdiction eu`, so Cloudflare only runs it and stores its data in the EU. This
  can't be added later: create any replacement with it too. It covers the database only. The Worker answers from whichever
  Cloudflare location is nearest the visitor, and email, Turnstile and Web Analytics are separate, so the notice says
  "stored in the EU", never "doesn't leave the EU".

## Review form

Any answer except `yes` disputes the entry. A statement that only says "Not stated" (`is_silent()` in `build.py`) offers
`yes` (the page doesn't say) and `no` (it does), without "I can't find it". Write a silent finding as exactly "Not stated."
or "Not stated in the policy." so the form recognises it.

An answer that disputes a statement opens a box asking for the source's own words (optional, up to `MAX_QUOTE` characters), kept in
`reviews.quotes`. `fixed` in `reviews.answers` means disputed, then corrected: it counts like `yes`, and the form can't send it.

An entry with a block `answers` is asked about in the order and words of `../kb/_questions.yaml`: ids `answers.<id>`. "Couldn't check" is shown
but not asked about, so it isn't in `data/kb.json`. An entry without `answers` keeps the statements it had, and its version: a test compares both with
the code from before.

## Evidence

`../kb/evidence/<domain>.yaml` gives the passage behind each statement. `build.py` loads `../scripts/evidence.py` by path, so that file must
need nothing but PyYAML. Links use text fragments (`#:~:text=`). PDFs, and sources with an anchor of their own, open as they are.

## Order of the knowledge base

`/kb/` is sorted by the opt-in installs in `data/integrations.json`. `app.js` colours in the top 20 houses and works out "Most used, not yet checked by a person"
from `/api/medals`. A policy of any region with Silver or Gold counts: Bronze is AI alone.

## Carried reviews

When entries were rewritten for the fixed questions, their medals were carried across once. `reviews.carried_from` holds the old version. Such a review
counts as before, and `/api/medals` says `carried: true` when a policy's medal rests on carried reviews alone. When the same person reviews the
new version, the carried one is deleted in the same transaction, even if the new one is held. `/api/live-medals` carries only Silver, Gold and Disputed.

`python scripts/carry_reviews.py list.json` prints the SQL for a list of `{key, old_hash, new_hash}` and runs nothing. The column has to exist first:

```sh
npx wrangler d1 execute privacydatamap-reviews-eu --remote --command "ALTER TABLE reviews ADD COLUMN carried_from TEXT"
```

`schema.sql` can't add it to a database that already has the table. **Add it before pushing the Worker that reads it**, or every medal request fails.

## Our own entry

`privacy_data_map` is this project's own entry. `GET /api/own-decisions` lists the disputes about it that were turned down, from D1
`own_decisions`, and `app.js` shows them on the entry. The maintainer's dashboard writes the rows. Statement ids get their names from
`FIELD_LABELS` and `LIST_LABELS` in `build.py`.

## Held reviews

A confirmed review is stored with status `held`, and doesn't count, when `held_reason` is:

| Reason | Meaning |
| --- | --- |
| `network` | Another review of the same entry version already counts from the same network block (IPv4 /24, IPv6 /48) |
| `burst` | Several reviews from one connection within the burst window |
| `quick` | Sent less than 60 seconds after the form opened |
| `no_sources` | Sent without opening any source link |
| `servers` | A review file says the servers in the code don't fit the policy, and disputes nothing. The public issue only says that a person has to look |
| `disputes` | The reviewer (or, by email, their network) already has 5 disputes counted in the last 24 h. Applies to GitHub reviews too |

`held-reviews.yml` opens a GitHub issue ("Reviews waiting for you", label `held-reviews`) when any exist and closes it
when none are left. It is scheduled once a day at 07:23 UTC, but GitHub often
starts it hours late (between 14:55 and 16:57 on 21-24 December 2026). To check at once, use **Run workflow** on the Actions page.

The maintainer accepts, releases or rejects them on the PDM Management page of his private dashboard, together with every review
that disputes something: see [docs/DISPUTES.md](../docs/DISPUTES.md). By hand, to see them:

```sh
npx wrangler d1 execute privacydatamap-reviews-eu --remote --command \
  "SELECT id, domain, held_reason, answers, comment, datetime(created_at/1000,'unixepoch') FROM reviews WHERE status='held'"
```

Release one (a dispute then shows on the entry) with `UPDATE reviews SET status='confirmed', held_reason=NULL WHERE id='…'`, or delete it.
For a held GitHub review, close its issue as "not planned" instead of deleting the row: a deleted row comes back if the
author edits the open issue.

## Limits

| Limit | Value | Where |
| --- | --- | --- |
| Unclicked confirmation links per address | 3 per 24 h | `MAX_PER_ADDRESS_PER_DAY` |
| Confirmation emails, whole site | 150 per 24 h | `MAX_EMAILS_PER_DAY` |
| Confirmation emails, one network block (IPv4 /24, IPv6 /48) | 20 per 24 h | `MAX_EMAILS_PER_NET_PER_DAY` |
| Reviews by email, one connection (IPv4 address, IPv6 /64) | 10 per hour | `MAX_PER_IP_PER_HOUR` |
| Disputes counted, one reviewer or network block | 5 per 24 h, the rest held | `MAX_DISPUTES_PER_DAY` |
| Size of one review | 128 KB | `MAX_BODY` |
| Minimum time on the form | 60 s | `MIN_REVIEW_MS` |
| Networks needed for Gold (without GitHub) | 3 | `GOLD_MIN_NETWORKS` |
| Network fingerprint kept | 90 days | `NET_TTL_MS` |
| Connection fingerprint kept | 30 days | `IP_TTL_MS` |
| Withdrawn GitHub reviews remembered | 1 year | `WITHDRAWN_TTL_MS` |
| Sharing: messages from one network block | 40 a day | `MAX_PER_NET_PER_DAY` in `share.js` |
| Sharing: networks before a name is accepted, and to confirm it | 10, 50 | `REVEAL_AT`, `CONFIRM_AT` |
| Sharing: reports, answers and totals kept | 8, 100 and 400 days | `share.js` |
| Public lists (`/api/medals`, `/api/requests`) cached | 60 s per Cloudflare location | `PUBLIC_LIST_TTL_S` |

The email limits are checked twice: first for a clear message, then inside the `INSERT`, so requests sent at the same
moment can't all slip under one. The unique index `reviews_once` does the same for one review per person per entry version.

## GitHub reviews

Issues from the `kb_review.yml` template carry the `kb-review` label. `.github/workflows/kb-review.yml` parses the
issue (in Python, never in a shell) and posts it to `POST /api/github-review` with a GitHub Actions OIDC token
(audience `https://privacydatamap.org`). The Worker verifies the token's signature against GitHub's published keys
and requires this repository, `refs/heads/main`, the `issues` event and that exact workflow file. It stores the review
with `source='github'`, `ref='github:#<issue>'` and `reviewer_hash` = HMAC of `github:<user id>`, then the workflow
comments the result on the issue. Editing the open issue updates the review; closing it as "not planned" withdraws it.
This is the older way.

**Review files** ([reviews/](../reviews/README.md)) come from `.github/workflows/review-merged.yml`, after a merge. A message with a `path` has to carry
that workflow's token (`push` event), and one without can't. It holds the version reviewed and an answer to every statement (`yes`, `no`, `missing`).
`ref` is `github:reviews/<path>`. The answer `stale` means the site has another version of the entry: nothing is stored, and the workflow tries again
for ten minutes. A file sent twice unchanged changes nothing. A deleted file withdraws the review. If someone other than its author deleted it, that person
can't review the same version again, unless the row in `withdrawn` is removed. `reviews.servers` holds the servers verdict and is never sent out.

A withdrawn review stays withdrawn. The workflow ignores edits to a closed issue, and D1 `withdrawn` remembers the issue, so
only reopening it brings the review back. GitHub doesn't let authors reopen an issue a maintainer closed. If someone other
than the author closed it, a new issue from the same account for the same entry version is refused too.

## Medals in the integration

`.github/workflows/refresh-medals.yml` runs every other Monday (counted from 21 December 2026) and on demand: it reads `/api/medals`
and, only if an entry's medal level changed, rewrites `kb/medals.json`, rebuilds the bundle and commits. Points and
reviewer counts are not copied, so a 20th review of a Gold entry creates no update.
If the site sends anything but entry names and the five medal levels, the run stops before it commits.

## Email

- Reviews send from `review@privacydatamap.org` via Cloudflare Email Service (DKIM signed, return path `cf-bounce`).
- `privacy@privacydatamap.org` forwards to the maintainer (Email Routing), and so does `dmarc@privacydatamap.org`, which gets the
  daily DMARC reports; every other address is dropped.

## Tests

`node --test site/test/*.test.mjs` (Node 22.13 or later):

- `worker.test.mjs`: the OIDC checks (forged, wrong repo, branch, workflow, event, audience, expiry), email normalisation,
  medal thresholds and signing.
- `api.test.mjs`: the review API against a real SQLite database built from `schema.sql`: limits, requests sent at the same
  moment, withdrawals, the dispute limit, caching and malformed input.

`schema.sql` can be run again safely. Apply a change to it before pushing Worker code that needs it, because `main` deploys itself:
`npx wrangler d1 execute privacydatamap-reviews-eu --remote --file schema.sql`. A new column in an existing table needs its `ALTER TABLE` too: the file only makes tables that aren't there.

## Integration requests

`/request/` lets anyone ask for an integration to be added: Turnstile only, no email, no account, no free text.
`POST /api/requests` accepts only domains in `data/integrations.json` (built by `scripts/build_integration_list.py`
from Home Assistant's manifests and public analytics), refuses domains already in the knowledge base, and counts one
request per network block per domain (D1 `requests` and `request_log`; the fingerprint is deleted after 30 days).
`GET /api/requests` is the public "Most requested" list. `.github/workflows/kb-requests.yml` runs hourly and keeps
one `kb-request` issue per requested domain.

## Live medals

`GET /api/live-medals` serves the medal levels for Home Assistant installs that turned on live medal updates (off by
default). The body is `{"v":1,"payload":<base64 JSON>,"sig":<base64 Ed25519 signature>}`, signed with
`MEDALS_SIGNING_KEY`, a `secret_key` binding (Ed25519, sign only, not exportable) generated inside Cloudflare. The
public key is `LIVE_MEDALS_PUBLIC_KEY` in the integration's `const.py`. Responses are cached at the edge for an hour
with an ETag, so most daily checks are a 304. Rotating the key means a new secret and a release with the new public
key; installs on the old release fall back to their bundled medals.

## Logs

Worker invocation logs are off (`observability.logs.invocation_logs: false`), so no per-request log, and no log of IP
addresses, is kept. The Worker's own warnings and errors still are; they never include addresses.

## Analytics

Cloudflare Web Analytics counts page loads, without cookies. The script tag is added by `build.py`, not by Cloudflare,
because pages are served `no-transform`; `src/_headers` allows only its two hosts. The privacy notice describes it, so
change both together.

## Screenshots

`src/img/panel-*.webp` are captured by `scripts/screenshots.py` from a throwaway Home Assistant with a demo home, never
a real one. Re-run it whenever the panel changes.

## No privacy policy found

`/no-policy/` lists the integrations in `kb/_no-policy.yaml`. `POST /api/policy-submissions` takes a domain from that
list and an https link (Turnstile, 5 per network per day; D1 `policy_submissions`, deleted after 90 days).
`.github/workflows/policy-submissions.yml` reads them hourly from `POST /api/policy-submissions/pending` with its own
OIDC token and keeps one `policy-submission` issue per integration.
