"""Grouping faces into people, and the user's corrections.

Grouping looks at every face again each time, so it improves as the library
grows, but people keep their ids: a new group takes over the person most of
its faces belonged to before. What the user did always wins:
- a name stays with its person,
- a face the user put with someone stays there ("locked"),
- "not this person" is remembered and never undone by regrouping,
- merging two people moves the faces, and the votes keep them together.
"""

from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict

import numpy as np

from imagesorter.db import get_setting, now, set_setting, transaction

LINK = 0.55        # two faces this similar are taken to be the same person
JOIN = 0.50        # a group or a single face joins another group whose average is this similar
MIN_GROUP = 2      # fewer faces than this don't make a new person
SHOW_FROM = 2      # people seen in fewer photos and videos are listed under "more"
NEIGHBOURS = 30    # links per face that are looked at (keeps big libraries fast)


def _vectors(rows) -> np.ndarray:
    if not rows:
        return np.zeros((0, 128), np.float32)
    return np.stack([np.frombuffer(r["vec"], dtype=np.float16) for r in rows]).astype(np.float32)


def cluster(V: np.ndarray, link: float = LINK, join: float = JOIN, chunk: int = 512) -> np.ndarray:
    """Group label for each face (normalized rows of V); faces alone get their own label."""
    n = len(V)
    parent = np.arange(n)

    def find(i: int) -> int:
        root = i
        while parent[root] != root:
            root = parent[root]
        while parent[i] != root:
            parent[i], i = root, parent[i]
        return root

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    # 1. Strong links between single faces.
    k = min(NEIGHBOURS, n - 1)
    for start in range(0, n, chunk):
        S = V[start:start + chunk] @ V.T
        if k <= 0:
            break
        idx = np.argpartition(-S, k, axis=1)[:, :k + 1] if n > k + 1 else np.tile(np.arange(n), (len(S), 1))
        for r, row in enumerate(idx):
            i = start + r
            for j in row:
                if j != i and S[r, j] >= link:
                    union(i, int(j))

    # 2. Groups (and single faces) whose averages are close join up.
    for _ in range(2):
        labels = np.array([find(i) for i in range(n)])
        groups = defaultdict(list)
        for i, lab in enumerate(labels):
            groups[lab].append(i)
        keys = list(groups)
        if len(keys) < 2:
            break
        C = np.stack([V[groups[g]].mean(0) for g in keys])
        C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
        merged = False
        for start in range(0, len(keys), chunk):
            S = C[start:start + chunk] @ C.T
            for r, j in zip(*np.nonzero(S >= join), strict=True):
                i = start + r
                if i < j and find(keys[i]) != find(keys[j]):
                    union(keys[i], keys[j])
                    merged = True
        if not merged:
            break
    return np.array([find(i) for i in range(n)])


def group(conn: sqlite3.Connection, force: bool = False) -> dict:
    """Regroup all faces into people (only when faces changed, unless forced)."""
    if not force and get_setting(conn, "people_dirty", "0") != "1":
        return {"changed": False}
    rows = conn.execute("SELECT face_id, vec, person_id, locked FROM faces ORDER BY face_id").fetchall()
    rejects = {(r[0], r[1]) for r in conn.execute("SELECT face_id, person_id FROM face_rejects")}
    named = {r[0] for r in conn.execute("SELECT person_id FROM persons WHERE name IS NOT NULL AND name <> ''")}
    V = _vectors(rows)
    labels = cluster(V) if len(rows) else np.zeros(0, int)

    members = defaultdict(list)
    for i, lab in enumerate(labels):
        members[int(lab)].append(i)

    new_person: dict[int, int | None] = {}   # row index -> person
    to_create: list[list[int]] = []
    for idx in members.values():
        locked_people = {rows[i]["person_id"] for i in idx if rows[i]["locked"] and rows[i]["person_id"]}
        if len(locked_people) > 1:
            # The user told these apart: each other face goes to the closest of them.
            cent = {}
            for p in locked_people:
                c = V[[i for i in idx if rows[i]["locked"] and rows[i]["person_id"] == p]].mean(0)
                cent[p] = c / max(float(np.linalg.norm(c)), 1e-12)
            for i in idx:
                if rows[i]["locked"]:
                    new_person[i] = rows[i]["person_id"]
                else:
                    new_person[i] = max(cent, key=lambda p, i=i: float(V[i] @ cent[p]))
            continue
        votes: Counter = Counter()
        for i in idx:
            p = rows[i]["person_id"]
            if p:
                votes[p] += (3 if rows[i]["locked"] else 1) + (0.5 if p in named else 0)
        choice = None
        if votes:
            p, v = votes.most_common(1)[0]
            if v >= max(1, 0.3 * len(idx)):
                choice = p
        if choice is None and len(idx) >= MIN_GROUP:
            to_create.append(idx)
            continue
        for i in idx:
            new_person[i] = rows[i]["person_id"] if rows[i]["locked"] else choice

    with transaction(conn):
        t = now()
        for idx in to_create:
            pid = conn.execute("INSERT INTO persons(created_at) VALUES (?)", (t,)).lastrowid
            for i in idx:
                new_person[i] = rows[i]["person_id"] if rows[i]["locked"] else pid
        changes = []
        for i, r in enumerate(rows):
            p = new_person.get(i)
            if p is not None and (r["face_id"], p) in rejects:
                p = None
            if p != r["person_id"]:
                changes.append((p, r["face_id"]))
        conn.executemany("UPDATE faces SET person_id=? WHERE face_id=?", changes)
        # Unnamed people with no faces left are gone; named ones are kept (their name may come back).
        conn.execute(
            "DELETE FROM persons WHERE (name IS NULL OR name='')"
            " AND person_id NOT IN (SELECT DISTINCT person_id FROM faces WHERE person_id IS NOT NULL)"
        )
        set_setting(conn, "people_dirty", "0")
    return {"changed": True, "faces": len(rows), "moved": len(changes), "new": len(to_create)}


