"""Checks that only make sense on Windows (run them on your PC or in CI)."""

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_local_drive_has_a_volume_guid(tmp_path):
    from imagesorter.volumes import WindowsVolumeResolver

    r = WindowsVolumeResolver()
    info, rel = r.volume_of(str(tmp_path))
    assert info.guid.startswith(("win:\\\\?\\Volume{", "drive:"))
    assert info.mount.endswith("\\")
    assert rel and "\\" not in rel
    assert r.locate(info.guid, info.serial) is not None


def test_scan_on_windows(tmp_path):
    from imagesorter.db import connect
    from imagesorter.scanner import add_root, scan_all
    from imagesorter.volumes import WindowsVolumeResolver

    lib = tmp_path / "Bilder" / "WhatsApp Images"
    lib.mkdir(parents=True)
    (lib / "IMG-20240501-WA0003.jpg").write_bytes(b"jpeg")
    (lib / "Ünïcödé name.JPG").write_bytes(b"jpeg 2")
    conn = connect(tmp_path / "data" / "index.sqlite")
    r = WindowsVolumeResolver()
    add_root(conn, r, str(tmp_path / "Bilder"))
    stats = scan_all(conn, r)
    assert stats.added == 2
    keys = sorted(row[0] for row in conn.execute("SELECT rel_key FROM files"))
    assert all(k == k.casefold() for k in keys)  # case-insensitive matching on Windows
    conn.close()


def test_long_path_prefix():
    from imagesorter.paths import long_path

    assert long_path("C:\\x\\y.jpg") == "\\\\?\\C:\\x\\y.jpg"
    assert long_path("\\\\server\\share\\y.jpg") == "\\\\?\\UNC\\server\\share\\y.jpg"


def test_windows_ocr_reads_text():
    from imagesorter.selfcheck import text_picture
    from imagesorter.stages import ocr

    try:
        ocr.check(None)
    except ocr.OcrUnavailable as e:  # e.g. no text-recognition language installed
        pytest.skip(str(e))
    text = ocr.windows_ocr(text_picture("Rechnung 4711"))
    assert "4711" in text and "rechnung" in text.lower()


def test_graphics_card_names():
    from imagesorter.ai import runtime

    names = runtime.gpu_names()
    assert isinstance(names, tuple)  # a CI machine may have only a basic display adapter
