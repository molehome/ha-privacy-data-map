# Knowledge-base queue: top 500 integrations

Generated 2026-12-21 by `scripts/kb_queue.py` from Home Assistant's public analytics
(opt-in installs, so a ranking rather than a total). Regenerate it after adding entries.

| | Count |
| --- | --- |
| Already in the knowledge base | 80 |
| **Needs you** (approval, sign-in, or no findable policy) | 9 |
| Cloud, still to write | 117 |
| Custom, connection type not declared or not found | 17 |
| Local or internal: no entry needed (shown from the manifest) | 277 |

## Needs you

These need the maintainer at a computer: a site that only opens after you approve it, a policy behind a sign-in,
or a vendor whose policy couldn't be found. Reasons are kept in `docs/kb-needs-you.yaml`.

| Rank | Integration | Domain | Type | Installs | Why |
| --- | --- | --- | --- | --- | --- |
| 127 | Home Assistant iOS | `ios` | built-in | 16,870 | Push notifications go through a relay; which company runs it and under which policy needs confirming. |
| 152 | Buienradar | `buienradar` | built-in | 12,010 | DPG Media's privacy page only opens after a consent screen in the browser. |
| 165 | Ecovacs | `ecovacs` | built-in | 11,499 | Ecovacs's site policy points to a separate Ecovacs Home app policy that isn't linked publicly. |
| 194 | HomematicIP Cloud | `homematicip_cloud` | built-in | 8,476 | The public policy covers the website only; the Homematic IP cloud/app policy needs locating. |
| 208 | Nord Pool | `nordpool` | built-in | 7,722 | Nord Pool's privacy page address couldn't be found (old links are 404). |
| 216 | MELCloud | `melcloud` | built-in | 7,407 | MELCloud's privacy page couldn't be found without signing in to MELCloud. |
| 278 | Yale Home | `yale` | built-in | 4,816 | The Yale Home app's privacy policy isn't linked publicly; App Store points to Assa Abloy Ltd without a policy URL. |
| 333 | Schlage | `schlage` | built-in | 3,769 | Schlage's privacy page is rendered by script and redirects; needs a browser session you approve. |
| 369 | Hunter Hydrawise | `hydrawise` | built-in | 3,228 | Hunter's privacy notice doesn't mention Hydrawise; the Hydrawise app policy needs finding (likely behind the app or a sign-in). |

## Cloud, still to write

