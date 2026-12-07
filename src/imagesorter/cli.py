"""Command line: imagesorter add-root / scan / run / status / inspect."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from imagesorter import __version__, jobs
from imagesorter.content_id import content_id
from imagesorter.db import connect, get_setting, set_setting, transaction
from imagesorter.filenames import classify, parse_name
from imagesorter.indexer import scan_options
from imagesorter.paths import default_data_dir, rel_key
from imagesorter.scanner import ScanOptions, ScanStats, add_root, remove_root, scan_all, scan_root
from imagesorter.volumes import default_resolver, describe, refresh_volumes

SETTINGS = {
    "exiftool": "Full path to exiftool.exe if it is not on PATH",
    "honor_nomedia": "Skip Android folders that contain a .nomedia file (yes/no, default yes)",
    "skip_cloud_only": "Skip OneDrive/Dropbox files that are not downloaded (yes/no, default yes)",
    "ffmpeg": "Full path to ffmpeg.exe (optional; a built-in copy is used otherwise)",
}


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


class App:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.db_path = data_dir / "index.sqlite"
        self.conn = connect(self.db_path)
        self.resolver = default_resolver()

    def scan_options(self, allow_empty: bool = False) -> ScanOptions:
        return scan_options(self.conn, self.data_dir, allow_empty)


def _print_scan(stats: ScanStats) -> None:
    print(
        f"Found {stats.seen:,} photos and videos: {stats.added:,} new, {stats.changed:,} changed, "
        f"{stats.unchanged:,} unchanged."
    )
    extras = []
    if stats.known_content:
        extras.append(f"{stats.known_content:,} were copies or moves of files already indexed")
    if stats.moved:
        extras.append(f"{stats.moved:,} old paths dropped because the file moved")
    if stats.returned:
        extras.append(f"{stats.returned:,} came back")
    if stats.missing:
        extras.append(f"{stats.missing:,} are gone (kept in the index as missing)")
    if stats.cloud_only:
        extras.append(f"{stats.cloud_only:,} cloud-only files skipped (not downloaded)")
    for e in extras:
        print("  " + e)
    if stats.roots_offline:
        print(f"{stats.roots_offline} folder(s) on drives that are not connected were left as they were.")
    for n in stats.notes:
        print("  " + n)
    if stats.errors:
        print(f"{len(stats.errors)} problem(s):")
        for e in stats.errors[:20]:
            print("  " + e)
        if len(stats.errors) > 20:
            print(f"  ... and {len(stats.errors) - 20} more")


def _scan_progress():
    last = [0.0]

    def report(stats: ScanStats, rel: str) -> None:
        t = time.monotonic()
        if t - last[0] >= 1.0:
            last[0] = t
            line = f"  {stats.seen:,} found, {stats.added + stats.changed:,} fingerprinted ... {rel[-60:]}"
            print("\r" + line.ljust(100)[:100], end="", flush=True)

    def done() -> None:
        if last[0]:
            print("\r" + " " * 100 + "\r", end="", flush=True)

    return report, done


def cmd_add_root(app: App, args) -> int:
    for path in args.paths:
        try:
            root_id, created = add_root(app.conn, app.resolver, path)
        except FileNotFoundError as e:
            print(e, file=sys.stderr)
            return 2
        row = app.conn.execute(
            "SELECT v.* FROM roots r JOIN volumes v USING (volume_id) WHERE r.root_id=?", (root_id,)
        ).fetchone()
        verb = "Added" if created else "Already added"
        print(f"{verb} [{root_id}] {os.path.abspath(path)} on {describe(row)}")
    if not args.no_scan:
        return cmd_scan(app, argparse.Namespace(root=None, allow_empty=False))
    return 0


def cmd_roots(app: App, args) -> int:
    refresh_volumes(app.conn, app.resolver)
    rows = app.conn.execute(
        "SELECT r.root_id, r.rel_path, r.added_as, r.last_scan_at, v.* FROM roots r"
        " JOIN volumes v USING (volume_id) ORDER BY r.root_id"
    ).fetchall()
    if not rows:
        print("No folders yet. Add one with: imagesorter add-root \"D:\\Photos\"")
        return 0
    for r in rows:
        key = rel_key(r["rel_path"])
        n = app.conn.execute(
            "SELECT COUNT(*) FROM files WHERE volume_id=? AND status='present'"
            " AND (?='' OR rel_key=? OR substr(rel_key,1,length(?)+1)=?||'/')",
            (r["volume_id"], key, key, key, key),
        ).fetchone()[0]
        state = "connected" if r["is_online"] else "NOT CONNECTED (still searchable)"
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["last_scan_at"])) if r["last_scan_at"] else "never"
        print(f"[{r['root_id']}] {r['added_as']}")
        print(f"     drive: {describe(r)}, {state}; {n:,} files; last scan {when}")
    return 0


def cmd_remove_root(app: App, args) -> int:
    try:
        removed = remove_root(app.conn, args.root_id)
    except KeyError as e:
        print(e.args[0], file=sys.stderr)
        return 2
    print(f"Removed folder [{args.root_id}] and forgot {removed:,} files. Nothing was deleted from disk.")
    return 0


def cmd_scan(app: App, args) -> int:
    refresh_volumes(app.conn, app.resolver)
    report, done = _scan_progress()
    opts = app.scan_options(allow_empty=args.allow_empty)
    if args.root is not None:
        stats = scan_root(app.conn, app.resolver, args.root, options=opts, progress=report)
    else:
        stats = scan_all(app.conn, app.resolver, options=opts, progress=report)
    done()
    _print_scan(stats)
    pending = app.conn.execute("SELECT COUNT(*) FROM stage_state WHERE status='pending'").fetchone()[0]
    if pending:
        print(f"{pending:,} indexing steps are waiting. Run: imagesorter run")
    return 1 if stats.errors and not stats.seen else 0


def cmd_run(app: App, args) -> int:
    refresh_volumes(app.conn, app.resolver)
    queued = jobs.sync_versions(app.conn)
    for name, n in queued.items():
        print(f"Queued {n:,} items for '{name}' (new or updated step).")
    if args.retry_failed:
        n = jobs.retry_failed(app.conn, args.stage)
        print(f"Retrying {n:,} failed items.")
    selected = [s for s in jobs.stages().values() if args.stage in (None, s.name)]
    if not selected:
        print(f"Unknown step '{args.stage}'. Steps: {', '.join(jobs.stages())}", file=sys.stderr)
        return 2
    code = 0
    for stage in selected:
        if stage.check:
            try:
                stage.check(app.conn)
            except jobs.StepOff as e:
                print(f"Skipping '{stage.name}': {e}")
                continue
            except Exception as e:  # noqa: BLE001 - shown to the user as is
                print(f"Skipping '{stage.name}': {e}", file=sys.stderr)
                code = 1
                continue
        t0 = time.monotonic()

        def progress(st, rs, t0=t0):
            rate = (rs.done + rs.failed) / max(time.monotonic() - t0, 1e-6)
            print(f"\r  {st.name}: {rs.done:,} done, {rs.failed:,} failed ({rate:.0f}/s)".ljust(70), end="", flush=True)

        print(f"{stage.title or stage.name} ...")
        try:
            rs = jobs.run_stage(app.conn, stage, limit=args.limit, progress=progress)
        except KeyboardInterrupt:
            print("\nStopped. Finished work is saved; the rest continues next time.")
            return 130
        print(f"\r  {stage.name}: {rs.done:,} done, {rs.failed:,} failed".ljust(70))
        if stage.after:
            print(f"{stage.after_title or stage.name} ...")
            try:
                stage.after(app.conn)
            except Exception as e:  # noqa: BLE001 - shown to the user as is
                print(f"  {stage.after_title or stage.name} failed: {e}", file=sys.stderr)
                code = 1
    waiting = app.conn.execute(
        "SELECT COUNT(DISTINCT s.content_id) FROM stage_state s WHERE s.status='pending' AND NOT EXISTS"
        " (SELECT 1 FROM files f JOIN volumes v USING (volume_id)"
        "  WHERE f.content_id=s.content_id AND f.status='present' AND v.is_online=1)"
    ).fetchone()[0]
    if waiting:
        print(f"{waiting:,} items are on drives that are not connected; they will be done when you plug them in.")
    return code


def cmd_status(app: App, args) -> int:
    c = app.conn
    refresh_volumes(c, app.resolver)
    vols = c.execute("SELECT * FROM volumes ORDER BY volume_id").fetchall()
    print(f"Index: {app.db_path}")
    for v in vols:
        print(f"  drive {describe(v)}: {'connected' if v['is_online'] else 'not connected'}")
    f = c.execute(
        "SELECT SUM(status='present') AS present, SUM(status='missing') AS missing, COUNT(*) AS total FROM files"
    ).fetchone()
    m = c.execute(
        "SELECT SUM(kind='photo') AS photos, SUM(kind='video') AS videos, COUNT(*) AS n,"
        " COALESCE(SUM(size), 0) AS bytes, COALESCE(SUM(duration_s), 0) AS secs FROM media"
    ).fetchone()
    print(
        f"Files: {f['present'] or 0:,} present, {f['missing'] or 0:,} missing. "
        f"Unique media: {m['n'] or 0:,} ({_plural(m['photos'] or 0, 'photo')}, {_plural(m['videos'] or 0, 'video')}, "
        f"{m['bytes'] / 1e9:.1f} GB, {m['secs'] / 3600:.1f} h of video)"
    )
    rows = jobs.progress_table(c)
    if rows:
        print("Indexing steps:")
        by_stage: dict[str, dict[str, int]] = {}
        for r in rows:
            by_stage.setdefault(r["stage"], {})[r["status"]] = r["n"]
        for name, counts in by_stage.items():
            parts = ", ".join(f"{counts[k]:,} {k}" for k in ("done", "pending", "running", "failed") if k in counts)
            print(f"  {name}: {parts}")
    src = c.execute(
        "SELECT COALESCE(source_app, 'unknown') AS s, COUNT(*) AS n FROM media"
        " WHERE time_source IS NOT NULL GROUP BY s ORDER BY n DESC"
    ).fetchall()
    if src:
        print("Where files came from: " + ", ".join(f"{r['s']} {r['n']:,}" for r in src))
    ts = c.execute(
        "SELECT time_source AS s, COUNT(*) AS n FROM media WHERE time_source IS NOT NULL GROUP BY s ORDER BY n DESC"
    ).fetchall()
    if ts:
        print("Dates taken from: " + ", ".join(f"{r['s']} {r['n']:,}" for r in ts))
    gps = c.execute("SELECT COUNT(*) FROM media WHERE gps_lat IS NOT NULL").fetchone()[0]
    if ts:
        print(f"With GPS: {gps:,}")
    failed = c.execute(
        "SELECT stage, error, COUNT(*) AS n FROM stage_state WHERE status='failed' GROUP BY stage, error"
        " ORDER BY n DESC LIMIT 5"
    ).fetchall()
    for r in failed:
        print(f"  failed in {r['stage']} ({r['n']:,}x): {r['error']}")
    return 0


def cmd_inspect(app: App, args) -> int:
    path = os.path.abspath(args.path)
    if not os.path.isfile(path):
        print(f"not a file: {args.path}", file=sys.stderr)
        return 2
    info, rel = app.resolver.volume_of(path)
    row = app.conn.execute(
        "SELECT f.* FROM files f JOIN volumes v USING (volume_id) WHERE v.guid=? AND f.rel_key=?",
        (info.guid, rel_key(rel)),
    ).fetchone()
    name_info = parse_name(os.path.basename(path))
    print(f"Path:          {path}")
    print(f"Drive:         {info.label or ''} {info.guid}")
    print(f"From name:     date={name_info.taken} time_known={name_info.has_time} utc={name_info.is_utc}"
          f" rule={name_info.pattern}")
    print(f"Source:        {classify(rel)}")
    cid = row["content_id"] if row else content_id(path)
    print(f"Content ID:    {cid}{'' if row else '  (not in the index yet)'}")
    media = app.conn.execute("SELECT * FROM media WHERE content_id=?", (cid,)).fetchone()
    if media:
        for k in media.keys():
            if k in ("content_id", "exif_json", "created_at") or media[k] is None:
                continue
            print(f"{k + ':':15}{media[k]}")
        for s in app.conn.execute("SELECT * FROM stage_state WHERE content_id=?", (cid,)):
            err = f" - {s['error']}" if s["error"] else ""
            print(f"step {s['stage']} v{s['version']}: {s['status']}{err}")
        others = app.conn.execute(
            "SELECT v.label, v.last_mount, f.rel_path, f.status FROM files f JOIN volumes v USING (volume_id)"
            " WHERE f.content_id=?",
            (cid,),
        ).fetchall()
        if len(others) > 1:
            print("Same file also at:")
            for o in others:
                print(f"  {o['last_mount']} {o['rel_path']} ({o['status']})")
    return 0


def cmd_config(app: App, args) -> int:
    if args.key is None:
        for k, help_text in SETTINGS.items():
            print(f"{k} = {get_setting(app.conn, k) or '(default)'}    # {help_text}")
        return 0
    if args.key not in SETTINGS:
        print(f"Unknown setting. Known: {', '.join(SETTINGS)}", file=sys.stderr)
        return 2
    if args.value is None:
        print(get_setting(app.conn, args.key) or "(default)")
        return 0
    with transaction(app.conn):
        set_setting(app.conn, args.key, args.value)
    print(f"{args.key} = {args.value}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="imagesorter", description="Local, private search for your photos and videos.")
    p.add_argument("--version", action="version", version=f"imagesorter {__version__}")
    p.add_argument("--data-dir", type=Path, default=None, help="where the index lives (default: %%LOCALAPPDATA%%\\ImageSorter)")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add-root", help="add a folder or drive to index")
    a.add_argument("paths", nargs="+")
    a.add_argument("--no-scan", action="store_true", help="add only, scan later")
    a.set_defaults(fn=cmd_add_root)

    sub.add_parser("roots", help="list added folders and whether their drives are connected").set_defaults(fn=cmd_roots)

    r = sub.add_parser("remove-root", help="stop indexing a folder (files on disk are not touched)")
    r.add_argument("root_id", type=int)
    r.set_defaults(fn=cmd_remove_root)

    s = sub.add_parser("scan", help="look for new, changed, moved and deleted files")
    s.add_argument("--root", type=int, help="scan only this folder id")
    s.add_argument("--allow-empty", action="store_true", help="accept that a folder is now empty")
    s.set_defaults(fn=cmd_scan)

    run = sub.add_parser("run", help="run the indexing steps that are waiting")
    run.add_argument("--stage", help="run only this step")
    run.add_argument("--limit", type=int, help="stop after this many items (for a quick test)")
    run.add_argument("--retry-failed", action="store_true")
    run.set_defaults(fn=cmd_run)

    sub.add_parser("status", help="what is indexed and what is waiting").set_defaults(fn=cmd_status)

    i = sub.add_parser("inspect", help="show what the index knows about one file")
    i.add_argument("path")
    i.set_defaults(fn=cmd_inspect)

    c = sub.add_parser("config", help="show or change a setting")
    c.add_argument("key", nargs="?")
    c.add_argument("value", nargs="?")
    c.set_defaults(fn=cmd_config)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    app = App(args.data_dir or default_data_dir())
    try:
        return args.fn(app, args)
    finally:
        app.conn.close()
