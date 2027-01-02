# Knowledge-base sweep

Read by the monthly scheduled sweep (requests, policy links, entries sent through the GitHub form, DNS address data). It publishes nothing: the data goes out with the next [release](NEXT.md#releases), usually once a quarter. It runs on the second Saturday of the month: after Home Assistant's monthly release, and about two weeks before a quarterly release of ours. On other Saturdays it skips, unless the last sweep was over 35 days ago.

**Each run, before the other work: has a policy changed?** Run `python scripts/policy_pages.py check`. For each CHANGED page, read what is new. If an answer changes, or a passage is gone, correct the entry, then `readings.py drop`
unless it gets two new readings. If nothing we say changes, that is fine. Then `policy_pages.py save <integration>`. Say in the summary what changed, and how many pages couldn't be opened. At most 10 a run, the most used first: name the rest. Open nothing that `kb/_pages.yaml` marks `person`.

last sweep: 2026-12-21

- 2026-12-21: done by hand in chat (needs-you list, top-500 queue); scheduled sweeps from 2027-01-09.
- 2026-12-24: five entries sent by jabone, by hand in chat (Alarm.com, Anova, Base Power, Coinbase, Smart Meter Texas). Not a sweep: only these five were scanned for DNS addresses.
- 2026-12-29: five policy links sent through the site, by hand in chat (Ariston, Ecovacs, EnergyZero, Forecast.Solar, Pirate Weather). All were real policies, so all five left the no-policy list. Not a sweep: nothing was scanned for DNS addresses.

Until 0.2.0 is released, and later while a beta is in play, nothing is released from a sweep: see "Releases" in [NEXT.md](NEXT.md#releases).
After changing anything in `kb/endpoints/`, run `python scripts/build_endpoints.py`.
