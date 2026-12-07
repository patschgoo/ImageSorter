"""A drive or NAS share unplugged in the middle of a scan or an indexing step: its files wait
for the drive instead of being marked failed, missing or unreadable."""

import time

from conftest import write

from imagesorter import jobs
from imagesorter.indexer import Indexer
from imagesorter.jobs import Stage
from imagesorter.scanner import add_root, scan_all


def wait_idle(indexer, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if not indexer.is_running():
            return indexer.snapshot()
        time.sleep(0.02)
    raise AssertionError("indexer did not finish")


def wait_for(cond, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("condition not met")


def statuses(conn, stage="s"):
    return dict(conn.execute("SELECT status, COUNT(*) FROM stage_state WHERE stage=? GROUP BY status", (stage,)))


def drive_with_photos(tmp_path, resolver, conn, n=6, guid="usb"):
    drive = tmp_path / guid
    for i in range(n):
        write(drive / "Photos" / f"{i}.jpg", f"photo {i}")
    resolver.plug(guid, drive)
    add_root(conn, resolver, str(drive))
    return drive


def ok(conn, items):
    return {i.content_id: None for i in items}


# -- indexing steps ------------------------------------------------------------

def test_step_hands_back_files_of_an_unplugged_drive(tmp_path, resolver, conn):
    jobs.set_stages([Stage("s", 1, ok)])
    drive_with_photos(tmp_path, resolver, conn)
    scan_all(conn, resolver)

    calls = []

    def flaky(conn, items):
        calls.append(len(items))
        if len(calls) == 1:
            return {i.content_id: None for i in items}
        resolver.unplug("usb")                         # pulled out during the second batch
        return {i.content_id: "No such file or directory" for i in items}

    s = Stage("s", 1, flaky, batch_size=2)
    jobs.set_stages([s])
    rs = jobs.run_stage(conn, s, resolver=resolver)
    assert (rs.done, rs.failed, rs.waiting) == (2, 0, 2)
    assert len(rs.gone_volumes) == 1
    assert statuses(conn) == {"done": 2, "pending": 4}
    # no attempt was used up and no error kept
    assert tuple(conn.execute("SELECT MAX(attempts), MAX(error) FROM stage_state WHERE status='pending'").fetchone()) == (0, None)
    assert conn.execute("SELECT is_online FROM volumes").fetchone()[0] == 0
    assert len(calls) == 2                             # the step did not keep trying the missing drive

    resolver.plug("usb", tmp_path / "usb")
    from imagesorter.volumes import refresh_volumes

    refresh_volumes(conn, resolver)
    rs = jobs.run_stage(conn, Stage("s", 1, ok), resolver=resolver)
    assert rs.done == 4 and statuses(conn) == {"done": 6}


def test_step_whose_whole_batch_raises_waits_too(tmp_path, resolver, conn):
    def crash(conn, items):
        resolver.unplug("usb")
        raise OSError("The network path was not found")

    s = Stage("s", 1, crash)
    jobs.set_stages([s])
    drive_with_photos(tmp_path, resolver, conn, n=3)
    scan_all(conn, resolver)
    rs = jobs.run_stage(conn, s, resolver=resolver)
    assert (rs.failed, rs.waiting) == (0, 3)
    assert statuses(conn) == {"pending": 3}


def test_real_failures_on_a_connected_drive_still_count(tmp_path, resolver, conn):
    s = Stage("s", 1, lambda conn, items: {i.content_id: "broken file" for i in items})
    jobs.set_stages([s])
    drive_with_photos(tmp_path, resolver, conn, n=2)
    scan_all(conn, resolver)
    rs = jobs.run_stage(conn, s, resolver=resolver)
    assert (rs.failed, rs.waiting) == (2, 0)
    assert conn.execute("SELECT is_online FROM volumes").fetchone()[0] == 1


def test_other_drives_go_on(tmp_path, resolver, conn):
    def flaky(conn, items):
        if any(i.path.startswith(str(tmp_path / "nas")) for i in items):
            resolver.unplug("nas")
        return {i.content_id: (None if i.path.startswith(str(tmp_path / "usb")) else "gone") for i in items}

    s = Stage("s", 1, flaky, batch_size=1)
    jobs.set_stages([s])
    drive_with_photos(tmp_path, resolver, conn, n=2, guid="usb")
    nas = tmp_path / "nas"
    for i in range(3):
        write(nas / f"n{i}.jpg", f"nas {i}")
    resolver.plug("nas", nas)
    add_root(conn, resolver, str(nas))
    scan_all(conn, resolver)
    rs = jobs.run_stage(conn, s, resolver=resolver)
    assert rs.done == 2 and rs.failed == 0 and rs.waiting == 1
    assert statuses(conn) == {"done": 2, "pending": 3}


# -- scanning ----------------------------------------------------------------

def test_scan_keeps_what_it_read_when_the_drive_goes(tmp_path, resolver, conn):
    jobs.set_stages([Stage("s", 1, ok)])
    drive_with_photos(tmp_path, resolver, conn, n=4)
    scan_all(conn, resolver)
    for i in range(4, 8):
        write(tmp_path / "usb" / "Photos" / f"{i}.jpg", f"photo {i}")

    from imagesorter.content_id import content_id

    read = []

    def hasher(path):
        if len(read) == 2:
            resolver.unplug("usb")
        if "usb" not in resolver.mounts:
            raise OSError(2, "No such file or directory")
        read.append(path)
        return content_id(path)

    stats = scan_all(conn, resolver, hasher=hasher)
    assert stats.added == 2 and stats.missing == 0 and stats.roots_offline == 1
    assert stats.errors == []
    assert any("disconnected during the scan" in n for n in stats.notes)
    rows = conn.execute("SELECT status, error FROM files").fetchall()
    assert len(rows) == 6 and all(r["status"] == "present" and r["error"] is None for r in rows)
    assert conn.execute("SELECT is_online FROM volumes").fetchone()[0] == 0

    resolver.plug("usb", tmp_path / "usb")
    stats = scan_all(conn, resolver)
    assert stats.added == 2 and stats.unchanged == 6
    assert conn.execute("SELECT COUNT(*) FROM files WHERE status='present'").fetchone()[0] == 8


def test_scan_does_not_mark_files_missing_when_folders_vanish(tmp_path, resolver, conn, monkeypatch):
    drive = drive_with_photos(tmp_path, resolver, conn, n=3)
    write(drive / "More" / "x.jpg", b"more")
    scan_all(conn, resolver)

    from imagesorter import scanner

    real = scanner.os.scandir
    calls = []

    def scandir(path):
        calls.append(path)
        if len(calls) == 2:            # the drive goes after the first folder
            resolver.unplug("usb")
        if "usb" not in resolver.mounts:
            raise OSError(5, "Input/output error")
        return real(path)

    monkeypatch.setattr(scanner.os, "scandir", scandir)
    stats = scan_all(conn, resolver)
    assert stats.missing == 0 and stats.errors == [] and stats.roots_offline == 1
    assert conn.execute("SELECT COUNT(*) FROM files WHERE status='present'").fetchone()[0] == 4


# -- the app's indexer ---------------------------------------------------------

def test_indexer_waits_for_the_drive_and_goes_on_when_it_is_back(tmp_path, resolver, conn):
    unplug = {"now": True}

    def step(conn, items):
        if unplug["now"]:
            unplug["now"] = False
            resolver.unplug("usb")
            return {i.content_id: "cannot open file" for i in items}
        return {i.content_id: None for i in items}

    jobs.set_stages([Stage("s", 1, step)])
    drive_with_photos(tmp_path, resolver, conn, n=3)
    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    ix.WATCH_EVERY_S = 0.05
    ix.start()
    snap = wait_idle(ix)
    assert snap["summary"]["s"] == {"done": 0, "failed": 0, "waiting": 3}
    assert any("was disconnected during indexing" in p for p in snap["problems"])
    assert statuses(conn) == {"pending": 3}
    assert ix.waiting_drives()

    resolver.plug("usb", tmp_path / "usb")
    wait_for(lambda: statuses(conn) == {"done": 3})
    wait_idle(ix)
    wait_for(lambda: not ix.waiting_drives())


def test_pausing_stops_waiting_for_the_drive(tmp_path, resolver, conn):
    def step(conn, items):
        resolver.unplug("usb")
        return {i.content_id: "cannot open file" for i in items}

    jobs.set_stages([Stage("s", 1, step)])
    drive_with_photos(tmp_path, resolver, conn, n=2)
    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    ix.WATCH_EVERY_S = 0.05
    ix.start()
    wait_idle(ix)
    assert ix.waiting_drives()
    ix.stop()
    wait_for(lambda: not ix.waiting_drives())
    resolver.plug("usb", tmp_path / "usb")
    time.sleep(0.3)
    assert not ix.is_running()
    assert statuses(conn) == {"pending": 2}

