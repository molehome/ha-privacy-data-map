# The management dashboard

**Built on 30 December 2026 for 0.3.0, deployed on 31 December, and LIVE SINCE 2 JANUARY 2027, WITH PUBLISHING AND CLAUDE ON.** What is left is in [Launch](#launch): the "Close on GitHub" test, the old page's buttons, and the first editor.
The fortnightly sweep is still a scheduled Claude task.

`manage.privacydatamap.org` is where a small team runs Privacy Data Map: disputes, comments, held reviews, pull requests, new entries.
It replaces the PDM Management page and, step by step, the scheduled Claude tasks.

## How it works

```
website (a review)  ─┐                                     ┌─> approved ─> GitHub workflow ─> kb/ ─> website
GitHub (issue, PR)  ─┼─> queue ─> Claude prepares (if on) ─┤
nightly check       ─┘          └─> a person decides ──────┘─> settled here (reject, dismiss, held)
```

| Part | Where |
| --- | --- |
| Worker: routes and the one place that checks origin, session and role | `manage/worker/index.js` |
| Who may do what, conflicts, our own policy | `manage/worker/roles.js` |
| Invitations, passkeys, sessions | `manage/worker/auth.js`, with `@simplewebauthn/server` 14.2.1 |
| Authenticator app and emailed codes | `manage/worker/codes.js`, `manage/worker/totp.js` |
| The queue, claims, leases, tries | `manage/worker/queue.js` |
| Decisions, two-person rule, undo, overruling | `manage/worker/decide.js` |
| GitHub's messages | `manage/worker/github.js` |
| Claude, its limit, reading pages | `manage/worker/ai.js`, `manage/prompts/`, [READING-POLICIES.md](READING-POLICIES.md) |
| Rules for an analysis or a new entry, whoever wrote it | `manage/worker/check.js`; again before publishing: `scripts/disputes.py`, `scripts/build_kb.py` |
| Publishing | `manage/worker/publish.js`, `.github/workflows/publish-decisions.yml`, `.github/scripts/publish_decisions.py` |
| Tables, in the site's EU database | `manage/schema.sql` |
| The site's side, off | `site/worker/manage-hook.js` |
| Pages and design | `manage/worker/pages.js`, `manage/src/` |

Items go `new → preparing → needs_decision → approved → publishing → done`. A person can decide in any of the first three, so nothing ever waits
for Claude. A machine that stops half-way loses its lease; after three tries the item is with a person.

Analyses and accepted wording stay in `dispute_analysis`, exactly as the old page and the daily task keep them. That is what makes moving
and going back safe. **But never let both publish:** see step 9.

### Roles

| | Helper | Editor | Owner |
| --- | --- | --- | --- |
| See the queue, claim, add notes, recommend with wording | Yes | Yes | Yes |
| Settle disputes, comments, held reviews, new entries | No | Yes | Yes |
| Approve first pull requests, trust reviewers with a good record | No | Yes | Yes |
| Say that servers don't fit a policy | No | Two different people | Two different people |
| Disputes about our own policy | No | Yes | Only while there is no editor |
| Overrule the owner on our own policy | No | Yes | No |
| Homes sharing | No | No | Yes |
| Team, settings | No | No | Yes |

- **An editor** counts once they have joined, not when invited.
- **Overruling:** the owner's published reason stays, the editor's is published beside it, and the statements go back in the queue.
- **Bug and security reports never come here.** Only issues labelled `knowledge-base` do, and none that also has a label with "bug", "security" or "vulnerab" in it.
- Every decision is kept with person, time and reason. The database refuses to change or delete one.

### Nobody decides on their own review

The site stores a keyed fingerprint with each review: of `email:<address, normalised>` or `github:<account number>`. When someone is invited, the
same fingerprint is made of their address. On "You", people add other addresses and their GitHub account the same
way. The address or name itself is kept too, encrypted with `TOTP_KEY` and bound to that person, so that "You" can list them. Only that person sees them. The queue compares fingerprints, in the page and again inside the database change.

- The fingerprints are made by the site's Worker, which alone has the secret (`PEPPER`). This Worker asks it over a private binding.
- They are deleted when the person is removed.
- **What it can't see:** a review sent from an address the person never told us about. It rests on their word, like "I didn't write this entry".

Companies people work for are compared with the entry's companies, name and domain. People can add one for themselves. Only the owner can take one off.
Only the owner and that person see it.

### Reviews accepted on GitHub

"Needs you" lists reviews from GitHub that count, with their medal and a link (`manage/worker/accepted.js`). There is nothing to decide, so they aren't in the queue or its number.

- **Seen** takes one off the list. So does closing its issue on GitHub. If the sender changes the review, it is back.
- **Close on GitHub** thanks them and closes the issue as completed, at the next run of `publish-decisions.yml`. The button is there only if that job asked for work in the last six hours, so **it appears by itself after step 9**.
- What was done is in the history, under the review's id. No table of its own.
- An issue doesn't say here who sent it, because the database doesn't hold the name. The link does.

### Claude's guidance, on everything

**Asked for by the maintainer and built on 1 January 2027. It starts when Claude is turned on** (step 11). He, or another manager, decides from experience and from what is on the page, so every item gets it without anyone asking: `guideOne()` in `manage/worker/ai.js`, `manage/prompts/guidance.md`.

- **What it says:** what has to be decided, what Claude would choose and how sure it is, the best case for and against, and what wasn't checked. Nothing is chosen in advance.
- **When:** every ten minutes, for items that have none. Disputes, comments and new entries are analysed or drafted first, and the guidance builds on that. Someone's claim doesn't stop it.
- **A policy that can't be opened is no reason to say nothing.** Then the guidance says so, under "Not checked". [Some pages are never opened](#pages-that-claude-may-open).
- **Pull requests:** it reads the review files, with the sender's GitHub name taken out. Nothing in them is run.
- **Kept** in the item's `result`, until it is decided. If the entry changes, it is written again. After three failed tries, it tries again the next night.
- It costs money for each item, under the same monthly limit.

### Pages that Claude may open

The rules are in [COLLECTING-POLICIES.md](COLLECTING-POLICIES.md). The dashboard keeps to them by itself since 1 January 2027:

- **A page marked `person` in `kb/_pages.yaml` is never opened**, nor anything else on that site. The same goes for a company whose entry says in `gaps` that it doesn't "allow automated readers".
- **`robots.txt` is read first**, at every address on the way. If it can't be read, the page isn't opened.
- **A page that gets published is added to the list** (`list_page()` in `publish_decisions.py`), as not compared between countries. A PDF, or a page on a site marked `person`, is marked as such. After that, somebody runs `policy_pages.py save`, or the check says "never saved".

### Links for an entry that exists

**Changed on 1 January 2027.** The first five items in the queue were finished work: links from 29 December that the entries of 30 December were made from.

- **A link that the entry cites already isn't work**, in any region's policy. The nightly check leaves it out, and settles it if it is in the queue.
- **Any other link** shows our statements in boxes, for the region you choose. Only what you change is published (`editFrom()` in `decide.js`, `correct_from_page()` in `publish_decisions.py`).
- **Each change says where it comes from:** the page, and the first words of the passage.
- **A page that is new to the entry** is added to its policies, and that policy gives up Bronze until it has been read twice. With a page we cite already, Bronze stays, as after an accepted dispute.
- **Disputes have the same boxes** for where a correction is on the page, since later that day. They are filled in from Claude's analysis if its words are on the page we cite. They are needed only when we said nothing about it until now.
- Rewriting a whole entry was considered and left out: it would drop other regions, `gaps` and evidence.

### A reason or a note from Claude

**Built on 1 January 2027, greyed out until Claude is on** (step 11). "Generate me a reason" and "Generate me a note for the team" stand under the two boxes of every item (`suggest()` in `manage/worker/ai.js`, `manage/prompts/suggest.md`).

- They fill the box. Nothing is saved or decided until the person presses the button that was always there. What someone typed stays.
- A reason says which decision it is for. Claude picks the one the policy supports best, from those this person can take.
- Claude gets the guidance, and the analysis or draft if there is one. Otherwise it reads the policy, as for an analysis. It gets no names, addresses, fingerprints or team notes.
- Without guidance to build on, greyed out too: no link to a policy, and sites that the entry says don't allow automated readers.
- Every press costs money, under the same monthly limit, and is in the item's history.
- Reasons about our own policy can be published, so read those twice.

### When a button says no

**Asked for by the maintainer on 2 January 2027**, after Accept without a reason led to a page that only said "That didn't work".

- **What a form can't do is said on the page the person is on**, beside the box or button it is about. What they typed stays.
- `manage/src/manage.js` sends every form with the header `x-in-place`. The Worker then answers in JSON: `next` (where to go) or `error`. `new Refused(text, status, { field, reload })` can name the box, or offer "Show the latest".
- It also covers being signed out in the meantime, and getting no answer at all.
- **Every decision needs "Your reason"**, a yes too. The line under the box says so, and turns red in place, so that **no button moves** (maintainer, the same day). Reject asks once more in a window on top of the page.
- Without the script, forms still work, and a refusal is a page of its own.
- A new form needs nothing extra. A test sends every form route and checks that the answer can be shown in place.

### What the sender is told on GitHub

**Asked for by the maintainer on 1 January 2027.** For something that came from GitHub, a coloured box under the buttons says what each of them posts there, and what closes. It changes as you type. "Your reason" is for the team and is never posted, except with Reject on a dispute about our own policy.

- **Nobody gets a no without a reason** (maintainer: "blind rejection is never good"). Rejecting needs "Message to the sender". It is posted after "Here is why:", between a thank-you and how to try again.
- **"Generate me an explanation"** writes it, from your own reason if you typed one, and from the policy. Like the other two buttons, it waits for Claude.
- **With a yes**, a few words are optional and come after the thank-you. "Generate me a thank-you" writes them, without your own reason.
- **An approved pull request is thanked too** (2 January 2027), once, and only if it could be merged. `review-merged.yml` posts a second comment after the merge, which says whether the review counts.
- What the trusted-reviewer setting approves by itself gets no thank-you, because that says a person has read it.
- **How to try again is the form on the website.** GitHub doesn't let someone reopen an issue that we closed, and `site/worker/index.js` refuses a second GitHub review of the same version after a rejection.
- The words are in `STANDARD`, in `publish.js` and in `publish_decisions.py`. A test compares the two. Which button posts what is `told()` in `publish.js`: change it together with `decide()`.

**Who still hears nothing:** people who reviewed by email, because we don't keep the address, and people whose review file is rejected after it was merged. The page says so. For the second, we could comment on their pull request: not built (1 January 2027).

### Before a pull request is approved

Since 2 January 2027 the page says what stands in the way, before anyone presses Approve: files that aren't the sender's own, and every check that failed, waits or never ran (`checksOf()` and `inTheWay()` in `github.js`). Claude gets the same list, so that a generated reason is about this pull request and not "approve if".
`publish_decisions.py` has the last word. It also wants the review check itself to have passed: GitHub leaves out a check that never started.

**The review check was blocked by GitHub until 2 January 2027, and works now.** Since December 2026 GitHub stops `pull_request_target` in public repositories unless a policy allows it, so `review-pr.yml` didn't run on the first two real pull requests. The maintainer chose to allow it on 2 January 2027: Settings → Actions → Policies, for that one file and that one event.
It is safe because the workflow runs only main's own code and treats the pull request as text. **One such policy lifts GitHub's block for the whole repository**, by one developer's tests, so a test fails if any other workflow uses `pull_request_target`.

### Proposals

**Asked for by the maintainer on 2 January 2027.** A pull request that changes `reviews/` or `kb/` and anything other than reviews and entries, such as the instructions for reviewers, proposes a change to the project. Nobody approves that here.

- **It is given to the owner**, and that doesn't run out after a day like a claim. He can pass it on.
- **It links to GitHub**, where he answers, merges or closes it. Closed or merged there, it leaves the list. "It's dealt with" takes it off sooner, and changes nothing on GitHub.
- **Claude says what it would change, for and against, and suggests a reply** to copy (`manage/prompts/proposal.md`). It reads the title, the description and the changed lines, without the sender's GitHub name. Nothing is posted.
- In the database its kind stays `first_pr`, with `proposal` in the payload: the live table only allows the kinds it was made with. `kindFor()` tells them apart. `sortProposals()` sorts out those that came in before, every ten minutes.
- Pull requests that touch neither folder still don't get in, as before.

### Trusting a reviewer

We know only their public GitHub name and what they have sent. So trust is offered on Reviewers, never on a pull request, and only after three accepted reviews with none
turned down. An open dispute doesn't count yet. If something of theirs is turned down later, we look at everything of theirs again.

Trust never makes a review count for more, and has nothing to do with medals. It puts "trusted reviewer" on their pull requests. With Health → "Trusted reviewers' files" on
(it is off), their own review files are approved without waiting for a person, once every check has passed.

## Signing in

**There are no passwords, and two factors are mandatory for everyone, the owner too.** There are two ways in, and each is two factors by itself:

| Way in | First factor | Second factor |
| --- | --- | --- |
| **Passkey** (recommended) | Something you have: your device, or a password manager such as 1Password | Your fingerprint, face or PIN. A passkey made or used without it is refused |
| **Authenticator app** | An eight-digit code we email you: one browser, ten minutes, one use | The six digits from an app, such as 1Password. Each works once |

- This isn't a setting. The server looks at every request, not only when you sign in: someone with neither a passkey nor an app gets nothing, whatever cookie they have.
- A passkey is safer, because a fake website can't use it. Codes can be typed into a fake website. That is why the passkey comes first on every page.
- Keep two ways in. The last one can't be removed. Removing one signs you out everywhere else.
- Changing people, ways in or settings always asks again, whenever you signed in: the passkey, or the app's six digits. That browser then has a second cookie for ten minutes. A copied session cookie isn't enough.
- Sign-in codes go only to the exact address someone was invited with, or one they proved is theirs. `hal+x@` isn't `hal@` here. No two people can share one.
- An address under "Your own reviews" is proven with a code too. Otherwise anyone on the team could type in someone's address and see which reviews are theirs.
- The app's secret is encrypted in the database. The key is the Worker's secret `TOTP_KEY`. Without that secret, this way in is off, addresses can't be proven, and passkeys go on working.
- "You" shows your last sign-ins and wrong codes. They are deleted after 90 days.

If `TOTP_KEY` is lost or changed, every app stops working: people sign in with a passkey, or get a new link.

**A second lock, if you want one:** Cloudflare Access can stand in front of the whole address, so that a stranger never even sees our sign-in page. Two paths must stay
open for machines, `/hooks/github` and `/api/publish/*`; both check a signature themselves. Not set up: it means signing in twice, and keeping the list of people in two places.

## Threats, and what stops them

| Threat | What stops it |
| --- | --- |
| Someone guesses or steals a password | There are none. See [Signing in](#signing-in) |
| Someone reads a member's email | They have one factor. They also need the app's six digits. They can keep an app-only member out by typing wrong ones, so everyone should have a passkey too: after five wrong ones codes stop for an hour, after ten for four hours, then for a day at a time. The person and the owner see the count |
| Someone knows a member's address | The page says the same for every address. They can't lock anyone out: wrong tries count only with the emailed code. They can cause five emails in ten minutes, twenty a day. A browser that someone has signed in with before has its own allowance, so they still get theirs. Only someone who has no passkey and is on a new browser has to wait |
| A code is seen or copied | The emailed one works only in the browser that asked. The app's works once. **A fake website that passes both on at once still works**: only a passkey stops that |
| Someone reads the database | Sessions and invitations are hashes, emailed codes are keyed with a secret that isn't there, app secrets are encrypted, passkeys are only the public part |
| Someone has a copy of a session cookie | They can do what that person can for up to 12 hours, but not change people, ways in or settings. With wrong codes they can stop that person's app from working: a passkey still does. "Sign out other browsers" ends it |
| An editor turns bad | Remove them, or make them a helper: whatever they approved and isn't published yet goes back to the queue. What is being published at that moment can still go out. Check who they trusted on Reviewers |
| A helper claims everything | Five at once, for a day at a time. Editors can take over a helper's claim |
| One enormous decision blocks the rest | A decision has a largest size, and a run takes only what fits |
| An invitation is read by someone else | Works once, for three days; only a hash is stored. Opening the link does nothing, so mail scanners don't use it up. **Whoever uses it first is in**: the owner sees "joined" in the history |
| A copied passkey | A sign count that doesn't go up is refused. Passkeys that sync always say 0, so this can't help there |
| A stolen session | Cookie is `__Host-`, HttpOnly, Secure, SameSite=Strict; an hour unused or 12 hours in all. People, ways in and settings need the passkey or the app again, every time. Removing someone ends theirs at once |
| Another site presses our buttons | Exact `Origin` on every POST, `Sec-Fetch-Site`, SameSite=Strict. A link never changes anything |
| Hostile text in a review, issue or page | Always escaped; CSP allows only our own script and style files, none inline; links only if https |
| A page or review tells Claude what to do | Kept apart from the instructions and marked as information. Claude has no tools. Its answer has to pass the checks: its quotes must be on the page we fetched. A person decides |
| Claude costs too much | The most a question can cost is set aside **before** it is asked, in one database step. A broken-off call counts in full. Off and $0 until the owner changes it |
| Someone makes the server fetch things | Only https pages with public names, checked again at each redirect; size and time limits |
| False or repeated GitHub messages | HMAC signature; a copy is recognised by its body; nothing older than 7 days; an older version never replaces a newer one |
| Something else asks for the decisions, or reports | GitHub's OIDC token, only from `publish-decisions.yml` on `main` |
| A pull request changes after approval | The approved commit is given to GitHub, and only the sender's own review files are allowed |
| The dashboard is taken over | Wrong wording in `kb/`, which is public, in git and can be reverted. **That wording also reaches homes, with the next release**, which the maintainer approves. It could reply on and close issues labelled `knowledge-base` or `kb-review`, and close pull requests that change only `reviews/` and `kb/`: the workflow checks that itself. It can't write to GitHub, touch bugs or security reports, or start a feature release. It would see addresses while someone types them in |
| Publishing starts a feature release | No job in the workflow has `actions: write`. See also step 2 |

**Not solved:** the owner can invite a second account for themselves and be "two people", or make every editor a helper and then decide about our own policy; the history shows both. Someone with Cloudflare access to
the account can read and change everything. The per-connection limits are approximate, by Cloudflare's design.

## Launch

In this order. "You" is the maintainer. Claude does the rest in a session and says when it is your turn. **The website with the fixed questions has to be live first.** 0.2.0 needn't be (maintainer,
30 December): steps 1 to 8 can come before it, with publishing and Claude off. Step 9 waits until both pages have been used side by side for about a week.

| # | Who | What | How you know it worked |
| --- | --- | --- | --- |
| 1 | Claude | Merge this with the branches for the 21 questions and review files, run every check, and show you the result. Read [Not built](#not-built) together | All green |
| 2 | You, then Claude | **Done, 31 December. Feature releases need your approval.** GitHub → repository Settings → Environments → New environment `feature-release` → Required reviewers: yourself → untick "Allow administrators to bypass". Then a second one, `data-release`, with nothing set. Claude changes `release.yml` as in [below](#release-approval) | Actions → Release on a test branch stops and waits for you |
| 3 | You | **Done, 31 December.** Agree to the new text for the privacy notice ([below](#privacy-notice)). Claude publishes it, and checks our own entry against it | It is on the website |
| 4 | Claude, with your yes | **Done, 31 December, 08:08 UTC.** Apply `manage/schema.sql` to the live database. It only adds tables. Take note of the time first: D1 can go back to it (Time Travel, 30 days) | The tables are there and empty |
| 5 | Claude, with your yes | **Done, 31 December, 13:24 UTC.** Deploy the site's Worker with `MANAGE_HOOK` `"on"` in `site/wrangler.jsonc`, but without the binding `MANAGE`. Then make the Worker `privacydatamap-manage`: root `manage`, build `pip install --quiet --require-hashes --only-binary :all: -r build-requirements.txt && npm ci && python3 build_data.py` (by hash since later that day), deploy `npx wrangler deploy`, from `main` | `manage.privacydatamap.org/signin` opens |
| 6 | You | **Done, 31 December.** Make a long random code in your password manager, 40 characters or more. Cloudflare → Workers → `privacydatamap-manage` → Settings → Variables and Secrets → Add → Secret `BOOTSTRAP_TOKEN`. In the same place, a second random code as Secret `TOTP_KEY`. It is needed for authenticator apps and for proving addresses. Keep that one in your password manager. Open `manage.privacydatamap.org/setup`, type your name and the code, and make your passkey, in 1Password or on your device. Then on "You": add a second way in (another passkey, or the app), your email addresses and your GitHub name. **Delete the secret `BOOTSTRAP_TOKEN`**, not `TOTP_KEY` | You see "Needs you" |
| 7 | Claude, with your yes | **The binding: done, 31 December. Still to do: compare the queue with the old page after the first nightly check**, 02:23 UTC. It has no button. Add the binding `MANAGE` (service `privacydatamap-manage`, entrypoint `intake`) to the site's Worker. Run the nightly check once | Health: "Nightly check" today. The queue shows the same reviews as the old page |
| 8 | You | **Done, 31 December, 16:09 UTC.** GitHub → Settings → Webhooks → Add: `https://manage.privacydatamap.org/hooks/github`, type `application/json`, a new random secret, only "Issues" and "Pull requests". Put the same secret in Cloudflare as `WEBHOOK_SECRET` | GitHub shows a green tick |
| 9 | You, then Claude | **Done, 2 January, 16:46 UTC, earlier than planned, with the maintainer's yes. Still to do: the "Close on GitHub" test.** Switch over, on a quiet day. See [the scheduled tasks](#switching-the-scheduled-tasks-off). First pause the daily one, then set the repository variable `PDM_MANAGE_ENABLED` to `true` (Settings → Secrets and variables → Actions → Variables). Accept one small thing and watch it publish. Then close the issue of a review with "Close on GitHub", and check that the review still counts | It is on the website and says "done" here |
| 10 | Claude | Take the old page's buttons away ([below](#moving-from-the-old-page)) | Only one place to decide |
| 11 | You | **Done, 2 January.** Optional: a Claude API key from [platform.claude.com](https://platform.claude.com), in a project of its own **with its own monthly limit there too**. Secret `ANTHROPIC_API_KEY`. Then Health → Settings → On, a model and a limit | "Claude" on Health shows a cost, guidance appears within twenty minutes, and the two "Generate me" buttons are no longer grey |
| 12 | You | Invite the first editor. From then on they decide about our own policy | They are on Team |

Don't put any code or key in a chat, not even with Claude.

### Release approval

**Live since 31 December 2026.** `release.yml` holds **every release, data releases included** (since 1 January 2027), until the maintainer approves it: Actions → the run → Review deployments. The job `kind` tells him what he is approving, with `not_data` in `scripts/shared_answers.py`:

- **Data:** the last version number went up by one, that earlier version was released, and nothing in the integration has changed since but `kb.json`, `endpoints.json` and the version. Rare since releases are quarterly.
- **Everything else is a feature release**, betas included, and so is anything unclear.

The environment `feature-release` is on GitHub, under Settings → Environments. It has the maintainer as required reviewer, and administrators can't bypass it. "Prevent self-review" is off,
because he starts the releases himself. `data-release` is no longer used and can be deleted. **Deleting `feature-release` takes the approval away**: GitHub makes a missing environment again, without rules.

`GITHUB_DISPATCH_TOKEN` can now be made, so that publishing starts at once. It isn't needed: without it, publishing starts every hour, or from Actions → Publish decisions → Run workflow.

### Privacy notice

**Agreed by the maintainer and published on 31 December 2026**, before any other step. It is `site/src/privacy.html`: "Who reads what you send", the parts on GitHub reviewers, and "For people invited to the team".

- **Keep the two groups clearly apart** (maintainer): visitors and public reviewers on one side, the team in a section of its own, which says that it applies to nobody else.
- It describes what the code does. **Changed what the dashboard stores, shows or how long it keeps it? Change the notice first**, and our own entry with it.
- **Someone who left asks for their name to be replaced:** set `people.name` to "a former team member" for them, with the maintainer's yes. The history shows names from there. The history itself can't be changed. A reason that someone typed can still hold a name.
- **Someone invited who never joins** stays in `people`, with a fingerprint, until an owner removes them. Nothing does that by itself.
- **"Email preview" at Cloudflare stays off.** On, it keeps a copy of every invitation and sign-in code for about 7 days.
- **Claude in the dashboard is in it since 2 January 2027**, agreed by the maintainer, without US-only processing ([where the facts come from](PRIVACY-NOTICE-CLAUDE.md)). It says what goes to Anthropic's API, what never does, where it is processed and for how long it is kept. **Sending Claude anything else, or choosing a Fable or Mythos model, means changing the notice first**: Anthropic has extra rules for those.
- **Two parts start with "Until we have finished moving to the above".** The daily task they describe is paused since 2 January. Before they go, they have to be replaced by what is still true: the fortnightly sweep reads requests, policy links and entries sent through GitHub
  in the maintainer's own Claude account. They can go altogether once [the sweep is replaced](#replacing-the-fortnightly-sweep). Change our own entry with them.
- **Before the first person is invited:** if they are outside the UK and the EEA, the notice has to say so. They also need to agree to use what they see for this work only.
- The morning email is described as not existing yet. Take that remark out when it does.

### Moving from the old page

The old page is `workers/pdm-management` in the maintainer's private repository. After step 9 has gone well for two weeks, Claude:

1. makes it read-only: remove its `post`, and link to `manage.privacydatamap.org`;
2. keeps the figures that aren't here: **downloads of the release and the beta**, which come from another database;
3. updates that repository's docs, its project register and its public projects page.

### Switching the scheduled tasks off

One at a time. Pause, don't delete, for a month.

| Task | When | Before you pause it |
| --- | --- | --- |
| Daily disputes | **Paused, 2 January.** Step 9, **before** `PDM_MANAGE_ENABLED` | Look at the old page: nothing "accepted, waiting to be published". If there is, let the task run once more. If both publish, one of them fails safely, but an item can come back to you with "the entry has changed" |
| Fortnightly sweep | After 0.2.0, once [its replacement](#replacing-the-fortnightly-sweep) is built | Both have run side by side for a month |
| `held-reviews.yml`, `kb-requests.yml`, `policy-submissions.yml` | They can stay | They only keep issues up to date |

With Claude off, analyses stop when the daily task does. People can settle everything without one.

### Going back

| Trouble | Do this |
| --- | --- |
| Wrong wording published | Correct it as always, or revert the commit. Nothing special |
| Publishing misbehaves | Set `PDM_MANAGE_ENABLED` to `false`. Nothing else is needed; approved items wait |
| Claude misbehaves | Health → Settings → Off |
| The site misbehaves | Set `MANAGE_HOOK` to `"off"`. The site works as before |
| Someone shouldn't be in | Team → Remove. At once |
| Everything | `PDM_MANAGE_ENABLED` `false`, `MANAGE_HOOK` `"off"`, start the daily task again, use the old page. It finds analyses and accepted wording where it expects them. Things accepted here but not published are published by the daily task. Leave the tables |
| You lost every way in | Another owner sends you a link. If there is none: Claude, with your yes, deletes the setting `bootstrap_used`, sets your row in `people` to `removed`, and deletes your rows in `passkeys`, `totp`, `sessions` and `person_identities`. Then you do step 6 again, with a new `BOOTSTRAP_TOKEN`. That is why Cloudflare itself needs strong two-factor sign-in: whoever gets in there gets in here |

## Not built

- **Merging pull requests by itself** is written, but off (`PDM_MERGE_REVIEWS`). A merge made by a workflow starts no other, so `review-merged.yml` wouldn't
  run and the review wouldn't reach the website. It needs to be callable from this run, and the site has to accept that. Until then an approved
  pull request comes back saying that it can be merged on GitHub.
- **"Answer has changed"** has its page, decision and publishing, but nothing re-reads policies yet. Whatever does calls `intake()`.
- **"Doesn't fit"** is kept here once two people agree. The review itself counts from the first answer, so an owner without a team holds nothing up. Nothing shows it publicly: where and how is a decision to make.
- **Changing a whole entry**, or adding a region to one. Only new worldwide or single-region entries, and corrections of statements.
- **A new entry's servers** aren't scanned. Its file says so, and the next sweep fills it in.
- **The Claude API is in use since 2 January 2027.** Pages that need a browser, PDFs and very long policies go to a person.
- **Bronze for new entries.** Two readings are made and compared, but nothing writes the record that [AI-REVIEW.md](AI-REVIEW.md) asks for. New entries start with "No medal yet"
  until someone runs `scripts/readings.py`.
- **No emails** about new work: [next on the list](#morning-email).

## Morning email

**Asked for by the maintainer on 30 December 2026. Not started.**

What was asked:

- An email in the morning if something in the queue is waiting for that person. Nothing waiting, no email.
- Everyone with access can turn their own on and off. Only people invited to the dashboard, never public reviewers.
- **Agreed the same day:** the dashboard may keep an encrypted address for each person who turns it on, and the privacy notice says so.

How, as proposed to the maintainer:

- **What counts as waiting:** what that person may decide or has claimed, by the rules in `roles.js`. Not what someone else has claimed, their own submissions, or companies they work for.
- **What it says:** how many of each kind, the oldest one's age, and a link to the dashboard. No reviewer's words, no names, and no link that signs anyone in.
- **When:** once a day, about 07:30 UK time, summer and winter. Never twice for one day, and one failed email doesn't stop the others.
- **Off until someone turns it on**, on "You". Only an owner sees who has it on, and nobody can turn it on for someone else.
- **It needs an address.** The ones on "You" are kept for showing them to that person, not for this. So: keep one proven address per person who turns it on, encrypted, and delete it when they turn it off or leave. The [privacy notice](#privacy-notice) has to say so first. For public reviewers nothing changes: only a fingerprint is kept.
- Turning it on, or changing the address, needs the second check, as other changes to an account do. The email says how to turn it off.

## Replacing the fortnightly sweep

**Agreed on 30 December 2026, not started. After 0.2.0**, so that the project doesn't depend on one person's Claude account. In this order:

1. **Rescan of servers.** A scheduled GitHub workflow with the scripts we have (`scan_endpoints.py`, `curate_endpoints.py`, `build_endpoints.py`). The job that downloads
   other people's code can't write to the repository, and never runs that code.
2. **New servers to decide on.** A new kind of item in the queue. Claude suggests, a person confirms, and it is written to `endpoints/decisions.yaml`.
3. **Finding a policy** when nobody sent a link: web search through the API, with checks that it is the right company, service and country.
4. **Adding a region** to an entry that exists.
5. **Bronze for new entries**: write the record that [AI-REVIEW.md](AI-REVIEW.md) asks for from the two readings.
6. **"DNS lookup" issues**: reply and close, as for new entries.

It changes two things. A person approves every new entry, which the sweep publishes by itself today. And it costs more of the API limit: each new policy is read twice.
Search has its own price, so it goes under the same monthly limit.

## Working on it

```bash
cd manage && npm ci
python3 build_data.py                 # needs pyyaml and jsonschema
node --test test/*.test.mjs
node dev.mjs                          # http://localhost:8788/dev, with made-up data
```

- `test/access.test.mjs` has a table of every route and who may use it, written by hand. A new route fails until it is there.
- Changing a prompt or a rule in `check.js`? Change `scripts/disputes.py` or `scripts/build_kb.py` as well, and the other way round.
- `site/worker/index.js` exports what this Worker reuses: `normaliseEmail`, `verifyGithubToken`, `readText`, `DOMAIN_RE`. The fingerprints match only
  because both use the same `normaliseEmail`.
