# Two DNS servers: design

**Status (1 January 2027): for the maintainer to approve. Nothing is built.** It is for the next feature version, with
[the DNS tab planned there](NEXT.md#the-panel-in-the-next-feature-version). A beta comes first.

Many homes have a main DNS server and a backup. Home Assistant can use either. DNS lookups read one, so what went to the
other is missed. This design reads both.

## What is supported

Any two of the servers we can read, in any order. Agreed by the maintainer on 1 January 2027.

| Main | Backup |
| --- | --- |
| TelltaleDNS | TelltaleDNS, AdGuard Home or Pi-hole |
| AdGuard Home | TelltaleDNS, AdGuard Home or Pi-hole |
| Pi-hole | TelltaleDNS, AdGuard Home or Pi-hole |

- The code never asks which pair it has. Each reader already gives the same answer (`ReadResult` in `dns_source.py`), and
  the two answers are joined after that.
- A TelltaleDNS cluster is **one** server here. It already answers for all its nodes. The setup screen says so.
- Pi-hole 7.0, in beta, adds clustering. If its members share a query log, a cluster is one server too. To check.

## What the user sees

The DNS lookups tab has a card for each server:

| | Example |
| --- | --- |
| Server | Pi-hole · main |
| Reading | Working, last read 21:40 |
| Home Assistant last used it | Today |
| Buttons | **Change settings** · **Remove** |

- With one server, there is also **Add a backup server**. It asks for the kind, then shows the same form as the first.
- The list of addresses stays one list. It doesn't say which server saw what.
- **"Home Assistant last used it"** tells people whether the backup matters, and it shows a wrong address that setup
  can't catch (below).

## How it works

| Part | Today | With two |
| --- | --- | --- |
| Sign-in | One | One each. A saved one is only ever sent to the server it was entered for |
| Home Assistant's addresses | One list | One list each. A server on the same machine can see another address, such as `172.30.32.3` |
| How far it has read | One day | One each, so a server that was off catches up by itself |
| The same lookup on both | Can't happen | Counts once. We store days, not counts, so nothing is added up twice |
| Blocked | If every lookup was | Only if **both** blocked it. Two servers can have different block lists, and one that let it through is what counts |
| Errors | One message | One each. One server failing never stops the other |
| Certificate, and past lookups | One choice | One each |

### A backup that is never used

Setup does a test read, and refuses a server that saw nothing from Home Assistant in the last day. **For a backup, seeing
nothing is normal.** So a second server is saved anyway, and the screen says: "Connected. It has seen nothing from Home
Assistant in the last day, which is normal for a backup. If Home Assistant does use it, check the addresses." The card
then shows "Not seen yet". A wrong password, a hidden log or a server that isn't local is still refused.

The first server keeps today's rule.

### When one can't be reached

- The other is read and shown as usual. Alerts carry on.
- The tab says: "Your backup can't be reached since 30 December. Lookups that went to it are missing." Missing is never
  shown as none.
- **Learning:** a day counts only if both were read for it. A day missed is read later, if that server still has it.
- **Learning from reloads:** a reload is judged only when both have been read past it. Otherwise a lookup that went to
  the other server would count as a miss. A reload that can't be judged within a day is dropped.

### Adding or removing one later

- **Added after learning ended:** names that have gone to it for months would all look new, and raise a pile of alerts. So
  for 14 days, a name seen only there is learned quietly. The main server's alerts carry on. An integration that says it
  is local but isn't is still reported straight away.
- **Removed:** its sign-in and its reading position are deleted. What was learned stays, because it is about Home Assistant, not the server.
- **The main one removed:** the backup becomes the main one.
- **Both removed:** as today, everything learned is deleted and DNS community sharing goes off.

## What is stored

On the user's Home Assistant only: the second server's address, sign-in and settings, the day reading has reached on it,
and, for each server, **the last day Home Assistant used it**. That last one is new for the first server too. No times or counts, as now.

**No version breaks.** The first server's settings stay where they are, and the second is saved beside them. Nobody has
to set anything up again. Going back to an older version reads the first server and ignores the second.

## Network and privacy

- One more connection, to the second server, only if the user adds it and only on the local network. The same checks apply.
- **DNS community sharing sends nothing new.** Its report has room for one kind of server and one result. It describes the
  main server, as now. Saying that a home has two would be a new thing to send: it needs a stated use, a change to the
  site and the privacy notice, and fresh consent.

## Left out

- **More than two.** Two covers a main server and a backup. What is saved is a list, so a third needs no new format.
- **Finding the backup by itself.** The user enters it.
- **Saying which server saw an address.**

## Tests

| Test | Covers |
| --- | --- |
| All nine orders of two kinds, with made-up servers | Same result whatever the pair or the order |
| A real Pi-hole with a real AdGuard Home (`scripts/dns_lab.sh` already starts both) | The mixed case |
| Two of the same kind, real | Needs the lab to start a second of each |
| One off, back after an hour, back after three days, never back | Catching up, learning, reloads |
| A name blocked on one and let through on the other | Not shown as blocked |
| A backup with no lookups | Saved, and shown as not seen yet |
| One added after learning | No pile of alerts |
| Updating from 0.2.0 with one server, and going back | Nothing lost |

Then a beta, and someone with two servers at home.

## Code it touches

`config_flow.py` (the second form), `__init__.py` (both sign-ins), `observation.py` (reading two, and everything above),
`dns_source.py` (joining two answers), the panel, the texts, and the guide, README and privacy notice where they say "your DNS server".
The readers themselves don't change.

## For the maintainer to decide

| | Question | Suggested |
| --- | --- | --- |
| 1 | How many servers? | **Two** |
| 2 | One added after learning: quiet for 14 days, for names seen only there? | **Yes** |
| 3 | While learning, does a day count only if both were read? | **Yes.** A backup that stays off holds learning up, and the tab says so, with **Remove** beside it |
| 4 | Leave DNS community sharing's report as it is? | **Yes** |
