"""The pictures in web/logo/ are the logo everywhere. The build makes the others from it (web/scripts/logo.mjs)."""

import os
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parent.parent / "web"
MADE = {**{f"public/logo-{n}.png": None for n in ("light", "dark", "light-short", "dark-short")}, "src/app/icon.png": (96, 96), "../src/wellkept/assets/popup-logo.png": (144, 144)}


def size(f):
    return struct.unpack(">II", f.read_bytes()[16:24])


@pytest.mark.skipif(not shutil.which("node") or not (WEB / "node_modules/sharp").exists(), reason="needs the web tools")
@pytest.mark.skipif(os.name == "nt", reason="the picture library writes other bytes on Windows for the same picture")
def test_every_logo_is_made_from_web_logo(tmp_path):
    """Fails when a picture in web/logo/ was changed without a build."""
    subprocess.run(["node", WEB / "scripts/logo.mjs", tmp_path], check=True, timeout=30)
    for rel, want in MADE.items():
        made, ours = tmp_path / Path(rel).name, WEB / rel
        assert made.read_bytes() == ours.read_bytes(), f"{rel} is not from web/logo/: run ./scripts/build.sh"
        assert want is None or size(ours) == want
