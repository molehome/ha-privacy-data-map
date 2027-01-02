# Privacy notice: proposed text for Claude in the dashboard

**Agreed by the maintainer and published on 2 January 2027**, in `site/src/privacy.html`, with our own entry (`kb/privacy_data_map.yaml`). That page is the real text. This one keeps why it says what it says, and its sources.

## What changes, in short

| | Now | With Claude in the dashboard |
| --- | --- | --- |
| What AI reads | Reviews that disagree or have a comment | Also reviews that were held back, review files before they are merged, and requests and policy links |
| How | The maintainer's own Claude account | Anthropic's API, under its commercial terms |
| Anthropic's role | Responsible by itself, under its privacy policy | Our processor, under its data processing addendum |
| How long Anthropic keeps it | Until he deletes the session, then up to 30 days | 30 days |
| Training | Switched off in the account | Ruled out in the terms |

## One choice: where Claude processes it

Anthropic stores what it gets in the US either way. It can *process* it only in the US, which costs 10% more, or in the US, Europe, Asia and Australia. There is no EU-only choice.
**The maintainer chose the second, on 2 January 2027.** Changing that later means a setting in the Claude Console, 10% on the prices in `manage/worker/ai.js`, and the notice and our entry.

## Where the facts come from

Read on 1 January 2027, and again on 2 January before publishing: nothing had changed.

- [Commercial terms](https://www.anthropic.com/legal/commercial-terms), 17 June 2025: who the contract is with, and no training.
- [Data processing addendum](https://www.anthropic.com/legal/data-processing-addendum), 24 February 2025: processor, Standard Contractual Clauses, UK Addendum.
- [How long data is kept](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-api-data), and [where](https://privacy.claude.com/en/articles/7996890-where-is-my-data-stored).
- [Choosing where it is processed](https://platform.claude.com/docs/en/manage-claude/data-residency): only "US" or "anywhere". Storage is in the US.
