# Knowledge base

One YAML file per Home Assistant integration domain (`kb/<domain>.yaml`), describing what the vendor says happens to data sent to its service. It is bundled into each release; the integration never fetches it.

## Rules

- **Every claim has a source**: a link to the vendor's own published policy or documentation, and the date it was checked.
- **Quote or closely paraphrase.** No ratings, no opinions.
- **Unknown beats a guess.** Leave a field out rather than infer it.
- Entries older than 12 months are shown as "check overdue".
- AI-drafted entries are welcome but need a named human reviewer before merge.

## Adding an entry

1. Copy [`_template.yaml`](_template.yaml) to `kb/<domain>.yaml`.
2. Fill in only what the vendor publishes, with a source for each claim.
3. Open a pull request. CI checks it against [`schema.json`](schema.json).

## Licence

The contents of `kb/` are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
