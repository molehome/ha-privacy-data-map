# Knowledge-base queue: top 500 integrations

Generated 2026-12-21 by `scripts/kb_queue.py` from Home Assistant's public analytics
(opt-in installs, so a ranking rather than a total). Regenerate it after adding entries.

| | Count |
| --- | --- |
| Already in the knowledge base | 182 |
| **Needs you** (approval, sign-in, or no findable policy) | 1 |
| Cloud, still to write | 12 |
| Custom, connection type not declared or not found | 0 |
| Local or internal: no entry needed (shown from the manifest) | 288 |
| No single vendor (server or provider you choose; `docs/kb-no-vendor.yaml`) | 17 |

## Needs you

These need the maintainer at a computer: a site that only opens after you approve it, a policy behind a sign-in,
or a vendor whose policy couldn't be found. Reasons are kept in `docs/kb-needs-you.yaml`.

| Rank | Integration | Domain | Type | Installs | Why |
| --- | --- | --- | --- | --- | --- |
| 165 | Ecovacs | `ecovacs` | built-in | 11,499 | Ecovacs Europe's site policy defers to a separate ECOVACS HOME app policy that is only shown inside the app — open the app (Settings > Privacy Policy) and send the link or text. |

## Cloud, still to write

| Rank | Integration | Domain | Type | Installs |
| --- | --- | --- | --- | --- |
| 293 | EPEX Spot | `epex_spot` | custom | 4,311 |
| 343 | Environment Canada | `environment_canada` | built-in | 3,579 |
| 373 | SMHI | `smhi` | built-in | 3,183 |
| 379 | AEMET OpenData | `aemet` | built-in | 3,101 |
| 384 | wundergroundpws | `wundergroundpws` | custom | 3,075 |
| 397 | OpenUV | `openuv` | built-in | 2,959 |
| 402 | Energi Data Service | `energidataservice` | custom | 2,900 |
| 405 | Ariston | `ariston` | custom | 2,871 |
| 406 | EnergyZero | `energyzero` | built-in | 2,864 |
| 451 | rtetempo | `rtetempo` | custom | 2,279 |
| 474 | haier | `haier` | custom | 2,104 |
| 493 | MeteoAlarm | `meteoalarm` | built-in | 1,918 |

## Connection type unclear

Custom integrations whose manifest declares no `iot_class`, or couldn't be read. Check each one's code.

| Rank | Integration | Domain | Type | Installs |
| --- | --- | --- | --- | --- |
