# Contributing

Thanks for helping. Two kinds of contribution are most useful.

## Knowledge-base entries

See [kb/README.md](kb/README.md). Every claim needs a link to the vendor's own published source and a check date.

## Code

- The integration must make **no network calls**. Pull requests that open a connection are declined.
- It must stay **read-only** and must not store entity states, locations or history.
- Keep Home Assistant internal APIs behind the adapter module so release changes are fixed in one place.
- Update the docs (`README.md`, `docs/DESIGN.md`, `docs/DECISIONS.md`) in the same pull request as the change.

## Development

```bash
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q
```

The test harness currently pins Home Assistant 2026.10. Changes that touch Home Assistant internals (`adapters.py`) should also be checked on a running instance of the newest release.
