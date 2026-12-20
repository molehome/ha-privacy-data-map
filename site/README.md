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
printf 'TURNSTILE_SECRET=1x0000000000000000000000000000000AA\nPEPPER=local\nTURNSTILE_HOSTNAME=\nSITE_ORIGIN=http://privacydatamap.org\n' > .dev.vars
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

GitHub reviews (issue template `kb_review.yml`) are recorded by a maintainer with `source='github'`
and `reviewer_hash` set to the HMAC of `github:<user id>`; tooling for this is still to do.
