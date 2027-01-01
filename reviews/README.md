# Reviews by pull request

Read a company's privacy policy, check our answers against it, and send what you found as one small file. It counts
double: 2 points towards the entry's [medal](https://privacydatamap.org/reviews/).

No GitHub account, or no wish to be named? [Review on the website](https://privacydatamap.org/kb/) instead.

## Before you start

- **Your GitHub name stays public for good.** It is in the file, the pull request and this repository's history, and so are your
  answers and notes. Deleting the file later withdraws the review, but the history keeps it. Your commits also carry the name and
  email address git is set up with: GitHub can give you a
  [private address](https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-personal-account-on-github/managing-email-preferences/setting-your-commit-email-address).
- Your account has to be at least 30 days old.
- You can't review an entry or a policy that you wrote.
- An AI can read for you. **It can't decide for you.** You confirm or correct every answer yourself.

## With Claude Code, Codex or another AI tool

1. Fork this repository, clone your fork and open it in the tool.
2. Say which policy, for example: **"Review ring for the UK."**
3. It reads the integration's code and shows you what personal data it can send, and where. Then it reads the policy, shows you each answer with the passage behind it, and asks you about each one.
4. It writes the file, checks it, and asks before it opens the pull request.

What it follows is in [PROMPT.md](PROMPT.md). If your tool doesn't find that by itself, say "Follow reviews/PROMPT.md".

## By hand

You need Python 3.13 or later, and `pip install pyyaml jsonschema tldextract`.

```bash
python scripts/review_file.py show ring gb                          # the questions, our answers, the servers
python scripts/review_file.py code ring                             # servers in the newest code that we don't list
python scripts/review_file.py new ring gb --login your-name --write # an empty review file
python scripts/review_file.py check reviews/ring/gb/your-name.yaml  # after filling it in
```

`ring` is the integration's short name in Home Assistant, shown under its name on the website.

**Check the date first.** Some companies show a different policy in each country, at the same address. `show` prints the title and date of the one we
read. If yours isn't that one, [tell us](https://github.com/molehome/ha-privacy-data-map/issues/new) before you review it.

Read the whole policy first: [how to read one](../docs/READING-POLICIES.md). Then open a pull request with only your review files, 10 at most.

## The file

`reviews/<integration>/<region>/<your GitHub name>.yaml`, all in lower case. The region is `main` for the entry's main policy, or `eu`, `gb`,
`us`, `ca` or `au` where the entry has a separate one. The form is in [schema.json](schema.json).

```yaml
entry_version: 0123456789abcdef    # filled in for you: the version of our answers
servers_version: 0123456789abcdef  # filled in for you: the version of the list of servers
region: gb
reviewer: your-name
reviewed: '2026-12-30'
tool: by hand                      # or claude-code, codex, ...
confirmed_by_person: true          # you confirmed every answer yourself
not_author: true                   # you wrote neither the entry nor the policy
answers:
  recipients:
    verdict: differs
    note: It also names an analytics company.
    location: {section: Sharing, from: We share usage data, to: with our partners}
  regions:
    verdict: matches
servers:
  verdict: fits
```

| Answer | When |
| --- | --- |
| `matches` | The policy says what we say. If we say "Not stated": you read all of it and it doesn't say |
| `differs` | The policy says something else, or more that matters |
| `not_found` | You read all of it and can't find what we say |

`note` is up to 1,000 characters, and 5,000 for all notes together, counting each answer's name with its note. `location` is optional: the heading, and the first and last few words of
the passage, 8 words at most each. Don't paste more of the policy than that: the text belongs to the company.

### Question 22: do the servers in the code fit what the policy says?

We list the servers each integration's code connects to, with the file and line. Compare them with the answers on where data is kept and how it
is protected abroad, and choose `fits`, `doesnt_fit` or `cant_tell`. Be careful:

- An address shows where a connection goes. It doesn't show where data is stored.
- A server may be there for customers in other regions.
- A server in the EU doesn't prove that data stays there.

`doesnt_fit` is not a dispute. The maintainer looks at it before the review counts, and the website never shows it. It is still in your file,
which anyone can read.

## What happens next

1. An automatic check comments on the pull request within a few minutes. It checks the file, your account and, if it can read the page, the passages.
2. A person reads the review and merges it.
3. The review goes to privacydatamap.org, and the result is posted on the pull request. If something differs, the entry shows
   **Disputed** until it is settled ([how](../docs/DISPUTES.md)).

**When our answers change**, your review stays as it was and stops counting. Change your file to the new version to review it again.

**To withdraw a review**, delete its file with a pull request. **To have your name removed**, see the
[privacy notice](https://privacydatamap.org/privacy/#github-reviews).
