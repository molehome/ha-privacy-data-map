"""Which settings send data out or let others in, and which the user is fine with.

Each active exposure has a key and a set of facts: how far it reaches. "I'm fine with
this" covers the facts of that moment, so it holds while the exposure stays the same or
shrinks, and is asked again once it reaches further (a camera is exposed, encryption is
turned off). Keys and facts hold kinds and ids, never entity ids or names.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .const import CONNECTION_CLOUD
from .scanner import Report


def _kinds(entity_ids: Iterable[str]) -> set[str]:
    return {entity_id.split(".", 1)[0] for entity_id in entity_ids}


def active_exposures(report: Report) -> dict[str, set[str]]:
    """Each exposure that is on now, with its facts."""
    found: dict[str, set[str]] = {}
    assist: set[str] = set()
    for assistant in report.assistants:
        if assistant.assistant == "conversation":
            assist = _kinds(assistant.entity_ids)
        elif assistant.enabled is not False and assistant.entity_ids:
            found[f"assistant:{assistant.assistant}"] = _kinds(assistant.entity_ids)
    for domain in report.manual_assistants:
        found[f"manual:{domain}"] = set()

    home = {i.domain for i in report.integrations if i.leaves_home is False}
    for agent in report.llm_agents:
        if agent.domain not in home:
            found[f"llm:{agent.entry_id}"] = (
                assist | {"control"} if agent.can_control else set()
            )
    if parts := {
        part
        for pipeline in report.voice_pipelines
        for part in ("stt", "tts", "conversation")
        if pipeline[f"{part}_connection"] == CONNECTION_CLOUD
    }:
        found["voice"] = parts
    for backup in report.backups or []:
        if backup.off_site:
            found[f"backup:{backup.agent_id}"] = (
                set() if backup.encrypted else {"not_encrypted"}
            )

    remote = report.remote_access
    if ways := {
        way for way in ("nabu_casa_remote_ui", "external_url_set") if remote.get(way)
    }:
        found["remote"] = ways
    for tool in report.incoming:
        found[f"incoming:{tool['domain']}"] = (
            assist if tool["assist_only"] else {"everything"}
        )
    if report.access_tokens:
        found["tokens"] = {str(n + 1) for n in range(report.access_tokens)}
    return found


def exposures_view(
    report: Report, accepted: Mapping[str, list[str]]
) -> list[dict[str, Any]]:
    """The active exposures, and whether the user is fine with each as it is now."""
    return [
        {"key": key, "accepted": key in accepted and facts <= set(accepted[key])}
        for key, facts in active_exposures(report).items()
    ]
