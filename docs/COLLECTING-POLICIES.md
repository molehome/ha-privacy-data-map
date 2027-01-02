# Collecting policies: what it takes, and how to make it repeatable

Started 1 January 2027, at the maintainer's request. So far a person and an AI have worked out each problem as it came up. This page writes down
every one, so that a program can do the same work later. **Met a new one? Add it here in the same push.**

Related: how to read and answer is in [READING-POLICIES.md](READING-POLICIES.md), what earns Bronze in [AI-REVIEW.md](AI-REVIEW.md), what differs by country in
[POLICIES-BY-COUNTRY.md](POLICIES-BY-COUNTRY.md), and servers in [DNS-ENDPOINTS.md](DNS-ENDPOINTS.md).

## The steps, as they are today

| # | Step | How | Done by |
| --- | --- | --- | --- |
| 1 | Does it need an entry? | The manifest's `iot_class`, then the code: some that say "local" aren't, and the other way round. Exceptions in `kb-iot-overrides.yaml`, no single company in `kb-no-vendor.yaml` | `kb_queue.py`, then judgement |
| 2 | Find the right document | The company's own policy for the service that the integration uses. An app's policy beats a website's | Judgement |
| 3 | Find every version of it | Each region: EU, UK, US, Canada, Australia ([below](#finding-every-version)) | Partly by hand |
| 4 | Is it allowed? | `robots.txt` and the entry's `gaps`, before the page is opened | By hand |
| 5 | Get the whole text | Download it. If that gives no text, open it in a browser | By hand, page by page |
| 6 | Check that it is whole | [Signs that it isn't](#signs-that-a-page-isnt-what-it-seems) | By hand |
| 7 | Read it twice, separately | [AI-REVIEW.md](AI-REVIEW.md) | Two AI sessions, then a third to settle |
| 8 | Say where each answer is | `kb/evidence/`: the section, and the first and last words | `evidence.py` checks |
| 9 | Check it against the page | Every passage is on the page, from that region | `evidence.py check --pages` |
| 10 | Notice when it changes | `python scripts/policy_pages.py check`. Is each passage still there, is the date the same, and what is new? | `policy_pages.py`, for the 163 of 224 pages that can be downloaded |

## Finding every version

A company can split its policy in six ways. All six were found in our entries.

| How | Example | How to find it |
| --- | --- | --- |
| A page for each country | LG, Ring | The country list on the site, and `/uk/`, `/eu/`, `/us/` in the address |
| The country is in the address | Google: `gl=uk`, `gl=us` | Change it, and compare. The language (`hl=`) is separate: keep it the same, or every sentence differs |
| **The same address, by where you are** | Telegram, Sense, Netflix | Open it from each country. Nothing on the page says so. Some send you on (`/privacy/gb`, `/gdpr/`) and send others back |
| One section is swapped | Netflix, Google | Most of the page is the same, so a quick look misses it. Compare all of it |
| An extra page for one country | Google in Australia | Links with "additional" or "residents of" |
| By product | Nest, Xbox | The policy's own list of other notices |

An app's page in the App Store of each country also links to its policy, and that link can differ.

## Getting the text

Tried in this order. Stop at the first that gives the whole text.

| Way | Works for | Watch out |
| --- | --- | --- |
| Download the page | 91 of 109 addresses on 1 January 2027 | Says 200 even when the text isn't there. Count the words |
| A real browser | Text that a script puts there (Garmin, Gardena, Panasonic, myUplink, OpenUV) | Wait for the text, not for the page. Some parts have to be clicked open (Australia's weather bureau) |
| A web reader that answers questions | When neither works | It can leave things out. Ask one question at a time, and record `"read": "web"` |
| The site's published code | Terms that only open inside an app (Smart Meter Texas) | Say so in `gaps` |
| A PDF | Tractive | Needs its own way to get the text |
| A person in that country saves it | Telegram in the EU | Ask for the date and the address too |

**Never:** a browser that a program drives on a site whose `robots.txt` says no, a cache or a mirror, signing in, solving a bot check, or accepting more cookies than needed.
Sites that say no: the German weather service, NINA, RTE, Ecovacs and Tomorrow.io. A person has to read those.

**Keep the words "allow automated readers" in `gaps` for those sites.** The dashboard (`manage/worker/ai.js`) looks for them, and then won't let Claude open that policy. A field of its own would be
safer: change both together.

**From which country?** A program in the cloud usually looks American. So far we can open pages from the US and the UK, but not from the EU, Canada or Australia.

## The list and the change check

Since 1 January 2027. [`kb/_pages.yaml`](../kb/_pages.yaml) has every page that an entry names as its policy: how it can be opened, whether it differs by country, and why not if a program can't.
[`kb/pages.json`](../kb/pages.json) has what each looked like: the number of words, the date on it and a short hash of each sentence. Never the text.

```bash
python scripts/policy_pages.py check              # open them all and say what changed (4 to 5 minutes)
python scripts/policy_pages.py check tado ring    # only these
python scripts/policy_pages.py save tado          # after reading it again: this is how it looks now
python scripts/policy_pages.py list               # is any page missing from the list?
```

- **A changed page says what is new,** so that the reader knows where to look. What is gone it can only count.
- **`save` comes after reading, never instead of it.** It refuses a page that lost a passage we cite.
- **A page that wasn't opened is named, with the reason.** It never counts as unchanged.
- It reads `robots.txt` first, waits two seconds between pages of one site, and says who it is.
- It compares like with like: Telegram's UK page is only checked from the UK.
- A new entry needs its pages in the list, or a test fails.

| How a page opens | Pages | What happens to it now |
| --- | --- | --- |
| `download` | 164 | Checked, each from its own country. Telegram's EU page can't be yet: we have nowhere in the EU to open it from |
| `browser` | 40 | Named. Needs a browser that we can run by itself |
| `pdf` | 10 | Named. Needs its own way to get the text |
| `person` | 10 | Named. A person has to look |

The first run found one at once: Feedparser's page no longer has the sentence that seven of its answers cite.

## Signs that a page isn't what it seems

| Sign | What it was |
| --- | --- |
| Very few words, with status 200 | The text comes from a script, or it is a bot check |
| 403 or 429, but fine in a browser | The site blocks downloads, or wants them slower |
| Many more words in a browser | A cookie window, which can be longer than the policy. Leave it out before comparing |
| Different numbers of words, same passages | Menus and language lists |
| A sentence "missing" that is there | British or American spelling, curly quotes, a list marker, or Chinese, which has no spaces. Compare letters and digits only |
| A sentence "missing" that is on another page | The entry has more than one source. Check each passage on its own page |
| The page stops early | A reader cut it off. Look for the last section and the contact details |
| The date is old, but the text is new | Some don't change the date. Compare the text as well |
| One "sentence" is new on every visit | A long number in Google's help pages. Numbers of seven digits or more are left out |
| `robots.txt` allows the page, but not the address it sends you through | Epic Games. Treated as a page for a person |
| The address moved | Nest's help pages moved to Google Home's. The old link still worked |
| Everything matches, and it is still the wrong policy | It was the right text for another country |

The last one is why passages alone aren't enough: **a check finds what is gone, but not what was added.** Telegram's UK version has an age check that no
passage pointed at. So also compare the headings, the number of words and the date.

## Proving that a saved copy is exact

Two readings need the whole text, saved. A page that only shows in another country can't be downloaded here. On 1 January this worked for Telegram's and Netflix's UK versions:

1. In the browser there, make a hash of each section, with letters and digits only.
2. Here, do the same with the version we can download. Most sections match.
3. Copy over only the sections that differ, and compare the hash of the whole.

**A PDF that a person sent** (Telegram in the EU, 2 January 2027):

1. The address and the date are printed on each page. Look for notes or edits in the file.
2. Get the text, and take out the address and page number that the browser adds to each page.
3. Compare it word for word with a version we can download. Every difference should be a real one, such as a new section. Look at those pages as pictures too.
4. Both readers get that text. Never put the PDF or its text in this repository: it belongs to the company.

In `kb/_pages.yaml` such a page is `download` with `from: EU`, so the change check names it and doesn't open it from elsewhere. **Don't mark it `person`:** the dashboard would then refuse every page of that site.

## How the countries were compared on 1 January 2027

1. List every entry with one policy for everyone, with its addresses and passages.
2. Download each page in the US. Keep letters and digits only, and look for each passage.
3. Do the same from the UK in a browser. Wait a second and try again if something is missing. Leave out scripts and cookie windows.
4. Compare: passages missing on one side, the number of words, and the address it ended at.
5. Look at each difference by eye. Of the 11 pages with something missing in the UK, three were a different policy: Telegram, Sense and Netflix. The others were spelling, Chinese text, an empty page or a passage from another page.
6. For those, read all of it, and not only the part that differs.
7. **Where the address names a country, change it and compare as well.** Steps 1 to 5 missed Google, because both sides asked for the UK page.

## What a repeatable version needs

**1, 3 and half of 2 are built** (1 January 2027, agreed by the maintainer). Ask him before building the rest.

1. **Done. A list of addresses, with facts a program can use:** the way that works, whether it differs by country, and where it was opened from.
2. **Half done: downloads only. One program that gets a page,** tries the ways above in order, and says which one worked. It must refuse the sites that say no by itself.
3. **Done. A fingerprint of each page, not its text:** the policy belongs to the company. The headings, the number of words, the date, and a hash of each sentence are enough to see what changed.
4. **Somewhere to open pages from in each region.** Options: a browser service with a choice of country, or volunteers who run the check at home. What does it cost, is it allowed by the sites, and what does it say about the volunteer?
5. **A run every two weeks** that compares fingerprints and makes a task for what really changed: "read again", "new version for a region", or "can't be opened any more".
6. **Two separate AI readings started by the program,** with the comparison, so that Bronze doesn't depend on a chat. It fits the [management dashboard](MANAGE.md), which has the queue.
7. **Tests on saved invented pages:** one for each sign in the table above.

**Next, when he says go:** a browser for the 40 pages of 2, then 5 and 6. Number 4 costs money or needs volunteers, so decide it last.
