# Decision log

Newest first.

| Date | Decision | Why |
| --- | --- | --- |
| 2026-12-20 | Name: **Privacy Data Map**; repo `molehome/ha-privacy-data-map`; integration domain `privacy_data_map` | Plain description of what it does |
| 2026-12-20 | One repository for everything, including the knowledge base (`kb/`) | Simpler to maintain; the knowledge base is still licensed separately (CC BY 4.0) for reuse |
| 2026-12-20 | Phased delivery: Phase 1 inventory and exposures (no knowledge base), Phase 2 knowledge base and report, Phase 3 DNS observation | Phase 1 is useful on its own and proves the adapters first |
| 2026-12-20 | No release until Phase 1 is tested on a throwaway Home Assistant instance and approved | Avoid shipping untested code to users |

## Open

- Report format: sidebar panel, PDF export, or both
- DNS source: read TelltaleDNS, Pi-hole and AdGuard Home directly, or accept a generic log sensor
