"""The index: one SQLite file next to the frame cache.

Files are stored as (volume, relative path), never as drive letters, so a USB
drive that comes back as F: instead of E: is still the same drive.
Media are stored by content ID, so a moved or copied file shares one entry.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA_VERSION = 8

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS volumes (
    volume_id    INTEGER PRIMARY KEY,
    guid         TEXT NOT NULL UNIQUE,   -- win:\\\\?\\Volume{...}\\, unc:\\\\server\\share\\, posix:/mnt/x
    serial       TEXT,
    label        TEXT,
    fs           TEXT,
    last_mount   TEXT,                   -- where it was last seen, e.g. E:\\
    is_online    INTEGER NOT NULL DEFAULT 0,
    last_seen_at REAL
);

CREATE TABLE IF NOT EXISTS roots (
    root_id      INTEGER PRIMARY KEY,
    volume_id    INTEGER NOT NULL REFERENCES volumes(volume_id),
    rel_path     TEXT NOT NULL,          -- '' for the whole drive
    added_as     TEXT NOT NULL,          -- the path the user typed
    added_at     REAL NOT NULL,
    last_scan_at REAL,
    UNIQUE (volume_id, rel_path)
);

CREATE TABLE IF NOT EXISTS media (
    content_id    TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,         -- photo | video
    size          INTEGER NOT NULL,
    created_at    REAL NOT NULL,
    taken_local   TEXT,                  -- wall-clock time where it was taken, ISO 8601
    tz_offset_min INTEGER,               -- NULL when the time zone is unknown
    taken_utc     TEXT,                  -- only when the offset is known
    taken_sort    TEXT,                  -- best value for sorting a timeline
    time_source   TEXT,                  -- exif | quicktime | xmp | filename | filename_date | other_tag | nearby | mtime
    gps_lat       REAL,
    gps_lon       REAL,
    gps_alt       REAL,
    make          TEXT,
    model         TEXT,
    width         INTEGER,
    height        INTEGER,
    duration_s    REAL,
    mime          TEXT,
    source_app    TEXT,                  -- camera | whatsapp | telegram | signal | screenshot | ...
    exif_json     TEXT
);

CREATE TABLE IF NOT EXISTS files (
    file_id       INTEGER PRIMARY KEY,
    volume_id     INTEGER NOT NULL REFERENCES volumes(volume_id),
    rel_path      TEXT NOT NULL,         -- forward slashes, original case
    rel_key       TEXT NOT NULL,         -- case-folded on Windows
    name          TEXT NOT NULL,
    size          INTEGER NOT NULL,
    mtime_ns      INTEGER NOT NULL,
    kind          TEXT NOT NULL,
    content_id    TEXT REFERENCES media(content_id),
    status        TEXT NOT NULL DEFAULT 'present',   -- present | missing
    error         TEXT,
    first_seen_at REAL NOT NULL,
    updated_at    REAL NOT NULL,
    UNIQUE (volume_id, rel_key)
);
CREATE INDEX IF NOT EXISTS files_content ON files(content_id);
CREATE INDEX IF NOT EXISTS media_taken ON media(taken_sort);

CREATE TABLE IF NOT EXISTS stage_state (
    content_id  TEXT NOT NULL REFERENCES media(content_id),
    stage       TEXT NOT NULL,
    version     INTEGER NOT NULL,
    status      TEXT NOT NULL,           -- pending | running | done | failed
    attempts    INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    lease_until REAL,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (content_id, stage)
);
CREATE INDEX IF NOT EXISTS stage_todo ON stage_state(stage, status);

-- Smart search: one vector per photo, several per video (t = second in the video, -1 for photos).
CREATE TABLE IF NOT EXISTS vectors (
    content_id  TEXT NOT NULL,
    model       TEXT NOT NULL,
    t           REAL NOT NULL DEFAULT -1,
    vec         BLOB NOT NULL,           -- float16, normalized
    PRIMARY KEY (content_id, model, t)
);

-- Text found in pictures (screenshots, documents, signs).
CREATE VIRTUAL TABLE IF NOT EXISTS media_text USING fts5(
    content_id UNINDEXED, text, tokenize = 'unicode61 remove_diacritics 2'
);

-- People: faces found in photos and video frames, grouped into persons.
CREATE TABLE IF NOT EXISTS faces (
    face_id     INTEGER PRIMARY KEY,
    content_id  TEXT NOT NULL,
    t           REAL NOT NULL DEFAULT -1,  -- second in a video, -1 for photos
    x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,  -- share of the picture's size
    score       REAL NOT NULL,
    vec         BLOB NOT NULL,           -- float16, normalized (SFace)
    person_id   INTEGER,
    locked      INTEGER NOT NULL DEFAULT 0,  -- 1: the user put this face with this person
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS faces_media ON faces(content_id);
CREATE INDEX IF NOT EXISTS faces_person ON faces(person_id);

CREATE TABLE IF NOT EXISTS persons (
    person_id   INTEGER PRIMARY KEY,
    name        TEXT,
    hidden      INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);

-- "This is not Anna": never put this face with this person again.
CREATE TABLE IF NOT EXISTS face_rejects (
    face_id     INTEGER NOT NULL,
    person_id   INTEGER NOT NULL,
    PRIMARY KEY (face_id, person_id)
);

-- Places: where each item was taken (see places.py for how). Worked out again whenever dates,
-- GPS or a place set by hand change.
CREATE TABLE IF NOT EXISTS media_place (
    content_id  TEXT PRIMARY KEY,
    lat         REAL,                    -- NULL when only the region or country is known
    lon         REAL,
    how         TEXT NOT NULL,           -- gps | nearby | stay | folder | mates | manual
    level       TEXT NOT NULL DEFAULT 'point',   -- point | town | area | region | country
    gap_min     REAL,                    -- nearby: minutes to the photo it was borrowed from
    place_id    INTEGER,                 -- GeoNames id of the town
    city        TEXT,
    area        TEXT,                    -- an island or holiday area (data/areas.tsv), when in one
    region      TEXT,
    country     TEXT,
    cc          TEXT,                    -- ISO country code
    detail      TEXT                     -- JSON: what it was worked out from (shown in the viewer)
);
CREATE INDEX IF NOT EXISTS media_place_city ON media_place(place_id);
CREATE INDEX IF NOT EXISTS media_place_cc ON media_place(cc);

-- Places set by hand (they win over everything else, and help place the files around them).
CREATE TABLE IF NOT EXISTS place_manual (
    content_id  TEXT PRIMARY KEY,
    level       TEXT NOT NULL,           -- town | area | region | country | none (no place: a wrong guess)
    place_id    INTEGER,
    area        TEXT,
    region      TEXT,
    cc          TEXT,
    set_at      REAL NOT NULL
);

-- Times corrected after reading: a camera clock that was off (clock.py), or the local time
-- of a video that stores only UTC, once its place is known (places.py).
CREATE TABLE IF NOT EXISTS time_fix (
    content_id  TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,           -- clock | zone
    own         TEXT NOT NULL,           -- JSON: the item's own time values, put back when the fix goes
    shift_min   INTEGER,                 -- clock: minutes added; zone: the UTC offset used
    detail      TEXT                     -- JSON
);

-- Speech: what is said in videos, one line per phrase, with when it was said (seconds).
CREATE TABLE IF NOT EXISTS speech (
    line_id     INTEGER PRIMARY KEY,
    content_id  TEXT NOT NULL,
    t0          REAL NOT NULL,
    t1          REAL NOT NULL,
    text        TEXT NOT NULL,
    lang        TEXT
);
CREATE INDEX IF NOT EXISTS speech_media ON speech(content_id, t0);
CREATE VIRTUAL TABLE IF NOT EXISTS speech_text USING fts5(
    text, content = 'speech', content_rowid = 'line_id', tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS speech_added AFTER INSERT ON speech BEGIN
    INSERT INTO speech_text(rowid, text) VALUES (new.line_id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS speech_removed AFTER DELETE ON speech BEGIN
    INSERT INTO speech_text(speech_text, rowid, text) VALUES ('delete', old.line_id, old.text);
END;

-- Sounds: one vector per 10 seconds of a video's sound (t = where the 10 seconds start).
CREATE TABLE IF NOT EXISTS sound_vectors (
    content_id  TEXT NOT NULL,
    model       TEXT NOT NULL,
    t           REAL NOT NULL,
    vec         BLOB NOT NULL,           -- float16, normalized (CLAP)
    PRIMARY KEY (content_id, model, t)
);

-- Understanding: what a photo shows or what happens in a video, written by a local
-- vision-language model. t0 IS NULL for the whole photo or video; a longer video
-- also gets one row per part (scene), from t0 to t1 seconds.
CREATE TABLE IF NOT EXISTS descriptions (
    desc_id     INTEGER PRIMARY KEY,
    content_id  TEXT NOT NULL,
    t0          REAL,
    t1          REAL,
    text        TEXT NOT NULL,
    tags        TEXT NOT NULL DEFAULT '',   -- the part's tags, comma-separated
    model       TEXT
);
CREATE INDEX IF NOT EXISTS descriptions_media ON descriptions(content_id, t0);
CREATE VIRTUAL TABLE IF NOT EXISTS description_text USING fts5(
    text, tags, content = 'descriptions', content_rowid = 'desc_id',
    tokenize = 'porter unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS description_added AFTER INSERT ON descriptions BEGIN
    INSERT INTO description_text(rowid, text, tags) VALUES (new.desc_id, new.text, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS description_removed AFTER DELETE ON descriptions BEGIN
    INSERT INTO description_text(description_text, rowid, text, tags) VALUES ('delete', old.desc_id, old.text, old.tags);
END;

-- Tags of a photo or video (from its description), for chips and the tag filter.
CREATE TABLE IF NOT EXISTS media_tags (
    content_id  TEXT NOT NULL,
    tag         TEXT NOT NULL,
    PRIMARY KEY (content_id, tag)
);
CREATE INDEX IF NOT EXISTS media_tags_tag ON media_tags(tag);

-- Per video: whether it has sound, how much of it is speech and in which language.
CREATE TABLE IF NOT EXISTS media_audio (
    content_id    TEXT PRIMARY KEY,
    has_audio     INTEGER NOT NULL,
    speech_s      REAL,                  -- seconds where someone speaks
    lang          TEXT,                  -- the language spoken most
    speech_model  TEXT                   -- the model that wrote the lines down
);

-- Phones paired with the phone page (phone.py); only a hash of each phone's key is kept.
CREATE TABLE IF NOT EXISTS phone_devices (
    device_id   INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    key_hash    TEXT NOT NULL UNIQUE,
    created_at  REAL NOT NULL,
    last_seen   REAL
);

-- What the ImageSorter app on a phone reports about its backup (Settings → Phone shows it).
CREATE TABLE IF NOT EXISTS phone_backup (
    device_id    INTEGER PRIMARY KEY REFERENCES phone_devices(device_id) ON DELETE CASCADE,
    app          TEXT,                  -- "Android 0.10.0": the app, not the page in a browser
    backup_on    INTEGER NOT NULL DEFAULT 0,
    summary      TEXT,                  -- "Camera, videos too, only on Wi-Fi", as the app words it
    last_upload  REAL,
    uploads      INTEGER NOT NULL DEFAULT 0
);

-- Browsers logged in to ImageSorter on a NAS (server mode, see nas.py).
CREATE TABLE IF NOT EXISTS web_logins (
    login_id    INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,           -- "Firefox on Windows"
    key_hash    TEXT NOT NULL UNIQUE,    -- sha256 of the cookie
    created_at  REAL NOT NULL,
    last_seen   REAL
);

-- Keys for Claude Desktop on a PC to search the library on this NAS (claude.py, mcp.py --nas).
CREATE TABLE IF NOT EXISTS claude_keys (
    key_id      INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    key_hash    TEXT NOT NULL UNIQUE,    -- sha256 of the key
    created_at  REAL NOT NULL,
    last_used   REAL
);

-- Dates worked out from the files taken just before and after (see dates.py).
CREATE TABLE IF NOT EXISTS date_guess (
    content_id  TEXT PRIMARY KEY,
    own         TEXT NOT NULL,           -- JSON: the item's own time values, put back when the guess goes
    before      TEXT NOT NULL,           -- name of the file taken just before
    after       TEXT NOT NULL            -- and just after
);

-- What Claude asked through the MCP bridge and what was sent to it (shown in Settings).
CREATE TABLE IF NOT EXISTS claude_log (
    log_id      INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,           -- UTC, ISO 8601
    tool        TEXT NOT NULL,
    request     TEXT,                    -- the tool's arguments (JSON)
    items       INTEGER NOT NULL DEFAULT 0,
    pictures    INTEGER NOT NULL DEFAULT 0,
    bytes       INTEGER NOT NULL DEFAULT 0,
    error       INTEGER NOT NULL DEFAULT 0
);

-- Favourites and albums (albums.py). Kept by content, so they survive moving files.
CREATE TABLE IF NOT EXISTS favorites (
    content_id  TEXT PRIMARY KEY,
    added_at    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS albums (
    album_id    INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS album_items (
    album_id    INTEGER NOT NULL REFERENCES albums(album_id) ON DELETE CASCADE,
    content_id  TEXT NOT NULL,
    added_at    REAL NOT NULL,
    PRIMARY KEY (album_id, content_id)
);
CREATE INDEX IF NOT EXISTS album_items_media ON album_items(content_id);

-- Pins: places you want to go, set on the globe (pins.py). city/country: what is there, for lists.
CREATE TABLE IF NOT EXISTS pins (
    pin_id      INTEGER PRIMARY KEY,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    name        TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    city        TEXT,
    country     TEXT,
    cc          TEXT,
    created_at  REAL NOT NULL,
    changed_at  REAL NOT NULL
);

-- Picture fingerprints for finding duplicates and series (dupes.py): a 64-bit difference
-- hash of the preview, and how sharp the picture is (higher is sharper).
-- What a file is (stages/origin.py): camera | screenshot | screen_recording | download, or NULL
-- when it cannot be told; why, in words, for the viewer; host: the website of a download.
CREATE TABLE IF NOT EXISTS media_origin (
    content_id  TEXT PRIMARY KEY,
    origin      TEXT,
    why         TEXT,
    host        TEXT
);
CREATE INDEX IF NOT EXISTS media_origin_kind ON media_origin(origin);

-- A kind set by hand: wins over everything. origin NULL means "none of these".
CREATE TABLE IF NOT EXISTS origin_hand (
    content_id  TEXT PRIMARY KEY,
    origin      TEXT,
    set_at      REAL NOT NULL
);

-- A kind worked out when the file itself says nothing (kinds.py): from a look-alike whose kind
-- is known (how='twin') or from what the picture looks like to smart search (how='look').
CREATE TABLE IF NOT EXISTS origin_guess (
    content_id  TEXT PRIMARY KEY,
    origin      TEXT NOT NULL,
    why         TEXT,
    how         TEXT NOT NULL
);

-- The kind the library shows and filters by: by hand, else from the file, else worked out.
CREATE VIEW IF NOT EXISTS media_kind AS
SELECT m.content_id AS content_id,
       CASE WHEN h.content_id IS NOT NULL THEN h.origin WHEN o.origin IS NOT NULL THEN o.origin ELSE g.origin END AS origin,
       CASE WHEN h.content_id IS NOT NULL THEN 'hand' WHEN o.origin IS NOT NULL THEN 'file'
            WHEN g.origin IS NOT NULL THEN g.how END AS how,
       CASE WHEN h.content_id IS NOT NULL THEN NULL WHEN o.origin IS NOT NULL THEN o.why ELSE g.why END AS why,
       o.host AS host
FROM media m
LEFT JOIN origin_hand h ON h.content_id = m.content_id
LEFT JOIN media_origin o ON o.content_id = m.content_id
LEFT JOIN origin_guess g ON g.content_id = m.content_id;

-- Files ImageSorter moved into the bin folder of a USB stick or memory card (trash.py):
-- where each was, and where it is now, so it can be put back or deleted for good.
CREATE TABLE IF NOT EXISTS drive_bin (
    bin_id      INTEGER PRIMARY KEY,
    volume_id   INTEGER NOT NULL REFERENCES volumes(volume_id),
    rel_path    TEXT NOT NULL,
    bin_rel     TEXT NOT NULL,
    content_id  TEXT,
    size        INTEGER,
    moved_at    REAL NOT NULL
);

-- GPS logs (gpslog.py): a GPX file or a Google location history, for photos from cameras
-- without GPS. local is the point's time in its own time zone, as cameras keep it.
CREATE TABLE IF NOT EXISTS gps_logs (
    log_id      INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    points      INTEGER NOT NULL DEFAULT 0,
    first_local TEXT,
    last_local  TEXT,
    imported_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gps_points (
    log_id      INTEGER NOT NULL REFERENCES gps_logs(log_id) ON DELETE CASCADE,
    utc         REAL NOT NULL,
    local       TEXT NOT NULL,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS gps_points_local ON gps_points(local);
CREATE INDEX IF NOT EXISTS gps_points_utc ON gps_points(utc);
CREATE INDEX IF NOT EXISTS gps_points_log ON gps_points(log_id);

-- Edited photos and videos (edits.py): which file is an edit of which. how: name | camera | trim.
CREATE TABLE IF NOT EXISTS edit_pairs (
    original    TEXT NOT NULL,
    edited      TEXT NOT NULL,
    how         TEXT NOT NULL,
    why         TEXT,
    PRIMARY KEY (original, edited)
);
CREATE INDEX IF NOT EXISTS edit_pairs_edited ON edit_pairs(edited);
-- Pairs whose stars, albums, hand-set kind and place were carried from the original to the edit
-- (once: taking a star off the edit later stays that way).
CREATE TABLE IF NOT EXISTS edit_carried (
    original    TEXT NOT NULL,
    edited      TEXT NOT NULL,
    PRIMARY KEY (original, edited)
);
-- A file saved over itself with new content (scanner.py), until edits.py has carried things over.
CREATE TABLE IF NOT EXISTS edit_replaced (
    old         TEXT NOT NULL,
    new         TEXT NOT NULL,
    at          REAL NOT NULL,
    PRIMARY KEY (old, new)
);
-- The same video twice, re-encoded (sent on, made smaller): "Look the same" in Clean up.
CREATE TABLE IF NOT EXISTS video_twins (
    a           TEXT NOT NULL,
    b           TEXT NOT NULL,
    PRIMARY KEY (a, b)
);

CREATE TABLE IF NOT EXISTS media_hash (
    content_id  TEXT PRIMARY KEY,
    dhash       INTEGER NOT NULL,
    sharp       REAL,
    bright      REAL
);
-- A 64x64 grey copy of photos whose dhash is close to another one's (dupes.py), to tell pages apart.
CREATE TABLE IF NOT EXISTS media_look (
    content_id  TEXT PRIMARY KEY,
    grey        BLOB NOT NULL
);
-- Best shots (quality.py): what the "quality" step measured in each photo, and its score (0-100).
-- faces: how many were judged (0 when none or People is off); faces_checked 0: scored without faces.
CREATE TABLE IF NOT EXISTS media_quality (
    content_id    TEXT PRIMARY KEY,
    sharp         REAL,
    bright        REAL,
    clip_hi       REAL,
    clip_lo       REAL,
    contrast      REAL,
    faces         INTEGER NOT NULL DEFAULT 0,
    face_sharp    REAL,
    eyes          REAL,
    frontal       REAL,
    cut           INTEGER NOT NULL DEFAULT 0,
    faces_checked INTEGER NOT NULL DEFAULT 0,
    score         INTEGER NOT NULL
);
-- Best shots set by hand: pick 1 = the best of its burst, -1 = not a best shot.
CREATE TABLE IF NOT EXISTS best_hand (
    content_id  TEXT PRIMARY KEY,
    pick        INTEGER NOT NULL,
    set_at      REAL NOT NULL
);
-- Sort folders (sortfolders.py): every run, every step of it, and the folders it made or removed.
CREATE TABLE IF NOT EXISTS sort_runs (
    run_id      INTEGER PRIMARY KEY,
    started_at  REAL NOT NULL,
    finished_at REAL,
    undone_at   REAL,
    layout      TEXT NOT NULL,           -- event | month | place
    mode        TEXT NOT NULL,           -- move | copy | link
    options     TEXT NOT NULL,           -- JSON
    root_id     INTEGER,
    volume_id   INTEGER NOT NULL REFERENCES volumes(volume_id),
    root_rel    TEXT NOT NULL,
    target      TEXT,                    -- copy / link: the folder the sorted tree went into
    auto        INTEGER NOT NULL DEFAULT 0,
    state       TEXT NOT NULL,           -- running | done | stopped | undoing | undone | redoing
    counts      TEXT
);
CREATE TABLE IF NOT EXISTS sort_moves (
    move_id     INTEGER PRIMARY KEY,
    run_id      INTEGER NOT NULL REFERENCES sort_runs(run_id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL,        -- order of the steps; -1 for files left out
    src         TEXT NOT NULL,           -- rel path on the run's drive
    dst         TEXT NOT NULL,           -- move: rel path on the same drive; copy / link: under target
    content_id  TEXT,                    -- NULL for a sidecar (.xmp, .aae, ...)
    size        INTEGER NOT NULL,
    mtime_ns    INTEGER NOT NULL,
    state       TEXT NOT NULL,           -- planned | done | skipped | undone
    note        TEXT,
    at          REAL
);
CREATE INDEX IF NOT EXISTS sort_moves_run ON sort_moves(run_id, seq);
CREATE TABLE IF NOT EXISTS sort_dirs (
    run_id      INTEGER NOT NULL REFERENCES sort_runs(run_id) ON DELETE CASCADE,
    path        TEXT NOT NULL,
    what        TEXT NOT NULL            -- made | removed
);

-- Events (events.py) named or hidden by hand. An event is found again by any of its photos
-- (anchor), so a name stays when new photos join the event.
CREATE TABLE IF NOT EXISTS event_hand (
    anchor      TEXT PRIMARY KEY,
    name        TEXT,
    hidden      INTEGER NOT NULL DEFAULT 0,
    album_id    INTEGER,
    set_at      REAL NOT NULL
);

-- XMP sidecars (xmp.py): what ImageSorter put into the sidecar next to each file, so it changes only
-- its own values and leaves what other programs wrote.
CREATE TABLE IF NOT EXISTS xmp_state (
    file_id     INTEGER PRIMARY KEY,
    volume_id   INTEGER NOT NULL,
    sidecar     TEXT NOT NULL,           -- the sidecar's path on its drive
    hash        TEXT NOT NULL,           -- what was wanted the last time (changes when stars, albums ... do)
    written     TEXT,                    -- JSON: ImageSorter's values in the sidecar now
    created     INTEGER NOT NULL DEFAULT 0,  -- 1: ImageSorter made the file and nothing else changed it
    size        INTEGER,
    mtime_ns    INTEGER,
    error       TEXT,
    at          REAL NOT NULL
);

-- The clip bin (clips.py): video moments collected to send to a video editor as one timeline.
CREATE TABLE IF NOT EXISTS clip_bin (
    clip_id     INTEGER PRIMARY KEY,
    content_id  TEXT NOT NULL,
    start_s     REAL NOT NULL,
    end_s       REAL NOT NULL,
    label       TEXT,
    source      TEXT NOT NULL DEFAULT 'pc',   -- pc | phone
    pos         INTEGER NOT NULL,
    added_at    REAL NOT NULL
);
"""