def mark_dirty(conn: sqlite3.Connection) -> None:
    set_setting(conn, "people_dirty", "1")


# -- the user's corrections --------------------------------------------------------

def _person(conn: sqlite3.Connection, pid: int):
    row = conn.execute("SELECT * FROM persons WHERE person_id=?", (pid,)).fetchone()
    if row is None:
        raise KeyError(pid)
    return row


def rename(conn: sqlite3.Connection, pid: int, name: str) -> None:
    _person(conn, pid)
    name = " ".join(name.split())[:80]
    with transaction(conn):
        conn.execute("UPDATE persons SET name=? WHERE person_id=?", (name or None, pid))


def set_hidden(conn: sqlite3.Connection, pid: int, hidden: bool) -> None:
    _person(conn, pid)
    with transaction(conn):
        conn.execute("UPDATE persons SET hidden=? WHERE person_id=?", (int(hidden), pid))


def merge(conn: sqlite3.Connection, src: int, dst: int) -> None:
    """Everything of src goes to dst; src keeps nothing and is removed."""
    if src == dst:
        return
    a, b = _person(conn, src), _person(conn, dst)
    with transaction(conn):
        conn.execute("UPDATE faces SET person_id=? WHERE person_id=?", (dst, src))
        conn.execute("UPDATE OR IGNORE face_rejects SET person_id=? WHERE person_id=?", (dst, src))
        conn.execute("DELETE FROM face_rejects WHERE person_id=?", (src,))
        if not b["name"] and a["name"]:
            conn.execute("UPDATE persons SET name=? WHERE person_id=?", (a["name"], dst))
        conn.execute("DELETE FROM persons WHERE person_id=?", (src,))


def not_this_person(conn: sqlite3.Connection, face_id: int) -> None:
    row = conn.execute("SELECT person_id FROM faces WHERE face_id=?", (face_id,)).fetchone()
    if row is None:
        raise KeyError(face_id)
    with transaction(conn):
        if row["person_id"]:
            conn.execute("INSERT OR IGNORE INTO face_rejects(face_id, person_id) VALUES (?,?)",
                         (face_id, row["person_id"]))
        conn.execute("UPDATE faces SET person_id=NULL, locked=0 WHERE face_id=?", (face_id,))


def put_face(conn: sqlite3.Connection, face_id: int, pid: int | None = None, name: str | None = None) -> int:
    """The user says who this face is: an existing person, or a new one with this name."""
    if conn.execute("SELECT 1 FROM faces WHERE face_id=?", (face_id,)).fetchone() is None:
        raise KeyError(face_id)
    with transaction(conn):
        if pid is None:
            name = " ".join((name or "").split())[:80]
            same = conn.execute("SELECT person_id FROM persons WHERE name=? COLLATE NOCASE", (name,)).fetchone() if name else None
            pid = same[0] if same else conn.execute(
                "INSERT INTO persons(name, created_at) VALUES (?,?)", (name or None, now())).lastrowid
        elif conn.execute("SELECT 1 FROM persons WHERE person_id=?", (pid,)).fetchone() is None:
            raise KeyError(pid)
        conn.execute("DELETE FROM face_rejects WHERE face_id=? AND person_id=?", (face_id, pid))
        conn.execute("UPDATE faces SET person_id=?, locked=1 WHERE face_id=?", (pid, face_id))
    return pid


