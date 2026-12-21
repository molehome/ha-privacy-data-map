# Knowledge-base queue: top 500 integrations

Generated 2026-12-21 by `scripts/kb_queue.py` from Home Assistant's public analytics
(opt-in installs, so a ranking rather than a total). Regenerate it after adding entries.

| | Count |
| --- | --- |
| Already in the knowledge base | 189 |
| **Needs you** (approval, sign-in, or no findable policy) | 5 |
| Cloud, still to write | 0 |
| Custom, connection type not declared or not found | 0 |
| Local or internal: no entry needed (shown from the manifest) | 288 |
| No single vendor (server or provider you choose; `docs/kb-no-vendor.yaml`) | 18 |

## Needs you

These need the maintainer at a computer: a site that only opens after you approve it, a policy behind a sign-in,
or a vendor whose policy couldn't be found. Reasons are kept in `docs/kb-needs-you.yaml`.

| Rank | Integration | Domain | Type | Installs | Why |
| --- | --- | --- | --- | --- | --- |
| 165 | Ecovacs | `ecovacs` | built-in | 11,499 | Ecovacs Europe's site policy defers to a separate ECOVACS HOME app policy that is only shown inside the app — open the app (Settings > Privacy Policy) and send the link or text. |
| 343 | Environment Canada | `environment_canada` | built-in | 3,579 | Canada.ca privacy notice is blocked from the workspace, and Chrome asks you to approve access to www.canada.ca. |
| 379 | AEMET OpenData | `aemet` | built-in | 3,101 | AEMET (Spanish state agency) surely has a data-protection notice, but it is not linked from aemet.es, its e-office or OpenData in a way we could find; needs a Spanish-language look. |
| 384 | wundergroundpws | `wundergroundpws` | custom | 3,075 | The Weather Company privacy policy (trust.weather.com) is script-rendered and Chrome asks you to approve each action on that site. |
| 405 | Ariston | `ariston` | custom | 2,871 | Ariston NET links no privacy policy from its login site or App Store listing; it is probably only shown in the app. |

## Cloud, still to write

| Rank | Integration | Domain | Type | Installs |
| --- | --- | --- | --- | --- |

## Connection type unclear

Custom integrations whose manifest declares no `iot_class`, or couldn't be read. Check each one's code.

| Rank | Integration | Domain | Type | Installs |
| --- | --- | --- | --- | --- |
