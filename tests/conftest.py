from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from imagesorter import jobs
from imagesorter.db import connect
from imagesorter.volumes import VolumeInfo


class FakeResolver:
    """Pretend folders are drives. `plug`/`unplug` simulate a USB drive."""

    def __init__(self) -> None:
        self.mounts: dict[str, str] = {}   # guid -> mount folder
        self.serials: dict[str, str] = {}

    def plug(self, guid: str, mount: Path, serial: str = "1234ABCD") -> None:
        self.mounts[guid] = str(mount)
        self.serials[guid] = serial

    def unplug(self, guid: str) -> None:
        self.mounts.pop(guid, None)

    def volume_of(self, path: str):
        path = os.path.abspath(path)
        best = None
        for guid, mount in self.mounts.items():
            if path == mount or path.startswith(mount + os.sep):
                if best is None or len(mount) > len(self.mounts[best]):
                    best = guid
        if best is None:
            raise FileNotFoundError(path)
        mount = self.mounts[best]
        rel = os.path.relpath(path, mount)
        rel = "" if rel == "." else rel.replace(os.sep, "/")
        return VolumeInfo(best, mount, self.serials[best], best.upper(), "NTFS"), rel

    def locate(self, guid: str, serial: str | None = None):
        return self.mounts.get(guid)


@pytest.fixture
def resolver() -> FakeResolver:
    return FakeResolver()


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "data" / "index.sqlite")
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _reset_stages():
    yield
    jobs.set_stages(None)


@pytest.fixture(autouse=True)
def _no_real_model(request, monkeypatch, tmp_path):
    """Only tests marked real_model see a downloaded model, so the others never depend on it."""
    if request.node.get_closest_marker("real_model") is None:
        monkeypatch.setenv("IMAGESORTER_MODELS", str(tmp_path / "no-models"))


def write(path: Path, data: bytes | str = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode()
    path.write_bytes(data)
    return path


HAS_EXIFTOOL = shutil.which("exiftool") is not None
HAS_FFMPEG = shutil.which("ffmpeg") is not None
# Tests that index real files read their dates, sources and kinds with ExifTool. Without it they
# would fail with confusing asserts, so they are skipped with this reason instead.
needs_exiftool = pytest.mark.skipif(not HAS_EXIFTOOL, reason="needs exiftool on PATH")


def ffmpeg(*args: str) -> None:
    # No console input and a time limit: on Windows a waiting FFmpeg would otherwise hang the run.
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", *args], check=True,
                   stdin=subprocess.DEVNULL, timeout=120)


def exiftool(*args: str) -> None:
    subprocess.run(["exiftool", "-q", "-overwrite_original", *args], check=True)
