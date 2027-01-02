# Contributing

Thanks for helping. Two kinds of contribution are most useful.

## Reviews

The quickest way to help: pick an entry at [privacydatamap.org](https://privacydatamap.org/kb/) and check it against
its sources. No account needed.

With a GitHub account, send a review as a pull request instead. It counts double, and Claude Code, Codex or another AI tool can do
the reading: clone your fork, open it there and say, for example, "Review ring for the UK". You confirm every answer yourself.
[How it works](reviews/README.md). Your GitHub name stays in the public history for good.

The older way, a [review issue](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_review.yml), still works.

## Knowledge-base entries

See [kb/README.md](kb/README.md). Every claim needs a link to the vendor's own published source and a check date.

Open a pull request, or use the [knowledge-base entry form](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_entry.yml).
A policy link is enough, and a full draft is welcome, AI-assisted or not. We check every statement against its source
before publishing, so your text may be reworded, corrected or cut. The entry credits you. It gets Bronze after two separate AI readings, and Silver once a person has reviewed it:
sending it doesn't count as a review. By sending text, you agree to publish it under CC BY 4.0, the licence of `kb/`.

Does your own integration need a privacy policy? [This guide](https://privacydatamap.org/policy-guide/) has a template.

## DNS hosts

If the DNS lookups tab can't identify an address, or gets it wrong, use **Report it** in the panel or the
[DNS lookup form](https://github.com/molehome/ha-privacy-data-map/issues/new?template=dns_lookup.yml). Leave out full
hostnames that contain an account number. Fixes go in `endpoints/decisions.yaml` or `endpoints/homeassistant.yaml`.

## Reporting a bug

Use the [bug report](https://github.com/molehome/ha-privacy-data-map/issues/new?template=bug_report.yml). Say which version you run, and remove anything personal from logs and screenshots. Security problems go through [SECURITY.md](SECURITY.md) instead.

## Credit

Reports and ideas count as much as code. Anyone who sends a useful bug report, idea, test, document or change can be thanked in the README's Contributors table, which follows the
[All Contributors](https://github.com/all-contributors/all-contributors) specification. Reviews have their own credit, points and medals on the website, so a review alone doesn't put you in the table. Being listed gives no access to the repository. Would you rather not be listed, or under another name? Say so in your issue or pull request, at any time.

The maintainer decides who is added, and for what. The list is `.all-contributorsrc`. Don't edit the table by hand: with Node 22.22 or later, run this and send both files in a pull request.

```bash
npx @all-contributors/cli@7.2.2 add THEIR-GITHUB-NAME bug,ideas
```

The [emoji key](https://allcontributors.org/en/project/specification/emoji-key) has the words to use.

## The site

`site/` holds privacydatamap.org. See [site/README.md](site/README.md). It deploys from `main` automatically.

## Code

- The integration must make **no network calls**, apart from three existing opt-in ones, all off by default: live medal updates in `live_medals.py`, reading the user's own DNS server on the local network in `dns_source.py` and [sharing](docs/SHARING.md) in `sharing.py`. Pull requests that open any other connection, or make any of them send more, reach further or run without the user turning it on, are declined.
- It must stay **read-only** and must not store entity states, locations or history.
- Keep Home Assistant internal APIs behind the adapter module so release changes are fixed in one place.
- Update the docs (`README.md` for the short version, `docs/GUIDE.md` for the detail, `docs/DESIGN.md`, `docs/DECISIONS.md`) in the same pull request as the change.

## Development

```bash
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q
python scripts/build_kb.py --check   # knowledge-base bundle is current
python scripts/build_endpoints.py --check   # DNS hostname bundle is current
python scripts/review_file.py check  # review files are in order
python site/build.py                 # site builds
node --test site/test/*.test.mjs     # Worker tests
```

Changes to `dns_source.py` must also pass against a real AdGuard Home and Pi-hole. On a throwaway Linux machine, as root:

```bash
sh scripts/dns_lab.sh /tmp/dns-lab && . /tmp/dns-lab/env
pytest -q tests/test_dns_real_servers.py
```

Changes to `automation_scan.py` should also be tried on real blueprints that other people wrote. It downloads them, reads them, and fails if one is slow or can't be read. The Release workflow does the same:

```bash
python scripts/try_blueprints.py /tmp/blueprints
```

Found one that is slow? Add its repository to `scripts/blueprint_repos.txt`. Don't copy the blueprint here: it is someone else's work.

The tests run on the Home Assistant version that `requirements_test.txt` names, with Home Assistant's own test package, `pytest-homeassistant`. Changes that touch Home Assistant internals (`adapters.py`) should also be checked on a running instance of the newest release: `scripts/demo_home.py` prepares one with an invented home.
