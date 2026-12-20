# Contributing

Thanks for helping. Two kinds of contribution are most useful.

## Knowledge-base entries

See [kb/README.md](kb/README.md). Every claim needs a link to the vendor's own published source and a check date.

## Code

- The integration must make **no network calls**. Pull requests that open a connection are declined.
- It must stay **read-only** and must not store entity states, locations or history.
- Keep Home Assistant internal APIs behind the adapter module so release changes are fixed in one place.
- Update the docs (`README.md`, `docs/DESIGN.md`, `docs/DECISIONS.md`) in the same pull request as the change.
