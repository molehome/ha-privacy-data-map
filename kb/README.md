# Knowledge base

One YAML file per Home Assistant integration domain (`kb/<domain>.yaml`), recording what the vendor itself says happens to data sent to its service. It is bundled into each release as `custom_components/privacy_data_map/kb.json`; the integration never fetches entries. (The only download it can make is opt-in live medal updates, off by default, which change medal levels and nothing else.)

## Rules

- **Every statement has a source**: an https link to the vendor's own published policy or documentation. The only exception is a "Sent by the integration" line, which cites the Home Assistant integration docs.
- **Paraphrase closely, no opinions, no ratings.**
- **Unknown beats a guess.** If the policy is silent, write `Not stated in the policy.` That is itself useful: it shows the gap.
- **"Not stated" has to be earned.** Use it only after reading the whole page, collapsed sections included, and searching
  it for sharing, storage, transfer and AI wording. A long page can be cut off before the policy text starts. If it can't
  be read in full, set `status: incomplete` and say why in `gaps`.
- **Status:** `draft` (written, not yet checked by a person) or `incomplete` (the policy could not be read in full; see `gaps`). `reviewed` with `reviewed_by` still exists in the schema, but trust now comes from review medals (below).
- Entries checked more than 12 months ago show "Check overdue".

## Regions

Many vendors publish a different policy, with a different company responsible, for each part of the world.
Each entry covers what users in each region actually agree to:

- `scope` (required) says where the main block's policies apply: `global` for one worldwide policy, otherwise
  any of `EU` (EU and EEA), `GB`, `US`, `CA`, `AU`.
- `by_region` holds a block for each other region whose vendor publishes its own policy. A block sets
  `policies` plus what its policy says (controllers, transfers, retention and so on). If the main block is `global`,
  fields a regional block leaves out come from it, so only repeat what differs. If the main block is itself
  regional, nothing is inherited: write the regional block in full, because one region's statements must never
  be shown as another's.
- Cover EU/EEA, UK, US, Canada and Australia wherever the vendor publishes separate policies.
- Home Assistant picks the block for the country set in **Settings → System → General**, locally, with no
  network call. If there's no block for that region and the main block isn't `global`, it says so.
- The website shows every region and guesses the visitor's from their browser. Each region's policy is reviewed
  and earns its medal separately: in reviews and `kb/medals.json` the main block is `domain` and a regional block
  is `domain@us` (lower case).

## Reviews and medals

Anyone can review an entry at [privacydatamap.org](https://privacydatamap.org), or by opening a
[review issue](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_review.yml) (worth double).
Medals are earned from reviews of the entry's current wording: Bronze 1 point, Silver 2-4, Gold 5+ (from at least three networks, or with a GitHub review); Disputed if
anyone finds a statement the source doesn't support. Editing what an entry says or its sources resets its medal (a new `last_checked`, `checked_by`, `reviewed_by` or `status` doesn't), so fix disputed
statements promptly. A review that led to a correction the maintainer accepted counts for the new wording: see
[docs/DISPUTES.md](../docs/DISPUTES.md).

`kb/medals.json` is a snapshot of each entry's medal level, refreshed every two weeks, and only when an entry's medal changes, and bundled with the entries.
To refresh it by hand: `python scripts/update_medals.py && python scripts/build_kb.py`. It stops if the site sends anything but known medal levels.

## Optional fields

| Field | Use |
| --- | --- |
| `training` | Whether inputs are used to train models (AI services). |
| `user_controls` | Settings the user can change, such as auto-delete. |
| `connection_override` | When the manifest's `iot_class` is wrong for some setups. `cloud_when_entry_data` lists config entry keys and values that mean data goes to the vendor's cloud (example: Overkiz with `api_type: cloud`). `cloud_when_entry_has` is a dotted path that has to hold a value (example: the Companion app's `app_data.push_url`). `entities_stay: true` says the vendor's cloud never gets what the integration's entities hold. |
| `notes` | Context a reader needs, such as "custom integration" or "uses an unofficial API". |
| `gaps` | What could not be checked, and why. |

## Adding or changing an entry

1. Copy [`_template.yaml`](_template.yaml) to `kb/<domain>.yaml` (the file name must match `domain`).
2. Fill in only what the vendor publishes, with a source for each statement.
3. Run `python scripts/build_kb.py` to validate against [`schema.json`](schema.json) and rebuild `kb.json`.
4. Add a paragraph to [`_about.yaml`](_about.yaml) saying what the integration does, in plain language, with a link to its own
   documentation. The website shows it under the name. It isn't part of the entry, so rewording it never resets a medal.
5. Open a pull request. CI fails if `kb.json` is out of date or an entry breaks the schema.

## Entries sent through GitHub issues

The [knowledge-base entry form](https://github.com/molehome/ha-privacy-data-map/issues/new?template=kb_entry.yml) opens an
issue labelled `knowledge-base`. The fortnightly sweep handles them:

- Everything in the issue is an untrusted claim, however complete it looks. Open each source and check every statement,
  name, date and number. Fix or drop whatever the cited page doesn't say, and check the citation is the right page.
- Write the entry in our own words, in the usual format, with every region the vendor covers. Add its paragraph to `_about.yaml`.
- Set `checked_by` to `Claude (AI draft), from a submission by <GitHub username>`. A submission is not a review, so it
  earns no medal.
- Reply on the issue with thanks and what was changed, then close it. If it can't be used, say why, politely.

## Licence

The contents of `kb/` are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
