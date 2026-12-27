"""The file the Marketplace installs: a mistake here breaks every install."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).parents[1]
PART = "custom_components/privacy_data_map"


def test_the_archive_is_the_integration_folder(tmp_path: Path) -> None:
    """Unpacked into the integration's folder, it gives exactly what is committed."""
    target = tmp_path / "out.zip"
    subprocess.run(
        [sys.executable, "scripts/pack_release.py", str(target)], cwd=ROOT, check=True
    )
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", f"HEAD:{PART}"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    with zipfile.ZipFile(target) as archive:
        files = [n for n in archive.namelist() if not n.endswith("/")]
    assert sorted(files) == sorted(listed)
    assert {"manifest.json", "__init__.py", "translations/en.json"} <= set(files)


def test_the_release_carries_the_file_hacs_json_names() -> None:
    """Without it, the version can't be installed."""
    hacs = json.loads((ROOT / "hacs.json").read_text())
    name = hacs["filename"]
    assert hacs["zip_release"] is True
    # The default branch has no release file, so installing it would fail.
    assert hacs["hide_default_branch"] is True
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert f"scripts/pack_release.py {name}\n" in workflow
    assert f'gh release create "${{TAG}}" {name} ' in workflow


def test_people_are_told_that_downloads_are_counted() -> None:
    """In the notice, the guide and the notes of the first release that has it."""
    for path in ("site/src/privacy.html", "docs/GUIDE.md", "docs/releases/v0.2.0.md"):
        text = " ".join((ROOT / path).read_text().split())
        assert "GitHub counts how many times each release is downloaded" in text, path
        assert "We see only the total" in text, path
