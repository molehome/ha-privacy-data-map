# Knowledge-base queue: top 500 integrations

Generated 2026-12-21 by `scripts/kb_queue.py` from Home Assistant's public analytics
(opt-in installs, so a ranking rather than a total). Regenerate it after adding entries.

| | Count |
| --- | --- |
| Already in the knowledge base | 142 |
| **Needs you** (approval, sign-in, or no findable policy) | 1 |
| Cloud, still to write | 48 |
| Custom, connection type not declared or not found | 17 |
| Local or internal: no entry needed (shown from the manifest) | 277 |
| No single vendor (server or provider you choose; `docs/kb-no-vendor.yaml`) | 15 |

## Needs you

These need the maintainer at a computer: a site that only opens after you approve it, a policy behind a sign-in,
or a vendor whose policy couldn't be found. Reasons are kept in `docs/kb-needs-you.yaml`.

| Rank | Integration | Domain | Type | Installs | Why |
| --- | --- | --- | --- | --- | --- |
| 165 | Ecovacs | `ecovacs` | built-in | 11,499 | Ecovacs Europe's site policy defers to a separate ECOVACS HOME app policy that is only shown inside the app — open the app (Settings > Privacy Policy) and send the link or text. |

## Cloud, still to write

| Rank | Integration | Domain | Type | Installs |
| --- | --- | --- | --- | --- |
| 191 | Pirate Weather | `pirateweather` | custom | 8,691 |
| 193 | Daikin Onecta | `daikin_onecta` | custom | 8,576 |
| 236 | Blitzortung | `blitzortung` | custom | 6,545 |
| 242 | Garmin Connect | `garmin_connect` | custom | 6,199 |
| 258 | OpenPlantbook | `openplantbook` | custom | 5,413 |
| 275 | Landroid Cloud | `landroid_cloud` | custom | 4,829 |
| 286 | myVAILLANT | `mypyllant` | custom | 4,578 |
| 293 | EPEX Spot | `epex_spot` | custom | 4,311 |
| 299 | hOn | `hon` | custom | 4,252 |
| 302 | ConnectLife | `connectlife` | custom | 4,199 |
| 310 | Bureau of Meteorology | `bureau_of_meteorology` | custom | 4,098 |
| 314 | Panasonic Comfort Cloud | `panasonic_cc` | custom | 4,047 |
| 343 | Environment Canada | `environment_canada` | built-in | 3,579 |
| 344 | Gardena Smart System integration | `gardena_smart_system` | custom | 3,571 |
| 350 | Duck DNS | `duckdns` | built-in | 3,516 |
| 360 | MercedesME 2020 | `mbapi2020` | custom | 3,316 |
| 368 | Dwains Dashboard | `dwains_dashboard` | custom | 3,234 |
| 370 | Navimow (Unofficial) | `navimow` | custom | 3,204 |
| 373 | SMHI | `smhi` | built-in | 3,183 |
| 377 | Tomorrow.io | `tomorrowio` | built-in | 3,137 |
| 379 | AEMET OpenData | `aemet` | built-in | 3,101 |
| 386 | FusionSolar | `fusion_solar` | custom | 3,033 |
| 389 | Tractive | `tractive` | built-in | 3,025 |
| 390 | MySkoda | `myskoda` | custom | 3,023 |
| 395 | F1 Sensor | `f1_sensor` | custom | 2,984 |
| 397 | OpenUV | `openuv` | built-in | 2,959 |
| 402 | Energi Data Service | `energidataservice` | custom | 2,900 |
| 405 | Ariston | `ariston` | custom | 2,871 |
| 406 | EnergyZero | `energyzero` | built-in | 2,864 |
| 409 | VW Group Connect | `vag_connect` | custom | 2,823 |
| 422 | zaptec | `zaptec` | custom | 2,630 |
| 426 | Husqvarna Automower | `husqvarna_automower` | built-in | 2,576 |
| 427 | FordPass | `fordpass` | custom | 2,551 |
| 434 | Helios Forecast | `helios_forecast` | custom | 2,484 |
| 438 | Afvalwijzer | `afvalwijzer` | custom | 2,453 |
| 444 | Zonneplan ONE | `zonneplan_one` | custom | 2,403 |
| 446 | Stellantis Vehicles | `stellantis_vehicles` | custom | 2,395 |
| 455 | SleepIQ | `sleepiq` | built-in | 2,229 |
| 458 | KNMI | `knmi` | custom | 2,191 |
| 467 | Rheem EcoNet Products | `econet` | built-in | 2,145 |
| 475 | Electrolux Status | `electrolux_status` | custom | 2,094 |
| 481 | Epic Games Store | `epic_games_store` | built-in | 2,035 |
| 492 | Aladdin Connect | `aladdin_connect` | built-in | 1,933 |
| 493 | MeteoAlarm | `meteoalarm` | built-in | 1,918 |
| 495 | Solis Inverter | `solis` | custom | 1,908 |
| 496 | myUplink | `myuplink` | built-in | 1,902 |
| 497 | Audi Connect | `audiconnect` | custom | 1,901 |
| 498 | Leviton Decora Wi-Fi | `decora_wifi` | built-in | 1,893 |

## Connection type unclear

Custom integrations whose manifest declares no `iot_class`, or couldn't be read. Check each one's code.

| Rank | Integration | Domain | Type | Installs |
| --- | --- | --- | --- | --- |
| 90 | tuya_local | `tuya_local` | custom | 27,836 |
| 120 | Tapo: Cameras Control | `tapo_control` | custom | 18,865 |
| 155 | Python Scripts | `python_script` | built-in | 11,910 |
| 217 | Huawei Solar | `huawei_solar` | custom | 7,237 |
| 252 | switch_manager | `switch_manager` | custom | 5,764 |
| 268 | emporia_vue | `emporia_vue` | custom | 5,087 |
| 271 | Intent Script | `intent_script` | built-in | 4,944 |
| 289 | Profiler | `profiler` | built-in | 4,376 |
| 297 | Downloader | `downloader` | built-in | 4,266 |
| 322 | ge_home | `ge_home` | custom | 3,927 |
| 384 | wundergroundpws | `wundergroundpws` | custom | 3,075 |
| 410 | hoymiles_wifi | `hoymiles_wifi` | custom | 2,817 |
| 415 | hubspace | `hubspace` | custom | 2,732 |
| 451 | rtetempo | `rtetempo` | custom | 2,279 |
| 474 | haier | `haier` | custom | 2,104 |
| 478 | fontawesome | `fontawesome` | custom | 2,065 |
| 489 | Plant Monitor | `plant` | built-in | 1,945 |
