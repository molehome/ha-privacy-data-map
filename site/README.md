# privacydatamap.org

The public site for the knowledge base and its reviews. Static pages are built from `../kb/*.yaml`;
a Cloudflare Worker serves them and runs the review API.

| Path | What |
| --- | --- |
| `build.py` | Builds `dist/` from the knowledge base |
| `src/` | Styles, page script, headers, privacy notice, self-hosted fonts (OFL) |
| `src/policy-guide.html` | `/policy-guide/`: how to write a privacy policy for an integration, with a template. Good advice, not legal advice |
| `worker/index.js` | Review API: submit, confirm, medals; daily clean-up |
| `schema.sql` | D1 schema (`privacydatamap-reviews`) |
| `data/disposable-domains.txt` | Disposable email domains (ivolo/disposable-email-domains, MIT) |

## Local development

```sh
cd site
npm ci
pip install pyyaml
printf 'TURNSTILE_SECRET=1x0000000000000000000000000000000AA\nPEPPER=local\nTURNSTILE_HOSTNAME=\nSITE_ORIGIN=http://privacydatamap.org\n' > .dev.vars   # wrangler dev rewrites Origin to the route host
npx wrangler d1 execute privacydatamap-reviews --local --file schema.sql
TURNSTILE_SITEKEY=1x00000000000000000000AA npm run dev
```

## Production

- Deployed by Cloudflare Workers Builds from `main` (root `site`, build `pip install --quiet pyyaml==6.0.3 && python3 build.py`, deploy `npx wrangler deploy`).
- Secrets on the Worker: `TURNSTILE_SECRET`, `PEPPER`, `MEDALS_SIGNING_KEY`. `PEPPER` keys every fingerprint; rotating it resets duplicate detection.
- No email address is ever stored. See `src/privacy.html`.

## Moderation

A confirmed review is stored with status `held`, and doesn't count, when `held_reason` is:

| Reason | Meaning |
| --- | --- |
| `network` | Another review of the same entry version already counts from the same network block (IPv4 /24, IPv6 /48) |
| `burst` | Several reviews from one connection within the burst window |
| `quick` | Sent less than 60 seconds after the form opened |
| `no_sources` | Sent without opening any source link |

`held-reviews.yml` opens a GitHub issue ("Reviews waiting for you", label `held-reviews`) when any exist and closes it
when none are left. To see them:

```sh
npx wrangler d1 execute privacydatamap-reviews --remote --command \
  "SELECT id, domain, held_reason, answers, comment, datetime(created_at/1000,'unixepoch') FROM reviews WHERE status='held'"
```

Release one with `UPDATE reviews SET status='confirmed', held_reason=NULL WHERE id='…'`, or delete it.

## Limits

| Limit | Value | Where |
| --- | --- | --- |
| Unclicked confirmation links per address | 3 per 24 h | `MAX_PER_ADDRESS_PER_DAY` |
| Confirmation emails, whole site | 150 per 24 h | `MAX_EMAILS_PER_DAY` |
| Minimum time on the form | 60 s | `MIN_REVIEW_MS` |
| Networks needed for Gold (without GitHub) | 3 | `GOLD_MIN_NETWORKS` |
| Network fingerprint kept | 90 days | `NET_TTL_MS` |
| Connection fingerprint kept | 30 days | `IP_TTL_MS` |

## GitHub reviews

Issues from the `kb_review.yml` template carry the `kb-review` label. `.github/workflows/kb-review.yml` parses the
issue (in Python, never in a shell) and posts it to `POST /api/github-review` with a GitHub Actions OIDC token
(audience `https://privacydatamap.org`). The Worker verifies the token's signature against GitHub's published keys
and requires this repository, `refs/heads/main`, the `issues` event and that exact workflow file. It stores the review
with `source='github'`, `ref='github:#<issue>'` and `reviewer_hash` = HMAC of `github:<user id>`, then the workflow
comments the result on the issue. Editing the issue updates the review; closing it as "not planned" withdraws it.

## Medals in the integration

`.github/workflows/refresh-medals.yml` runs every other Monday (even ISO weeks) and on demand: it reads `/api/medals`
and, only if an entry's medal level changed, rewrites `kb/medals.json`, rebuilds the bundle and commits. Points and
reviewer counts are not copied, so a 20th review of a Gold entry creates no update.

## Email

- Reviews send from `review@privacydatamap.org` via Cloudflare Email Service (DKIM signed, return path `cf-bounce`).
- `privacy@privacydatamap.org` forwards to the maintainer (Email Routing); every other address is dropped.

## Tests

`node --test site/test/*.test.mjs` covers the OIDC checks (forged, wrong repo, branch, workflow, event, audience,
expiry), email normalisation and medal thresholds.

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

## Screenshots

`src/img/panel-*.webp` are captured by `scripts/screenshots.py` from a throwaway Home Assistant with a demo home, never
a real one. Re-run it whenever the panel changes.

## No privacy policy found

`/no-policy/` lists the integrations in `kb/_no-policy.yaml`. `POST /api/policy-submissions` takes a domain from that
list and an https link (Turnstile, 5 per network per day; D1 `policy_submissions`, deleted after 90 days).
`.github/workflows/policy-submissions.yml` reads them hourly from `POST /api/policy-submissions/pending` with its own
OIDC token and keeps one `policy-submission` issue per integration.
