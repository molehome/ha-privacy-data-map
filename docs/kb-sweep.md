# Knowledge-base sweep

Read by the fortnightly scheduled sweep (requests, policy links, entries sent through the GitHub form, DNS address data). It publishes nothing: [data releases](NEXT.md#releases) follow by themselves. It skips a run when the last sweep was under 13 days ago.

last sweep: 2026-12-21

- 2026-12-21: done by hand in chat (needs-you list, top-500 queue); scheduled sweeps run every other Saturday from 2027-01-09.
- 2026-12-24: five entries sent by jabone, by hand in chat (Alarm.com, Anova, Base Power, Coinbase, Smart Meter Texas). Not a sweep: only these five were scanned for DNS addresses.
- 2026-12-29: five policy links sent through the site, by hand in chat (Ariston, Ecovacs, EnergyZero, Forecast.Solar, Pirate Weather). All were real policies, so all five left the no-policy list. Not a sweep: nothing was scanned for DNS addresses.

Until 0.2.0 is released, and later while a beta is in play, nothing is released from a sweep: see "Releases" in [NEXT.md](NEXT.md#releases).
After changing anything in `kb/endpoints/`, run `python scripts/build_endpoints.py`.
