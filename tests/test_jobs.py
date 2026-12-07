from imagesorter import jobs
from imagesorter.jobs import Stage
from imagesorter.scanner import add_root, scan_all

from conftest import write


def ok(conn, items):
    return {i.content_id: None for i in items}


def boom(conn, items):
    return {i.content_id: "model crashed" for i in items}


def status(conn, stage):
    return sorted(r[0] for r in conn.execute("SELECT status FROM stage_state WHERE stage=?", (stage,)))


def library(tmp_path, resolver, conn, n=3, guid="vol-e"):
    drive = tmp_path / guid
    for i in range(n):
        write(drive / f"{i}.jpg", f"photo {i}")
    write(drive / "clip.mp4", b"video")
    resolver.plug(guid, drive)
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    return drive


def test_requires_runs_in_order(tmp_path, resolver, conn):
    a = Stage("a", 1, ok)
    b = Stage("b", 1, ok, requires=("a",))
    jobs.set_stages([a, b])
    library(tmp_path, resolver, conn)

    assert jobs.claim(conn, b, 10) == []           # a is not done yet
    assert jobs.run_stage(conn, a).done == 4
    assert jobs.run_stage(conn, b).done == 4


def test_kinds_filter(tmp_path, resolver, conn):
    video_only = Stage("transcript", 1, ok, kinds=("video",))
    jobs.set_stages([video_only])
    library(tmp_path, resolver, conn)
    assert status(conn, "transcript") == ["pending"]


def test_failures_wait_before_retry(tmp_path, resolver, conn):
    bad = Stage("bad", 1, boom, batch_size=10)
    jobs.set_stages([bad])
    library(tmp_path, resolver, conn, n=1)
    stats = jobs.run_stage(conn, bad)
    assert stats.failed == 2  # each item tried once, not three times in a row
    assert jobs.run_stage(conn, bad).failed == 0  # still waiting
    assert status(conn, "bad") == ["pending", "pending"]


def test_failures_retry_then_fail(tmp_path, resolver, conn, monkeypatch):
    monkeypatch.setattr(jobs, "RETRY_DELAY", 0)
    bad = Stage("bad", 1, boom, batch_size=10)
    jobs.set_stages([bad])
    library(tmp_path, resolver, conn, n=1)
    for _ in range(jobs.MAX_ATTEMPTS):
        jobs.run_stage(conn, bad, limit=2)
    assert status(conn, "bad") == ["failed", "failed"]
    assert jobs.claim(conn, bad, 10) == []
    assert jobs.retry_failed(conn) == 2
    assert status(conn, "bad") == ["pending", "pending"]


def test_exception_in_stage_is_recorded(tmp_path, resolver, conn):
    def crash(conn, items):
        raise RuntimeError("CUDA out of memory")

    s = Stage("crash", 1, crash)
    jobs.set_stages([s])
    library(tmp_path, resolver, conn, n=1)
    stats = jobs.run_stage(conn, s)
    assert stats.failed == 2
    err = conn.execute("SELECT error FROM stage_state LIMIT 1").fetchone()[0]
    assert "CUDA out of memory" in err


def test_version_bump_requeues_only_that_stage(tmp_path, resolver, conn):
    a1, b1 = Stage("a", 1, ok), Stage("b", 1, ok)
    jobs.set_stages([a1, b1])
    library(tmp_path, resolver, conn)
    jobs.run_stage(conn, a1)
    jobs.run_stage(conn, b1)

    a2 = Stage("a", 2, ok)
    c1 = Stage("c", 1, ok)  # a brand-new stage
    jobs.set_stages([a2, b1, c1])
    queued = jobs.sync_versions(conn)
    assert queued == {"a": 4, "c": 4}
    assert set(status(conn, "a")) == {"pending"}
    assert set(status(conn, "b")) == {"done"}


def test_offline_files_wait(tmp_path, resolver, conn):
    s = Stage("s", 1, ok)
    jobs.set_stages([s])
    library(tmp_path, resolver, conn, n=2, guid="usb")
    resolver.unplug("usb")
    from imagesorter.volumes import refresh_volumes

    refresh_volumes(conn, resolver)
    assert jobs.run_stage(conn, s).done == 0
    resolver.plug("usb", tmp_path / "usb")
    refresh_volumes(conn, resolver)
    assert jobs.run_stage(conn, s).done == 3


def test_work_items_point_at_real_files(tmp_path, resolver, conn):
    seen = []

    def check(conn, items):
        for i in items:
            with open(i.path, "rb") as f:
                seen.append(f.read())
        return {i.content_id: None for i in items}

    s = Stage("s", 1, check)
    jobs.set_stages([s])
    library(tmp_path, resolver, conn, n=1)
    jobs.run_stage(conn, s)
    assert sorted(seen) == [b"photo 0", b"video"]


def test_ctrl_c_hands_work_back(tmp_path, resolver, conn):
    def interrupted(conn, items):
        raise KeyboardInterrupt

    s = Stage("s", 1, interrupted)
    jobs.set_stages([s])
    library(tmp_path, resolver, conn, n=1)
    try:
        jobs.run_stage(conn, s)
    except KeyboardInterrupt:
        pass
    rows = conn.execute("SELECT status, attempts FROM stage_state").fetchall()
    assert [tuple(r) for r in rows] == [("pending", 0), ("pending", 0)]


def test_late_result_does_not_finish_requeued_items(tmp_path, resolver, conn):
    a = Stage("a", 1, ok)
    jobs.set_stages([a])
    library(tmp_path, resolver, conn, n=1)
    batch = jobs.claim(conn, a, 10)
    assert batch
    # The model was changed while the batch ran: everything goes back to pending.
    conn.execute("UPDATE stage_state SET status='pending', lease_until=NULL WHERE stage='a'")
    jobs.complete(conn, a, {i.content_id: None for i in batch})
    assert status(conn, "a") == ["pending"] * len(batch)
