"""Pack the integration into the ZIP that the Marketplace and HACS install.

    python scripts/pack_release.py privacy_data_map.zip

They unpack it straight into custom_components/privacy_data_map, so the files sit at
the top of the archive, without a folder around them. Only committed files go in.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "custom_components/privacy_data_map"


def pack(target: Path) -> None:
    """Write the archive, and check it holds the version being released."""
    subprocess.run(
        ["git", "archive", "--format=zip", f"--output={target}", f"HEAD:{FOLDER}"],
        cwd=ROOT,
        check=True,
    )
    committed = subprocess.run(
        ["git", "show", f"HEAD:{FOLDER}/manifest.json"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() or archive.read("manifest.json") != committed:
            raise SystemExit("The archive is damaged")
        print(f"{json.loads(committed)['version']}: {len(archive.namelist())} files")


if __name__ == "__main__":
    pack(Path(sys.argv[1]).resolve())
