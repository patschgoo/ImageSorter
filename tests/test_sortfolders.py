"""Sort folders: preview, moves with sidecars and families, the index following, undo, redo, copies,
links, crash recovery and what is left alone."""

from __future__ import annotations

import json
import os

import pytest

from imagesorter import sortfolders as sf
from imagesorter.scanner import add_root, scan_all

from test_app import call, make_photo, server, wait_idle  # noqa: F401 - the server fixture


def _date(conn, name, when, source="exif"):
    for (cid,) in conn.execute("SELECT content_id FROM files WHERE name=?", (name,)).fetchall():
        conn.execute("UPDATE media SET taken_sort=?, taken_local=?, time_source=? WHERE content_id=?",
                     (when, when, source, cid))


class _Lib:
    """The index connection, with the library folder and its root id."""

    def __init__(self, conn, lib, root_id, resolver=None):
        self.conn, self.lib, self.root_id, self.resolver = conn, lib, root_id, resolver

    def __getattr__(self, name):
        return getattr(self.conn, name)


@pytest.fixture
def lib(tmp_path, resolver, conn):
    lib = tmp_path / "lib"
    make_photo(lib / "Handy 2023" / "IMG_1.jpg", color=(1, 2, 3))
    (lib / "Handy 2023" / "IMG_1.xmp").write_text("<x/>")
    (lib / "Handy 2023" / "IMG_1.jpg.json").write_text("{}")
    make_photo(lib / "Handy 2023" / "IMG_1.png", color=(1, 2, 4))        # same stem: stays with IMG_1.jpg
    make_photo(lib / "Neuer Ordner" / "DSC_0012.jpg", color=(5, 6, 7))
    make_photo(lib / "misc" / "scan.jpg", color=(9, 9, 9))
    make_photo(lib / "2024" / "2024-09" / "ok.jpg", color=(3, 3, 3))      # already in place
    make_photo(lib / "2024" / "2024-09" / "DSC_0012.jpg", color=(8, 8, 1))  # takes the name
    make_photo(lib / "Phone uploads" / "Pixel" / "up.jpg", color=(4, 4, 4))
    make_photo(lib / "LR" / "old.jpg", color=(7, 7, 7))
    (lib / "LR" / "Catalog.lrcat").write_text("x")
    resolver.plug("vol", lib)
    root_id, _ = add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    _date(conn, "IMG_1.jpg", "2023-04-05T10:00:00")
    _date(conn, "IMG_1.png", "2023-04-05T10:00:01")
    _date(conn, "DSC_0012.jpg", "2024-09-14T16:30:00")   # both DSC_0012: same date
    _date(conn, "ok.jpg", "2024-09-01T08:00:00")
    _date(conn, "up.jpg", "2024-09-02T08:00:00")
    _date(conn, "old.jpg", "2024-09-02T08:00:00")
    return _Lib(conn, lib, root_id, resolver)


def _files(lib):
    return sorted(p.relative_to(lib).as_posix() for p in lib.rglob("*") if p.is_file())


def test_preview_changes_nothing_and_plans_well(lib):
    before = _files(lib.lib)
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month"}))
    assert _files(lib.lib) == before
    by_src = {m["src"]: m["dst"] for m in p["moves"]}
    assert by_src["Handy 2023/IMG_1.jpg"] == "2023/2023-04/IMG_1.jpg"
    assert by_src["Handy 2023/IMG_1.png"] == "2023/2023-04/IMG_1.png"
    assert by_src["Handy 2023/IMG_1.xmp"] == "2023/2023-04/IMG_1.xmp"            # sidecars go along
    assert by_src["Handy 2023/IMG_1.jpg.json"] == "2023/2023-04/IMG_1.jpg.json"
    assert by_src["Neuer Ordner/DSC_0012.jpg"] == "2024/2024-09/DSC_0012 (2).jpg"  # never over another file
    assert by_src["misc/scan.jpg"] == "No date/scan.jpg"
    assert not any(s.startswith(("Phone uploads/", "LR/", "2024/2024-09/ok")) for s in by_src)
    c = p["counts"]
    assert c["move"] == 4 and c["sidecars"] == 2 and c["renamed"] == 1 and c["left_alone"] == 2
    assert sf.preview(p)["after"]


