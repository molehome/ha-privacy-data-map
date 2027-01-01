# Privacy notice: proposed text for Claude in the dashboard

**A draft of 1 January 2027. Not agreed, and not on the website.** The maintainer approves it first. Then it goes into `site/src/privacy.html`, our own entry (`kb/privacy_data_map.yaml`) is changed
with it, and only after that is Claude turned on ([MANAGE.md](MANAGE.md#launch), step 11).

## What changes, in short

| | Now | With Claude in the dashboard |
| --- | --- | --- |
| What AI reads | Reviews that disagree or have a comment | Also reviews that were held back, review files before they are merged, and requests and policy links |
| How | The maintainer's own Claude account | Anthropic's API, under its commercial terms |
| Anthropic's role | Responsible by itself, under its privacy policy | Our processor, under its data processing addendum |
| How long Anthropic keeps it | Until he deletes the session, then up to 30 days | 30 days |
| Training | Switched off in the account | Ruled out in the terms |

## One choice first

Anthropic stores what it gets in the US either way. It can also *process* it only in the US, which costs 10% more, or in several countries in the US, Europe, Asia and Australia.
**The text below says "only in the US"**, because that is easier to explain and to check. It needs a setting in the Claude Console, and the prices in `manage/worker/ai.js` have to go up by 10%.

## Who reads what you send: one more point

> - An AI assistant (Claude, by Anthropic) prepares advice for them on everything that waits for a decision. More about AI.
> - That advice is deleted when the matter is decided. An analysis of a review is deleted when your point is settled.

## AI: replaces the first three points

> - **What AI reads.** Claude, an AI assistant by Anthropic, prepares advice for the person who decides. It reads what waits for a decision: a review that disagrees, has a comment or was held back (your answers, comment, pasted
>   text and what you said about the servers, and why it was held), a review file you send on GitHub, and a request or a policy link. It compares them with the policy and our entry. A review that agrees, has no comment and wasn't
>   held back isn't sent to it. Nor is anything from Home Assistant.
> - **What it never gets from us:** your email address, your network address or any fingerprint. Before it reads a review file, our software takes out your GitHub username. What you write in the file yourself stays, so leave out your name if
>   you don't want Claude to read it.
> - **Training.** We don't use anything you send to train AI models. Anthropic's commercial terms say that it may not do that either.

The points "A person decides" and "If you'd rather AI didn't read it" stay. To the second, add:

> A review can be held back even if it agrees and has no comment, and Claude then reads your answers.

## Who processes it, and where: the row for Anthropic

> **Anthropic, our processor.** Claude, for what is described under AI.
>
> It processes this only in the US, and stores it there. Our contract is with Anthropic Ireland, Limited. Its data processing addendum protects transfers with the EU's Standard Contractual Clauses and the UK Addendum to
> them. It deletes what it got and what it answered within 30 days. If its safety checks flag something as a breach of its usage policy, it can keep that for up to 2 years, and its safety scores for up to 7. It also keeps what the law requires.

**Until the daily task is paused** (step 9), reviews that disagree or have a comment also go through the maintainer's own Claude account, as today. Until then, keep the present text about that below the new one, starting with "Until we have
finished moving to the above,". Take it out when the task is paused.

## For people invited to the team: one more row

> | What | Why | How long |
> | --- | --- | --- |
> | The reason you typed, if you press "Generate me an explanation" | Claude writes the message to the sender from it. Your name isn't sent | Anthropic deletes it within 30 days, as above |
> | That you asked Claude for a text, and for which piece of work | So that every decision can be traced | For good, with the history |

## Our own entry

These statements have to change in the same push: `ai_processing`, `ai_companies`, `ai_training`, `recipients`, `regions`, `transfers`, and "Anthropic's copy" under `retention`. Anthropic joins `controllers` as a processor.
People's reviews of our entry stop counting with the change.

## Where the facts come from

Read on 1 January 2027. Read them again on the day it is published.

- [Commercial terms](https://www.anthropic.com/legal/commercial-terms), 17 June 2025: who the contract is with, and no training.
- [Data processing addendum](https://www.anthropic.com/legal/data-processing-addendum), 24 February 2025: processor, Standard Contractual Clauses, UK Addendum.
- [How long data is kept](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-api-data), and [where](https://privacy.claude.com/en/articles/7996890-where-is-my-data-stored).
- [Choosing where it is processed](https://platform.claude.com/docs/en/manage-claude/data-residency): only "US" or "anywhere". Storage is in the US.