| Rank | Integration | Domain | Type | Installs |
| --- | --- | --- | --- | --- |
| 30 | HACS | `hacs` | custom | 92,209 |
| 102 | Xiaomi Home | `xiaomi_home` | custom | 24,352 |
| 108 | Xiaomi Miot Auto | `xiaomi_miot` | custom | 23,178 |
| 112 | Dreame Vacuum | `dreame_vacuum` | custom | 22,601 |
| 132 | CalDAV | `caldav` | built-in | 15,536 |
| 139 | Solcast PV Forecast | `solcast_solar` | custom | 14,273 |
| 140 | Remote Calendar | `remote_calendar` | built-in | 14,188 |
| 149 | Govee | `govee` | custom | 12,693 |
| 168 | Deutscher Wetterdienst (DWD) | `dwd_weather` | custom | 11,295 |
| 179 | Eufy Security | `eufy_security` | custom | 9,684 |
| 187 | SmartThinQ LGE Sensors | `smartthinq_sensors` | custom | 8,942 |
| 191 | Pirate Weather | `pirateweather` | custom | 8,691 |
| 193 | Daikin Onecta | `daikin_onecta` | custom | 8,576 |
| 201 | LLM Vision | `llmvision` | custom | 8,141 |
| 210 | Scrape | `scrape` | built-in | 7,699 |
| 211 | Flightradar24 | `flightradar24` | custom | 7,694 |
| 223 | Uptime Kuma | `uptime_kuma` | built-in | 7,102 |
| 225 | Anker Solix | `anker_solix` | custom | 7,043 |
| 226 | Certificate Expiry | `cert_expiry` | built-in | 7,033 |
| 235 | Dreo | `dreo` | custom | 6,559 |
| 236 | Blitzortung | `blitzortung` | custom | 6,545 |
| 238 | Yandex Smart Home | `yandex_smart_home` | custom | 6,464 |
| 242 | Garmin Connect | `garmin_connect` | custom | 6,199 |
| 245 | Team Tracker | `teamtracker` | custom | 6,033 |
| 250 | SamsungTV Smart | `samsungtv_smart` | custom | 5,837 |
| 258 | OpenPlantbook | `openplantbook` | custom | 5,413 |
| 265 | HTML5 Push Notifications | `html5` | built-in | 5,151 |
| 275 | Landroid Cloud | `landroid_cloud` | custom | 4,829 |
| 284 | iCloud3 Device Tracker | `icloud3` | custom | 4,615 |
| 286 | myVAILLANT | `mypyllant` | custom | 4,578 |
| 288 | Ecoflow-Cloud | `ecoflow_cloud` | custom | 4,569 |
| 293 | EPEX Spot | `epex_spot` | custom | 4,311 |
| 299 | hOn | `hon` | custom | 4,252 |
| 300 | Meross Cloud IoT | `meross_cloud` | custom | 4,241 |
| 301 | Easee EV charger | `easee` | custom | 4,206 |
| 302 | ConnectLife | `connectlife` | custom | 4,199 |
| 310 | Bureau of Meteorology | `bureau_of_meteorology` | custom | 4,098 |
| 312 | Xtend Tuya | `xtend_tuya` | custom | 4,082 |
| 314 | Panasonic Comfort Cloud | `panasonic_cc` | custom | 4,047 |
| 317 | Opower | `opower` | built-in | 4,038 |
| 321 | Google Home | `google_home` | custom | 3,974 |
| 323 | Feedreader | `feedreader` | built-in | 3,924 |
| 325 | IMAP | `imap` | built-in | 3,873 |
| 326 | Home Connect Alt | `home_connect_alt` | custom | 3,855 |
| 327 | Wyze | `wyzeapi` | custom | 3,843 |
| 330 | Open-Meteo Solar Forecast | `open_meteo_solar_forecast` | custom | 3,824 |
| 334 | Spotcast | `spotcast` | custom | 3,763 |
| 337 | Orbit B-hyve | `bhyve` | custom | 3,685 |
| 339 | Afvalbeheer | `afvalbeheer` | custom | 3,674 |
| 342 | Ambient Weather Network | `ambient_network` | built-in | 3,607 |
| 343 | Environment Canada | `environment_canada` | built-in | 3,579 |
| 344 | Gardena Smart System integration | `gardena_smart_system` | custom | 3,571 |
| 348 | Aurora | `aurora` | built-in | 3,519 |
| 350 | Duck DNS | `duckdns` | built-in | 3,516 |
| 360 | MercedesME 2020 | `mbapi2020` | custom | 3,316 |
| 365 | Xiaomi Cloud Map Extractor | `xiaomi_cloud_map_extractor` | custom | 3,274 |
| 368 | Dwains Dashboard | `dwains_dashboard` | custom | 3,234 |
| 370 | Navimow (Unofficial) | `navimow` | custom | 3,204 |
| 371 | Extended OpenAI Conversation | `extended_openai_conversation` | custom | 3,201 |
| 373 | SMHI | `smhi` | built-in | 3,183 |
| 374 | Fast.com | `fastdotcom` | built-in | 3,152 |
| 375 | Google Mail | `google_mail` | built-in | 3,148 |
| 377 | Tomorrow.io | `tomorrowio` | built-in | 3,137 |
| 379 | AEMET OpenData | `aemet` | built-in | 3,101 |
| 380 | Google Tasks | `google_tasks` | built-in | 3,100 |
| 382 | Google Sheets | `google_sheets` | built-in | 3,079 |
| 386 | FusionSolar | `fusion_solar` | custom | 3,033 |
| 389 | Tractive | `tractive` | built-in | 3,025 |
| 390 | MySkoda | `myskoda` | custom | 3,023 |
| 394 | Wallbox | `wallbox` | built-in | 2,985 |
| 395 | F1 Sensor | `f1_sensor` | custom | 2,984 |
| 397 | OpenUV | `openuv` | built-in | 2,959 |
| 400 | Todoist | `todoist` | built-in | 2,931 |
| 401 | DWD Pollenflug | `dwd_pollenflug` | custom | 2,902 |
| 402 | Energi Data Service | `energidataservice` | custom | 2,900 |
| 405 | Ariston | `ariston` | custom | 2,871 |
| 406 | EnergyZero | `energyzero` | built-in | 2,864 |
| 407 | WebDAV | `webdav` | built-in | 2,841 |
| 409 | VW Group Connect | `vag_connect` | custom | 2,823 |
| 414 | Nest Protect | `nest_protect` | custom | 2,734 |
| 416 | NWS Alerts | `nws_alerts` | custom | 2,704 |
| 417 | Discord | `discord` | built-in | 2,682 |
| 419 | Nextcloud | `nextcloud` | built-in | 2,678 |
| 420 | Verisure | `verisure` | built-in | 2,663 |
| 422 | zaptec | `zaptec` | custom | 2,630 |
| 426 | Husqvarna Automower | `husqvarna_automower` | built-in | 2,576 |
| 427 | FordPass | `fordpass` | custom | 2,551 |
| 429 | Petkit Smart Devices | `petkit` | custom | 2,544 |
| 431 | Google Weather | `google_weather` | built-in | 2,504 |
| 434 | Helios Forecast | `helios_forecast` | custom | 2,484 |
| 435 | Sense | `sense` | built-in | 2,483 |
| 438 | Afvalwijzer | `afvalwijzer` | custom | 2,453 |
| 439 | Arlo Camera Support | `aarlo` | custom | 2,430 |
| 441 | ntfy | `ntfy` | built-in | 2,423 |
| 444 | Zonneplan ONE | `zonneplan_one` | custom | 2,403 |
| 445 | Ambient Weather Station | `ambient_station` | built-in | 2,402 |
| 446 | Stellantis Vehicles | `stellantis_vehicles` | custom | 2,395 |
| 447 | Honeywell Total Connect Comfort (Europe) | `evohome` | built-in | 2,372 |
| 449 | Eufy Robovac MQTT | `robovac_mqtt` | custom | 2,320 |
| 450 | Sure Petcare | `surepetcare` | built-in | 2,289 |
| 455 | SleepIQ | `sleepiq` | built-in | 2,229 |
| 458 | KNMI | `knmi` | custom | 2,191 |
| 461 | Midea Auto Cloud | `midea_auto_cloud` | custom | 2,175 |
| 462 | Microsoft Edge TTS | `edge_tts` | custom | 2,167 |
| 466 | Google Cloud | `google_cloud` | built-in | 2,146 |
| 467 | Rheem EcoNet Products | `econet` | built-in | 2,145 |
| 475 | Electrolux Status | `electrolux_status` | custom | 2,094 |
| 476 | Deutscher Wetterdienst | `dwd` | custom | 2,087 |
| 479 | Tessie | `tessie` | built-in | 2,047 |
| 480 | AI Automation Suggester | `ai_automation_suggester` | custom | 2,042 |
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