def forget_all(conn: sqlite3.Connection) -> None:
    """Delete every face, person and name (Settings > Forget people)."""
    with transaction(conn):
        conn.execute("DELETE FROM faces")
        conn.execute("DELETE FROM persons")
        conn.execute("DELETE FROM face_rejects")
        conn.execute("UPDATE stage_state SET status='pending', attempts=0, error=NULL WHERE stage='faces'")
        set_setting(conn, "people_dirty", "0")


# -- reading --------------------------------------------------------------------

PRESENT_FACE = (
    "EXISTS (SELECT 1 FROM files fl JOIN volumes v USING (volume_id)"
    " WHERE fl.content_id=f.content_id AND fl.status='present')"
)


def people(conn: sqlite3.Connection, include_hidden: bool = False) -> list[dict]:
    """Everyone with at least one photo or video, most seen first."""
    rows = conn.execute(
        f"""SELECT p.person_id, p.name, p.hidden, COUNT(DISTINCT f.content_id) AS items, COUNT(*) AS faces,
                   (SELECT f2.face_id FROM faces f2 WHERE f2.person_id=p.person_id
                    ORDER BY f2.locked DESC, f2.score * f2.w * f2.h DESC LIMIT 1) AS cover
            FROM persons p JOIN faces f ON f.person_id=p.person_id AND {PRESENT_FACE}
            {'' if include_hidden else 'WHERE p.hidden=0'}
            GROUP BY p.person_id
            ORDER BY (p.name IS NULL OR p.name=''), items DESC, p.person_id"""
    ).fetchall()
    return [
        {"id": r["person_id"], "name": r["name"] or "", "hidden": bool(r["hidden"]), "items": r["items"],
         "faces": r["faces"], "cover": r["cover"]}
        for r in rows
    ]


def person(conn: sqlite3.Connection, pid: int) -> dict:
    p = _person(conn, pid)
    items = conn.execute(
        f"SELECT COUNT(DISTINCT content_id) FROM faces f WHERE person_id=? AND {PRESENT_FACE}", (pid,)
    ).fetchone()[0]
    cover = conn.execute(
        "SELECT face_id FROM faces WHERE person_id=? ORDER BY locked DESC, score * w * h DESC LIMIT 1", (pid,)
    ).fetchone()
    return {"id": pid, "name": p["name"] or "", "hidden": bool(p["hidden"]), "items": items,
            "cover": cover[0] if cover else None}


def faces_in(conn: sqlite3.Connection, content_id: str) -> list[dict]:
    """The faces in one photo or video, with who they are (if known)."""
    rows = conn.execute(
        "SELECT f.face_id, f.t, f.x, f.y, f.w, f.h, f.person_id, f.locked, p.name, p.hidden"
        " FROM faces f LEFT JOIN persons p ON p.person_id=f.person_id WHERE f.content_id=?"
        " ORDER BY f.t, f.x",
        (content_id,),
    ).fetchall()
    out, seen = [], set()
    for r in rows:
        # In a video, the same person shows up in many frames: list them once.
        key = r["person_id"] or ("face", r["face_id"])
        if r["t"] >= 0 and key in seen:
            continue
        seen.add(key)
        out.append({"face": r["face_id"], "t": r["t"], "box": [r["x"], r["y"], r["w"], r["h"]],
                    "person": r["person_id"], "name": r["name"] or "", "hidden": bool(r["hidden"] or 0),
                    "sure": bool(r["locked"])})
    return out


def names_by_media(conn: sqlite3.Connection, content_ids: list[str]) -> dict[str, list[str]]:
    """Names of the people in each item (for search words)."""
    if not content_ids:
        return {}
    out: dict[str, list[str]] = defaultdict(list)
    for start in range(0, len(content_ids), 500):
        part = content_ids[start:start + 500]
        for r in conn.execute(
            "SELECT DISTINCT f.content_id, p.name FROM faces f JOIN persons p ON p.person_id=f.person_id"
            f" WHERE p.name IS NOT NULL AND p.name <> '' AND f.content_id IN ({','.join('?' * len(part))})",
            part,
        ):
            out[r[0]].append(r[1])
    return out