def test_run_undo_redo_keep_the_index(lib, tmp_path):
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month", "words": {"no_date": "Ohne Datum"}}))
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    run_id = s.run(lib, p, wait=True)
    assert s.snapshot()["phase"] == "done"
    after = _files(lib.lib)
    assert "2023/2023-04/IMG_1.xmp" in after and "Ohne Datum/scan.jpg" in after
    assert not (lib.lib / "Handy 2023").exists() and not (lib.lib / "misc").exists()   # empty folders went
    assert "Phone uploads/Pixel/up.jpg" in after and "LR/old.jpg" in after
    row = lib.execute("SELECT rel_path, status FROM files WHERE name='IMG_1.jpg'").fetchone()
    assert tuple(row) == ("2023/2023-04/IMG_1.jpg", "present")
    journal = (tmp_path / "data" / "sort-history" / f"run-{run_id}.jsonl").read_text().splitlines()
    assert json.loads(journal[0])["op"] == "run" and any('"op": "done"' in line for line in journal)
    assert sf.runs(lib)[0]["state"] == "done"

    s.undo(lib, run_id, wait=True)
    assert s.snapshot()["phase"] == "undone"
    assert "Handy 2023/IMG_1.xmp" in _files(lib.lib) and "misc/scan.jpg" in _files(lib.lib)
    assert not (lib.lib / "2023").exists()                   # the folders it made are gone again
    assert lib.execute("SELECT rel_path FROM files WHERE name='IMG_1.jpg'").fetchone()[0] == "Handy 2023/IMG_1.jpg"

    s.redo(lib, run_id, wait=True)
    assert "2023/2023-04/IMG_1.jpg" in _files(lib.lib)
    d = sf.run_detail(lib, run_id)
    assert d["run"]["state"] == "done" and d["total"] >= 6
    assert sf.find_file(lib, "DSC_0012")[0]["dst"].endswith("DSC_0012 (2).jpg")
    assert "from,to" in sf.csv_of(lib, run_id).splitlines()[0].replace("run,", "")


def test_undo_leaves_what_changed_since(lib, tmp_path):
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month"}))
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    run_id = s.run(lib, p, wait=True)
    moved = lib.lib / "No date" / "scan.jpg"
    os.rename(moved, lib.lib / "mine.jpg")                    # the user moved it after the run
    s.undo(lib, run_id, wait=True)
    assert s.snapshot()["kept"] == 1
    assert (lib.lib / "mine.jpg").is_file() and not (lib.lib / "misc" / "scan.jpg").exists()
    assert (lib.lib / "Handy 2023" / "IMG_1.jpg").is_file()


def test_copy_and_links(lib, tmp_path):
    out = tmp_path / "sorted"
    with pytest.raises(sf.SortError):
        sf.plan(lib, lib.root_id, sf.Options.from_body({"mode": "copy", "target": str(lib.lib / "x")}))
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month", "mode": "copy", "target": str(out)}))
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    before = _files(lib.lib)
    run_id = s.run(lib, p, wait=True)
    assert _files(lib.lib) == before                           # the library is as it was
    assert (out / "2023" / "2023-04" / "IMG_1.xmp").is_file() and (out / "2024" / "2024-09" / "ok.jpg").is_file()
    assert not list(out.rglob("*" + sf.PART))
    # The same again adds nothing: everything is there already.
    p2 = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month", "mode": "copy", "target": str(out)}))
    assert p2["moves"] == []
    (out / "2024" / "2024-09" / "ok.jpg").write_bytes(b"changed")     # a copy changed since: kept on undo
    s.undo(lib, run_id, wait=True)
    assert _files(out) == ["2024/2024-09/ok.jpg"] and _files(lib.lib) == before

    links = tmp_path / "links"
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month", "mode": "link", "target": str(links)}))
    run_id = s.run(lib, p, wait=True)
    assert os.path.samefile(links / "2023" / "2023-04" / "IMG_1.jpg", lib.lib / "Handy 2023" / "IMG_1.jpg")
    s.undo(lib, run_id, wait=True)
    assert _files(links) == [] and _files(lib.lib) == before


def test_recover_after_a_crash(lib, tmp_path):
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month"}))
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    s._start = lambda *a, **k: None                           # the power goes before the thread starts...
    run_id = s.run(lib, p)
    first = lib.execute("SELECT * FROM sort_moves WHERE run_id=? AND seq=0", (run_id,)).fetchone()
    (lib.lib / first["dst"]).parent.mkdir(parents=True, exist_ok=True)
    os.rename(lib.lib / first["src"], lib.lib / first["dst"])   # ...right after the first file moved
    assert sf.recover(lib) == 1
    states = dict(lib.execute("SELECT seq, state FROM sort_moves WHERE run_id=? AND seq>=0", (run_id,)).fetchall())
    assert states[0] == "done" and set(list(states.values())[1:]) == {"skipped"}
    assert sf.runs(lib)[0]["state"] == "stopped"
    s2 = sf.Sorter(tmp_path / "data" / "index.sqlite")
    s2.undo(lib, run_id, wait=True)
    assert (lib.lib / first["src"]).is_file()


