"""The bin folder on USB sticks and memory cards, and Clean up's old screenshots and downloads
and copies by drive. No real Recycle Bin: trash.method / to_bin are replaced."""

from __future__ import annotations

import os

import pytest

from imagesorter import jobs, trash
from imagesorter.stages import metadata, origin, thumbs

from conftest import needs_exiftool
from test_app import call, make_photo, server, wait_idle  # noqa: F401 - the server fixture


def _ids(srv, q=""):
    return [i["id"] for i in call(srv, "GET", f"/api/media?limit=200{q}")[1]["items"]]


def test_bin_folder_keeps_folders_and_is_not_indexed_again(server, monkeypatch):
    monkeypatch.setattr(trash, "method", lambda path: "drive_bin")
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    before = _ids(server)
    target = next(i for i in before
                  if "Camera" in call(server, "GET", f"/api/media/{i}")[1]["files"][0]["path"])
    r = call(server, "POST", "/api/trash", {"ids": [target]})[1]
    assert r == {"moved": 1, "to_drive_bin": 1, "failed": []}
    binned = server.lib / "bin" / "DCIM" / "Camera" / "IMG_20240501_123045.jpg"
    assert binned.is_file() and not (server.lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg").exists()
    assert (server.lib / "bin" / ".imagesorter-bin").is_file() and (server.lib / "bin" / "README.txt").is_file()
    assert target not in _ids(server)

    # A new scan does not take the bin folder for photos.
    call(server, "POST", "/api/index/start", {})
    wait_idle(server.indexer)
    assert target not in _ids(server)

    listing = call(server, "GET", "/api/drive-bin")[1]
    assert len(listing["items"]) == 1 and listing["items"][0]["was"] == "DCIM/Camera/IMG_20240501_123045.jpg"
    assert listing["drives"][0]["count"] == 1 and listing["items"][0]["online"] is True
    assert call(server, "GET", "/api/cleanup?kind=series")[1]["counts"]["bin"] == 1

    # Put back: where it was, and in the library again.
    bid = listing["items"][0]["id"]
    r = call(server, "POST", "/api/drive-bin/restore", {"ids": [bid]})[1]
    assert r["restored"] == 1 and (server.lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg").is_file()
    assert target in _ids(server) and call(server, "GET", "/api/drive-bin")[1]["items"] == []

    # Away again, then deleted for good.
    call(server, "POST", "/api/trash", {"ids": [target]})
    bid = call(server, "GET", "/api/drive-bin")[1]["items"][0]["id"]
    assert call(server, "POST", "/api/drive-bin/delete", {"ids": ["x"]})[0] == 400
    r = call(server, "POST", "/api/drive-bin/delete", {"ids": [bid]})[1]
    assert r["deleted"] == 1 and not binned.exists()
    assert call(server, "GET", "/api/drive-bin")[1]["items"] == []


def test_bin_folder_name_and_safety(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "tool.exe").write_bytes(b"x")          # someone else's bin folder
    make_photo(tmp_path / "DCIM" / "a.jpg")
    rel = trash.to_drive_bin(str(tmp_path), "DCIM/a.jpg")
    assert rel == "ImageSorter bin/DCIM/a.jpg" and (tmp_path / "ImageSorter bin" / ".imagesorter-bin").is_file()
    # The same name again gets a number; putting back into a taken name too.
    make_photo(tmp_path / "DCIM" / "a.jpg")
    assert trash.to_drive_bin(str(tmp_path), "DCIM/a.jpg") == "ImageSorter bin/DCIM/a (2).jpg"
    make_photo(tmp_path / "DCIM" / "a.jpg")
    assert trash.restore_from_drive_bin(str(tmp_path), rel, "DCIM/a.jpg") == "DCIM/a (2).jpg"
    # Deleting for good only ever happens inside the bin folder.
    with pytest.raises(trash.TrashError):
        trash.delete_for_good(str(tmp_path), "DCIM/a.jpg")
    with pytest.raises(trash.TrashError):
        trash.delete_for_good(str(tmp_path), "bin/../DCIM/a.jpg")
    assert (tmp_path / "DCIM" / "a.jpg").is_file()
    trash.delete_for_good(str(tmp_path), "ImageSorter bin/DCIM/a (2).jpg")
    assert not (tmp_path / "ImageSorter bin" / "DCIM" / "a (2).jpg").exists()


@needs_exiftool
def test_old_screenshots_and_downloads(server, monkeypatch):
    jobs.set_stages([metadata.STAGE, origin.STAGE, thumbs.STAGE])
    make_photo(server.lib / "Screenshots" / "Screenshot_20200501-101010.png", color=(1, 200, 3))
    make_photo(server.lib / "Screenshots" / "Screenshot_20200502-101010.png", color=(200, 1, 3))
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    r = call(server, "GET", "/api/cleanup?kind=old")[1]
    assert r["counts"]["old"] == 2 and r["groups"][0]["made"] == "screenshot" and len(r["groups"][0]["items"]) == 2
    ids = call(server, "GET", "/api/cleanup/old-ids?made=screenshot")[1]["ids"]
    assert len(ids) == 2
    call(server, "POST", "/api/favorite", {"ids": ids[:1], "on": True})      # a star keeps one out
    assert call(server, "GET", "/api/cleanup?kind=old")[1]["counts"]["old"] == 1
    assert call(server, "GET", "/api/cleanup/old-ids?made=nope")[0] == 400


def test_copies_by_drive_and_putting_one_drive_away(server, resolver, tmp_path, monkeypatch):
    backup = tmp_path / "usb"
    make_photo(backup / "Backup" / "IMG_20240501_123045.jpg")      # the same bytes as on the phone drive
    resolver.plug("usb", backup, serial="BEEF0001")
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    call(server, "POST", "/api/roots", {"path": str(backup)})
    wait_idle(server.indexer)
    r = call(server, "GET", "/api/cleanup?kind=copies")[1]
    assert r["counts"]["copies"] == 1 and len(r["drives"]) == 2
    usb = next(d for d in r["drives"] if d["count"] == 1 and "usb" in d["drive"].lower() or d["drive"].endswith("usb"))
    assert call(server, "GET", f"/api/cleanup?kind=copies&drive={usb['volume_id']}")[1]["listed"] == 1

    gone = []
    monkeypatch.setattr(trash, "method", lambda path: "recycle")
    monkeypatch.setattr(trash, "to_bin", lambda path: (gone.append(path), os.remove(path)))
    r = call(server, "POST", "/api/cleanup/drive-copies", {"volume_id": usb["volume_id"]})[1]
    assert r["moved"] == 1 and gone == [str(backup / "Backup" / "IMG_20240501_123045.jpg")]
    assert (server.lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg").is_file()
    # Nothing left to put away: the last copy stays.
    r = call(server, "POST", "/api/cleanup/drive-copies", {"volume_id": usb["volume_id"]})[1]
    assert r["moved"] == 0
