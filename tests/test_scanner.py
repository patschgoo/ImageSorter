import os
import sys

import pytest

from imagesorter import jobs
from imagesorter.jobs import Stage
from imagesorter.scanner import ScanOptions, add_root, remove_root, scan_all

from conftest import write

NOOP = Stage(name="noop", version=1, run=lambda conn, items: {i.content_id: None for i in items})


def files(conn, status="present"):
    return sorted(r[0] for r in conn.execute("SELECT rel_path FROM files WHERE status=?", (status,)))


def setup_drive(tmp_path, resolver, guid="vol-e"):
    drive = tmp_path / guid
    drive.mkdir()
    resolver.plug(guid, drive)
    return drive


def test_first_scan_finds_media_and_queues_work(tmp_path, resolver, conn):
    jobs.set_stages([NOOP])
    drive = setup_drive(tmp_path, resolver)
    write(drive / "Photos" / "a.jpg", b"aaa")
    write(drive / "Photos" / "2024" / "b.MP4", b"bbb")
    write(drive / "Photos" / "notes.txt", b"not media")
    write(drive / "Photos" / ".hidden.jpg", b"hidden")
    write(drive / "Photos" / "c.jpg.part", b"partial download")
    write(drive / "Photos" / "empty.jpg", b"")

    root_id, created = add_root(conn, resolver, str(drive / "Photos"))
    assert created
    stats = scan_all(conn, resolver)

    assert stats.seen == 2 and stats.added == 2
    assert files(conn) == ["Photos/2024/b.MP4", "Photos/a.jpg"]
    kinds = dict(conn.execute("SELECT rel_path, kind FROM files"))
    assert kinds == {"Photos/a.jpg": "photo", "Photos/2024/b.MP4": "video"}
    assert conn.execute("SELECT COUNT(*) FROM stage_state WHERE stage='noop' AND status='pending'").fetchone()[0] == 2


def test_rescan_unchanged_costs_nothing(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "a.jpg", b"aaa")
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)

    calls = []

    def hasher(path):
        calls.append(path)
        raise AssertionError("unchanged files must not be read again")

    stats = scan_all(conn, resolver, hasher=hasher)
    assert stats.unchanged == 1 and stats.added == 0 and not calls


def test_changed_file_gets_new_content(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    f = write(drive / "a.jpg", b"aaa")
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    old = conn.execute("SELECT content_id FROM files").fetchone()[0]

    write(f, b"edited photo")
    stats = scan_all(conn, resolver)
    new = conn.execute("SELECT content_id FROM files").fetchone()[0]
    assert stats.changed == 1 and old != new
    # The old version is no longer anywhere, so its index entry is dropped.
    assert conn.execute("SELECT COUNT(*) FROM media WHERE content_id=?", (old,)).fetchone()[0] == 0


def test_move_keeps_the_index(tmp_path, resolver, conn):
    jobs.set_stages([NOOP])
    drive = setup_drive(tmp_path, resolver)
    write(drive / "inbox" / "a.jpg", b"aaa")
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    jobs.run_stage(conn, NOOP)

    os.makedirs(drive / "sorted" / "2024")
    os.replace(drive / "inbox" / "a.jpg", drive / "sorted" / "2024" / "renamed.jpg")
    stats = scan_all(conn, resolver)

    assert stats.known_content == 1 and stats.moved == 1 and stats.missing == 0
    assert files(conn) == ["sorted/2024/renamed.jpg"]
    assert files(conn, "missing") == []
    # Nothing to redo: the stage result follows the content.
    assert conn.execute("SELECT status FROM stage_state").fetchall()[0][0] == "done"


def test_duplicate_is_one_media_item(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "DCIM" / "a.jpg", b"same")
    write(drive / "WhatsApp" / "Sent" / "a.jpg", b"same")
    add_root(conn, resolver, str(drive))
    stats = scan_all(conn, resolver)
    assert stats.added == 2 and stats.known_content == 1
    assert conn.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 1


def test_deleted_file_is_marked_missing(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "a.jpg", b"aaa")
    write(drive / "b.jpg", b"bbb")
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    os.remove(drive / "a.jpg")
    stats = scan_all(conn, resolver)
    assert stats.missing == 1
    assert files(conn, "missing") == ["a.jpg"]

    write(drive / "a.jpg", b"aaa")
    os.utime(drive / "a.jpg", ns=(0, conn.execute("SELECT mtime_ns FROM files WHERE rel_path='a.jpg'").fetchone()[0]))
    stats = scan_all(conn, resolver)
    assert stats.returned == 1 and files(conn, "missing") == []


def test_unplugged_drive_stays_searchable(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "a.jpg", b"aaa")
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)

    resolver.unplug("vol-e")
    stats = scan_all(conn, resolver)
    assert stats.roots_offline == 1 and stats.missing == 0
    assert files(conn) == ["a.jpg"]
    assert conn.execute("SELECT is_online FROM volumes").fetchone()[0] == 0