def connect(path: str | Path, *, threads: bool = False) -> sqlite3.Connection:
    """Open (and create or upgrade) the index database.

    threads=True allows handing the connection between threads (one at a time).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=not threads)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        migrate(conn)
    except BaseException:
        conn.close()                # a damaged file must not stay open: the app puts it aside (damaged.py)
        raise
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone() else None
    current = int(row["value"]) if row else 0
    if 0 < current < 5:
        # media_place got new columns; it is worked out again from the files anyway.
        conn.execute("DROP TABLE IF EXISTS media_place")
        conn.execute("DELETE FROM meta WHERE key='setting.places_fingerprint'")
    conn.executescript(SCHEMA)
    if current > SCHEMA_VERSION:
        raise RuntimeError(
            f"This index was made by a newer ImageSorter (schema {current}); please update."
        )
    if current < SCHEMA_VERSION:
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )


class transaction:
    """`with transaction(conn):` — BEGIN IMMEDIATE … COMMIT, ROLLBACK on error."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, exc, tb) -> None:
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")


def data_dir_of(conn: sqlite3.Connection) -> Path:
    """The folder that holds this index (thumbnails and caches live next to it)."""
    row = conn.execute("PRAGMA database_list").fetchone()
    return Path(row[2]).parent


def now() -> float:
    return time.time()


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", ("setting." + key,)).fetchone()
    return row["value"] if row else default


def setting_bool(conn: sqlite3.Connection, key: str, default: bool) -> bool:
    value = get_setting(conn, key)
    if value is None:
        return default
    return value.strip().lower() in ("1", "yes", "y", "true", "on")


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", ("setting." + key, value)
    )
