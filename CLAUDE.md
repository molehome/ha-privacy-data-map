# Working on Privacy Data Map

## Are you here to review an entry?

If someone asked you to review an entry or a privacy policy, for example "review ring for the UK": **follow
[reviews/PROMPT.md](reviews/PROMPT.md) and nothing below.** The rest of this page is for the maintainer's own sessions.

## About this page

Instructions for Claude. Project state isn't kept here, so this page doesn't go stale.

**Read [docs/HANDOVER.md](docs/HANDOVER.md) first, every time**, including "Rules that are easy to break". Then, as needed:
[docs/NEXT.md](docs/NEXT.md) (state, releases, infrastructure, queue), [docs/DECISIONS.md](docs/DECISIONS.md) (why things are
the way they are) and [docs/DESIGN.md](docs/DESIGN.md).

## Branches and pushing

- **One branch: `main`.** Commit and push there. Don't leave work on another branch or open a pull request unless the
  maintainer asks. If your session can't push to `main`, say so and stop.
- Pull just before you push. Workflows and scheduled tasks push here too. Never force-push.
- **Pushing to `main` deploys privacydatamap.org at once.** Run the checks first, and apply any `site/schema.sql` change to the
  live database before pushing the Worker code that needs it.
- After pushing, wait for the Validate workflow and report the result.

## Ask the maintainer first

Explain the plan in plain language and wait for a clear yes before you:

- change a version number, run the Release workflow or push a tag;
- install a version on, or restart, a live Home Assistant;
- add a feature, or change what is sent, stored or shared;
- delete or edit live reviews or other live data, or change Cloudflare settings. Never toggle DNSSEC.

Don't comment on the Marketplace listing request, open another, or move a released tag.

A question is only a question: answer it, and change nothing.

## Checks

Set up once, with Python 3.14:

```bash
python3.14 -m venv .venv && . .venv/bin/activate   # or: uv venv -p 3.14 .venv
pip install -r requirements_test.txt               # or: uv pip install -r requirements_test.txt
```

Before every push that touches code, data or the site:

```bash
ruff check . && ruff format --check .
python scripts/build_kb.py --check
python scripts/build_endpoints.py --check
python scripts/review_file.py check
python scripts/readings.py check
python site/build.py
node --test site/test/*.test.mjs
(cd manage && npm ci --ignore-scripts --omit=dev && python build_data.py && node --test test/*.test.mjs)
timeout 900 pytest -q </dev/null
```

Changes to `dns_source.py`, `adapters.py` or `automation_scan.py` need more: see [CONTRIBUTING.md](CONTRIBUTING.md#development).

## How to build

- **For every Home Assistant home, not the maintainer's.** Fix the rule, never the single case, and test it on invented homes.
- **Quick matters as much as right.** Scans run in Home Assistant's own loop, so a slow one freezes the home. Test with huge, deep, circular and malformed
  input too (`tests/test_awkward_input.py`), and with things other people made, not only homes we invented.
- **No new network calls**, and nothing sent that the user hasn't turned on and can't see.
- **Unknown is never shown as "none".** Say what couldn't be worked out.
- **This repository is public.** Nothing about the maintainer's home, network or accounts goes in it, commit messages included.
- **Bronze needs everything in [docs/AI-REVIEW.md](docs/AI-REVIEW.md)**, and a record made with `scripts/readings.py`. Never write `settled` by hand. If you change
  what an entry says without two new readings, drop it.
- **Before opening a policy, look it up in `kb/_pages.yaml`.** Never open one marked `person`. [How policies are collected](docs/COLLECTING-POLICIES.md).
- Every knowledge-base statement needs a link to the vendor's own source and a check date. "Not stated" means the whole policy
  was read. See [kb/README.md](kb/README.md).

## Documentation

- Update the docs in the same push as the change: `README.md`, `docs/GUIDE.md`, `docs/DESIGN.md`, and a row in
  `docs/DECISIONS.md` for a decision.
- Before finishing, update `docs/HANDOVER.md` and `docs/NEXT.md` if the state changed. The next session starts from them.
- Write in plain language, in short sentences.

## Working in parallel

Several sessions may share this repository. Keep to the files your task needs. For knowledge-base work, take named entries, and
rebuild the bundles after pulling rather than merging them by hand. If someone else has changed the same entry, stop and say so.
