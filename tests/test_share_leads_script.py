"""The issues that share_leads.py writes."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).parents[1] / ".github" / "scripts" / "share_leads.py"
spec = importlib.util.spec_from_file_location("share_leads", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

LEAD = {
    "domain": "example.com",
    "integration": "hue",
    "homes": 52,
    "since": "2027-01-02",
    "status": "confirmed",
}


def test_draft_only_when_confirmed() -> None:
    """A lead has no draft, so none can be sent too soon."""
    assert "### Draft" in script.body(LEAD)
    assert "@" not in script.body(LEAD)
    for status in ("lead", "disputed"):
        assert "### Draft" not in script.body({**LEAD, "status": status})


def test_only_writes_to_this_repository(monkeypatch) -> None:
    """New leads open an issue here, changed ones are edited, closed ones left alone."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "me/here")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://x/?a=1")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "t")
    leads = [
        LEAD,
        {**LEAD, "domain": "open.org"},
        {**LEAD, "domain": "closed.org"},
        {**LEAD, "domain": "bad`domain"},
    ]
    issues = (
        '[{"number":1,"title":"DNS lead: open.org used by hue","state":"OPEN","body":"old"},'
        '{"number":2,"title":"DNS lead: closed.org used by hue","state":"CLOSED","body":"old"}]'
    )
    calls = []

    def _gh(*args: str) -> str:
        calls.append(args)
        return issues if args[:2] == ("issue", "list") else ""

    with (
        patch.object(script, "gh", _gh),
        patch.object(script, "http", side_effect=[{"value": "o"}, {"leads": leads}]),
    ):
        script.main()
    assert all(args[args.index("-R") + 1] == "me/here" for args in calls)
    assert [a[:3] for a in calls if a[0] == "issue" and a[1] != "list"] == [
        ("issue", "create", "-R"),
        ("issue", "edit", "1"),
    ]
