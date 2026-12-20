# privacydatamap.org

The public site for the knowledge base and its reviews. Static pages are built from `../kb/*.yaml`;
a Cloudflare Worker serves them and runs the review API.

| Path | What |
| --- | --- |
| `build.py` | Builds `dist/` from the knowledge base |
| `src/` | Styles, page script, headers, privacy notice, self-hosted fonts (OFL) |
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

- Deployed by Cloudflare Workers Builds from `main` (root `site`, build `pip install pyyaml && python3 build.py`, deploy `npx wrangler deploy`).
- Secrets on the Worker: `TURNSTILE_SECRET`, `PEPPER`. `PEPPER` keys every fingerprint; rotating it resets duplicate detection.
- No email address is ever stored. See `src/privacy.html`.

## Moderation

Reviews from a burst on one network are stored with status `held` and don't count. To see them:

```sh
npx wrangler d1 execute privacydatamap-reviews --remote --command \
  "SELECT id, domain, answers, comment, datetime(created_at/1000,'unixepoch') FROM reviews WHERE status='held'"
```

Release one with `UPDATE reviews SET status='confirmed' WHERE id='…'`, or delete it.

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