def test_drive_letter_change_is_the_same_drive(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "Photos" / "a.jpg", b"aaa")
    add_root(conn, resolver, str(drive / "Photos"))
    scan_all(conn, resolver)

    # Same drive comes back somewhere else (E: -> F:).
    moved_mount = tmp_path / "F_drive"
    os.replace(drive, moved_mount)
    resolver.plug("vol-e", moved_mount)
    stats = scan_all(conn, resolver)
    assert stats.unchanged == 1 and stats.added == 0 and stats.missing == 0
    assert conn.execute("SELECT last_mount FROM volumes").fetchone()[0] == str(moved_mount)


def test_empty_mount_does_not_wipe_the_index(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "a.jpg", b"aaa")
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    os.remove(drive / "a.jpg")  # looks like an empty mount point
    stats = scan_all(conn, resolver)
    assert stats.missing == 0 and stats.errors
    stats = scan_all(conn, resolver, options=ScanOptions(allow_empty=True))
    assert stats.missing == 1


def test_skips_system_hidden_nomedia_and_cache(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "keep" / "a.jpg", b"a")
    write(drive / "$RECYCLE.BIN" / "b.jpg", b"b")
    write(drive / ".thumbnails" / "c.jpg", b"c")
    write(drive / "WhatsApp" / "Private" / ".nomedia", b"")
    write(drive / "WhatsApp" / "Private" / "d.jpg", b"d")
    write(drive / "ImageSorterData" / "frames" / "e.jpg", b"e")
    add_root(conn, resolver, str(drive))

    stats = scan_all(conn, resolver, options=ScanOptions(exclude=(str(drive / "ImageSorterData"),)))
    assert files(conn) == ["keep/a.jpg"]
    assert stats.skipped_dirs == 4

    stats = scan_all(conn, resolver, options=ScanOptions(honor_nomedia=False, exclude=(str(drive / "ImageSorterData"),)))
    assert "WhatsApp/Private/d.jpg" in files(conn)


def test_unreadable_file_is_reported_not_fatal(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "a.jpg", b"a")
    write(drive / "b.jpg", b"b")
    add_root(conn, resolver, str(drive))

    def hasher(path):
        if path.endswith("b.jpg"):
            raise PermissionError(13, "Access is denied")
        from imagesorter.content_id import content_id
        return content_id(path)

    stats = scan_all(conn, resolver, hasher=hasher)
    assert stats.added == 2 and len(stats.errors) == 1
    row = conn.execute("SELECT content_id, error FROM files WHERE rel_path='b.jpg'").fetchone()
    assert row[0] is None and "denied" in row[1]
    # Next scan tries again.
    stats = scan_all(conn, resolver)
    assert conn.execute("SELECT content_id FROM files WHERE rel_path='b.jpg'").fetchone()[0]


def test_overlapping_roots_and_remove(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "Photos" / "a.jpg", b"a")
    write(drive / "Photos" / "Trip" / "b.jpg", b"b")
    outer, _ = add_root(conn, resolver, str(drive / "Photos"))
    inner, _ = add_root(conn, resolver, str(drive / "Photos" / "Trip"))
    scan_all(conn, resolver)
    assert len(files(conn)) == 2

    remove_root(conn, inner)  # still covered by the outer folder
    assert len(files(conn)) == 2
    remove_root(conn, outer)
    assert files(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 0


def test_add_same_root_twice(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    a, created_a = add_root(conn, resolver, str(drive))
    b, created_b = add_root(conn, resolver, str(drive))
    assert a == b and created_a and not created_b


def test_same_key_twice_skips_one_instead_of_failing(tmp_path, resolver, conn, monkeypatch):
    from imagesorter import scanner
    drive = tmp_path / "vol-k"
    write(drive / "Strasse.jpg", "one")
    write(drive / "Strase.jpg", "two")
    resolver.plug("vol-k", drive)
    add_root(conn, resolver, str(drive))
    # Stand in for Windows' case folding, where "Straße" and "Strasse" share a key.
    orig = scanner.rel_key
    monkeypatch.setattr(scanner, "rel_key", lambda rel: orig(rel).replace("strase", "strasse").replace("Strase", "Strasse"))
    stats = scan_all(conn, resolver)
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    assert any("nearly the same name" in e for e in getattr(stats, "errors", []) or [])


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux allows such names")
def test_a_name_that_is_not_utf8_is_left_out_not_the_whole_folder(tmp_path, resolver, conn):
    drive = setup_drive(tmp_path, resolver)
    write(drive / "ok.jpg", b"ok")
    bad = os.fsencode(drive) + b"/M\xfcnchen.jpg"
    with open(bad, "wb") as f:
        f.write(b"bad name")
    os.mkdir(os.fsencode(drive) + b"/B\xe4der")
    add_root(conn, resolver, str(drive))
    stats = scan_all(conn, resolver)
    assert files(conn) == ["ok.jpg"] and stats.added == 1
    assert len(stats.errors) == 1 and "Rename it" in stats.errors[0] and "and 1 more" in stats.errors[0]
    stats.errors[0].encode("utf-8")                         # can be shown

    os.rename(bad, os.fsencode(drive / "München.jpg"))      # renamed: added at the next check
    scan_all(conn, resolver)
    assert files(conn) == ["München.jpg", "ok.jpg"]