def test_events_and_rename(lib, monkeypatch):
    monkeypatch.setattr(sf.events_mod, "find", lambda conn: [{
        "kind": "trip", "hidden": False, "start": "2023-04-03T09:00:00", "title": "Lisbon: and Porto",
        "_items": [lib.execute("SELECT content_id FROM files WHERE name='IMG_1.jpg'").fetchone()[0]]}])
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "event", "rename": True}))
    by_src = {m["src"]: m["dst"] for m in p["moves"]}
    assert by_src["Handy 2023/IMG_1.jpg"] == "2023/2023-04-03 Lisbon_ and Porto/2023-04-05 10.00.00.jpg"
    assert by_src["Handy 2023/IMG_1.xmp"] == "2023/2023-04-03 Lisbon_ and Porto/2023-04-05 10.00.00.xmp"
    assert by_src["Handy 2023/IMG_1.jpg.json"].endswith("/2023-04-05 10.00.00.jpg.json")


def test_api(server):
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    st = call(server, "GET", "/api/sort")[1]
    assert st["roots"][0]["writable"] is True and st["runs"] == []
    root_id = st["roots"][0]["id"]
    pv = call(server, "POST", "/api/sort/preview", {"root_id": root_id, "layout": "month"})[1]
    assert pv["counts"]["move"] == 2 and pv["key"]
    r = call(server, "POST", "/api/sort/run", {"key": pv["key"]})[1]
    run_id = r["run_id"]
    for _ in range(100):
        if call(server, "GET", "/api/sort")[1]["state"]["phase"] == "done":
            break
        import time
        time.sleep(0.05)
    assert (server.lib / "No date").is_dir()
    d = call(server, "GET", f"/api/sort/runs/{run_id}")[1]
    assert d["run"]["state"] == "done" and len(d["moves"]) == 2
    assert call(server, "POST", f"/api/sort/runs/{run_id}/undo", {})[0] == 200
    for _ in range(100):
        if call(server, "GET", "/api/sort")[1]["state"]["phase"] == "undone":
            break
        import time
        time.sleep(0.05)
    assert (server.lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg").is_file()
    status, body, _ = call(server, "GET", f"/api/sort/runs/{run_id}/csv")
    assert status == 200 and b"IMG_20240501_123045" in body


def test_keep_sorted_takes_only_new_dated_files(lib, tmp_path):
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    sf.set_keep(lib.conn, lib.root_id, sf.Options.from_body({"layout": "month"}).to_json())
    assert sf.keep_sorted(lib.conn, s) is None                 # nothing new since it was turned on
    make_photo(lib.lib / "inbox" / "new.jpg", color=(11, 12, 13))
    scan_all(lib.conn, lib.resolver)
    _date(lib.conn, "new.jpg", "2024-10-01T12:00:00")
    assert sf.keep_sorted(lib.conn, s) is None                 # its date is not read yet: it waits
    cid = lib.execute("SELECT content_id FROM files WHERE name='new.jpg'").fetchone()[0]
    lib.execute("UPDATE stage_state SET status='done' WHERE content_id=? AND stage='metadata'",
                (cid,))
    run_id = sf.keep_sorted(lib.conn, s)
    s._thread.join()
    assert run_id and (lib.lib / "2024" / "2024-10" / "new.jpg").is_file()
    assert (lib.lib / "Handy 2023" / "IMG_1.jpg").is_file()     # older files are never touched by it
    assert sf.runs(lib.conn)[0]["auto"] is True


def test_phone_sees_the_history(server):
    import imagesorter.server as server_mod
    paths = [p for m, p, _ in server_mod.PHONE_ROUTES if "sort" in p]
    assert paths == [r"/api/sort", r"/api/sort/runs/(\d+)", r"/api/sort/runs/(\d+)/undo", r"/api/sort/runs/(\d+)/redo"]


def test_exact_copies_stay_and_undo_leaves_no_empty_folders(tmp_path, resolver, conn):
    lib = tmp_path / "lib"
    for i, folder in enumerate(("a", "b", "c")):
        make_photo(lib / folder / "one.jpg", color=(1, 2, 3))                     # three times the same file
        make_photo(lib / folder / f"own{i}.jpg", color=(9, i, 3))
    resolver.plug("vol", lib)
    root_id, _ = add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    for name, when in (("one.jpg", "2023-04-05"), ("own0.jpg", "2023-04-06"), ("own1.jpg", "2023-05-06"), ("own2.jpg", "2024-05-06")):
        _date(conn, name, when + "T10:00:00")
    before = sorted(p.relative_to(lib).as_posix() for p in lib.rglob("*"))
    p = sf.plan(conn, root_id, sf.Options.from_body({"layout": "month"}))
    assert p["counts"]["same"] == 2 and p["counts"]["renamed"] == 0
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    run = s.run(conn, p, wait=True)
    assert _files(lib) == ["2023/2023-04/one.jpg", "2023/2023-04/own0.jpg", "2023/2023-05/own1.jpg",
                           "2024/2024-05/own2.jpg", "b/one.jpg", "c/one.jpg"]
    s.undo(conn, run, wait=True)
    assert sorted(p.relative_to(lib).as_posix() for p in lib.rglob("*")) == before    # folders too


def _folders(top):
    return sorted(p.relative_to(top).as_posix() for p in top.rglob("*") if p.is_dir())


def test_undo_takes_every_folder_it_made_away(lib, tmp_path):
    """A year with several months was looked at once, while it was not empty yet, and stayed."""
    for name, when in (("scan.jpg", "2022-01-05"), ("DSC_0012.jpg", "2022-02-05"), ("IMG_1.jpg", "2022-03-05")):
        _date(lib, name, when + "T10:00:00")
    before = _folders(lib.lib)
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    run_id = s.run(lib, sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month"})), wait=True)
    assert {"2022", "2022/2022-01", "2022/2022-02", "2022/2022-03"} <= set(_folders(lib.lib))
    s.undo(lib, run_id, wait=True)
    assert _folders(lib.lib) == before


def test_remove_if_empty_looks_at_a_parent_again(tmp_path):
    for d in ("2024/2024-01", "2024/2024-02", "2024/2024-03", "2025/2025-01"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "2025" / "mine.txt").write_text("x")
    gone = sf._remove_if_empty([str(p) for p in tmp_path.rglob("*") if p.is_dir()], str(tmp_path))
    assert _folders(tmp_path) == ["2025"] and len(gone) == 5


def test_a_full_drive_stops_the_copy_and_leaves_no_half_files(lib, tmp_path, monkeypatch):
    import errno

    out = tmp_path / "sorted"
    real, n = sf.shutil.copyfile, []

    def copyfile(src, dst, **kw):
        n.append(dst)
        if len(n) > 2:
            open(dst, "wb").close()                              # Windows leaves the empty file there
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(src, dst, **kw)

    monkeypatch.setattr(sf.shutil, "copyfile", copyfile)
    p = sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month", "mode": "copy", "target": str(out)}))
    assert sf.preview(p)["free"] > 0
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    run_id = s.run(lib, p, wait=True)
    assert len(n) == 3 and s.snapshot()["phase"] == "stopped"     # it did not try the rest one by one
    run = sf.runs(lib)[0]
    assert run["counts"]["full"] and run["counts"]["skipped"] == run["counts"]["move"] - run["counts"]["done"]
    assert not list(out.rglob("*" + sf.PART))
    skipped = lib.execute("SELECT dst FROM sort_moves WHERE run_id=? AND state='skipped' AND seq>=0", (run_id,)).fetchone()[0]
    part = out / (skipped + sf.PART)                              # left behind by 0.17.1
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(b"")
    s.undo(lib, run_id, wait=True)
    assert not part.exists()


@pytest.mark.parametrize("mode", ["copy", "link"])
def test_undo_removes_read_only_copies_too(lib, tmp_path, mode):
    original = lib.lib / "misc" / "scan.jpg"
    os.chmod(original, 0o444)
    out = tmp_path / "sorted"
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    run_id = s.run(lib, sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month", "mode": mode, "target": str(out)})), wait=True)
    assert (out / "No date" / "scan.jpg").is_file()
    s.undo(lib, run_id, wait=True)
    assert _files(out) == [] and _folders(out) == []
    assert not os.access(original, os.W_OK) or os.stat(original).st_mode & 0o222 == 0
    os.chmod(original, 0o644)


def test_folders_are_known_after_a_crash(lib, tmp_path, monkeypatch):
    """The folders were only written down at the end of a run, so after a kill undo left them."""
    before = _folders(lib.lib)
    s = sf.Sorter(tmp_path / "data" / "index.sqlite")
    monkeypatch.setattr(s, "_guard", lambda fn, run_id, *a: None)
    run_id = s.run(lib, sf.plan(lib, lib.root_id, sf.Options.from_body({"layout": "month"})), wait=True)
    monkeypatch.undo()
    real, n = sf._do_one, []

    def killed(*a):
        n.append(1)
        if len(n) > 3:
            raise KeyboardInterrupt
        return real(*a)

    monkeypatch.setattr(sf, "_do_one", killed)
    with pytest.raises(KeyboardInterrupt):
        s._forward(run_id, "running")
    monkeypatch.undo()
    assert sf.recover(lib) == 1
    s.undo(lib, run_id, wait=True)
    assert _folders(lib.lib) == before


def test_links_need_a_drive_that_has_them(lib, tmp_path, monkeypatch):
    def no_links(*_a, **_k):
        raise OSError(1, "Incorrect function")

    monkeypatch.setattr(sf.os, "link", no_links)
    with pytest.raises(sf.SortError, match="cannot hold links"):
        sf.plan(lib, lib.root_id, sf.Options.from_body({"mode": "link", "target": str(tmp_path / "links")}))
    assert list((tmp_path / "links").iterdir()) == []
