"""Ask on this PC: a question about the library, answered by the description model, offline.

The same questions as with Claude ("when were we in Lisbon?", "find the video where Mia
blows out the candles"), but nothing leaves the PC. The model that describes videos
(stages/understand.py) is small, so it is used in two simple steps instead of a free
conversation with tools:

1. plan: the model turns the question into one search (words, a person, a place, dates,
   photos or videos) or a list of places, as JSON;
2. ImageSorter runs that search (the same as Claude's search tool, claude.py);
3. answer: the model writes two or three sentences from what was found.

The items found are returned too, so the app can show them. Slower and less sharp than
Claude: about half a minute on a graphics card's worth of work done by the processor.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date

from imagesorter import claude, library, places
from imagesorter.ai import models as ai_models
from imagesorter.ai import vlm as ai_vlm
from imagesorter.db import setting_bool

log = logging.getLogger(__name__)

MAX_QUESTION = 300
SHOWN = 8           # items the model reads to answer
TILES = 24          # items shown with the answer

SYSTEM = ("You help a person find things in their own photo and video library. You only know what the library "
          "tells you. Never make up dates, places, people or events.")

PLAN_PROMPT = """Today is {today}.
Named people in the library: {people}.
Places in the library: {places}.
Years in the library: {years}.

Turn the question into one search of the library. Reply with JSON only, with these keys:
"tool": "search", or "places" only when the question asks where (which towns, countries, places).
"query": what should be seen or heard in the photo or video, in a few words; empty if the question is only about a person, a place or a time.
"person": a name from the list, only if the question names that person; else empty.
"place": a place from the list, only if the question names it; else empty.
"from", "to": dates as YYYY, YYYY-MM or YYYY-MM-DD, only if the question gives a time; else empty.
"kind": "photo" or "video", only if the question asks for one; else empty.
"sort": "best", or "newest" or "oldest" if the question asks for the latest or the first.

Examples:
Question: videos of the dog in the snow
{{"tool": "search", "query": "dog in the snow", "person": "", "place": "", "from": "", "to": "", "kind": "video", "sort": "best"}}
Question: where did we go in summer 2019?
{{"tool": "places", "query": "", "person": "", "place": "", "from": "2019-06", "to": "2019-08", "kind": "", "sort": "best"}}
Question: wann waren wir zuletzt am See?
{{"tool": "search", "query": "See", "person": "", "place": "", "from": "", "to": "", "kind": "", "sort": "newest"}}

Question: {question}
"""

ANSWER_PROMPT = """Question: {question}

What the library has ({found}):
{listing}

Answer the question in the language of the question, in at most three short sentences, using only what is listed above. Give dates and places. Point to items by their number, like [1] or [2]. If nothing listed answers the question, say so plainly."""


class AskError(Exception):
    """A reason to show instead of an answer."""


def spec_and_ready(app, conn) -> tuple[ai_vlm.VlmSpec, bool]:
    from imagesorter.stages import understand

    spec = understand.model(conn)
    return spec, ai_models.is_ready(app.data_dir, spec)


# One question at a time: each one runs the model for up to half a minute, and several at once (a paired
# phone sending many) would only slow the PC down. A few more wait their turn; beyond that, "busy".
_turn = threading.Lock()
_waiting = 0
_waiting_lock = threading.Lock()
MAX_WAITING = 3
WAIT_S = 180.0


def ask(app, question: str, gpu: bool | None = None) -> dict:
    """Answer one question. Returns {answer, plan, items (tiles), total, took_s}."""
    global _waiting
    question = " ".join((question or "").split())[:MAX_QUESTION]
    if not question:
        raise AskError("Type a question.")
    with _waiting_lock:
        if _waiting >= MAX_WAITING:
            raise AskError("Other questions are being answered right now. Try again in a minute.")
        _waiting += 1
    try:
        got = _turn.acquire(timeout=WAIT_S)
    finally:
        with _waiting_lock:
            _waiting -= 1
    if not got:
        raise AskError("Other questions are being answered right now. Try again in a minute.")
    try:
        return _ask(app, question, gpu)
    finally:
        _turn.release()


def _ask(app, question: str, gpu: bool | None) -> dict:
    from imagesorter.stages import understand

    t0 = time.time()
    with app.db() as conn:
        spec, ready = spec_and_ready(app, conn)
        if not ready:
            raise AskError("Asking on this PC uses the model that describes videos. Download it first: "
                           "Settings, Describe videos.")
        use_gpu = setting_bool(conn, "search_gpu", True) if gpu is None else gpu
        context = _context(conn)
    model = understand.get_model(ai_models.model_dir(app.data_dir, spec), spec, gpu=use_gpu)

    res = model.generate([], PLAN_PROMPT.format(question=question, today=date.today().isoformat(), **context),
                         system=SYSTEM, max_new=120)
    plan = _clean_plan(ai_vlm.parse_json(res.text) or {}, question)
    log.info("ask: %r -> %s", question, plan)

    with app.db() as conn:
        plan = _grounded(conn, plan, question)
        found = _run(app, conn, plan)
    listing = found["listing"] or "(nothing)"
    res = model.generate([], ANSWER_PROMPT.format(question=question, found=found["found"], listing=listing),
                         system=SYSTEM, max_new=160)
    answer = _clean_answer(res.text, len(found["cids"]))
    if not answer:
        answer = "I could not put an answer together. The items found are below."
    with app.db() as conn:
        tiles = library.tiles_for(conn, found["cids"][:TILES])
    items = [tiles[c] for c in found["cids"][:TILES] if c in tiles]
    for it, cid in zip(items, found["cids"]):
        if cid in found["at"]:
            it["at"] = found["at"][cid]
    return {"answer": answer, "plan": plan, "items": items, "total": found["total"],
            "places": found.get("places"), "took_s": round(time.time() - t0, 1)}


# -- step 1: the plan -------------------------------------------------------------------------
def _context(conn) -> dict:
    named = [r[0] for r in conn.execute(
        "SELECT p.name FROM persons p JOIN faces f USING (person_id) WHERE p.hidden=0 AND p.name IS NOT NULL"
        " AND p.name<>'' GROUP BY p.person_id ORDER BY COUNT(*) DESC LIMIT 40")]
    towns, countries = [], []
    for c in places.summary(conn)[:15]:
        countries.append(c["name"])
        towns += [t["name"] for t in c["towns"][:6]]
    years = [r[0] for r in conn.execute(
        f"SELECT DISTINCT substr(m.taken_sort,1,4) FROM media m WHERE {library.PRESENT} AND {library.DATED}"
        " ORDER BY 1")]
    span = f"{years[0]} to {years[-1]}" if len(years) > 1 else (years[0] if years else "unknown")
    return {"people": ", ".join(named) or "none named yet",
            "places": ", ".join(dict.fromkeys(towns + countries))[:900] or "none known",
            "years": span}


_DATE = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?")
# Words that give a time; without one, dates in a plan are the model's guess.
_TIME_WORDS = re.compile(
    r"\d|januar|february|februar|march|märz|april|\bmay\b|\bmai\b|june|juni|july|juli|august|september|october|oktober"
    r"|november|december|dezember|summer|sommer|winter|spring|frühling|autumn|herbst|\bfall\b|year|jahr|month|monat"
    r"|week|woche|yesterday|gestern|today|heute|\blast\b|letzte|vorige|\bago\b|christmas|weihnacht|easter|ostern"
    r"|new year|silvester|birthday|geburtstag", re.I)
_WHERE_WORDS = re.compile(
    r"\bwhere\b|\bwo\b|\bwohin\b|which (towns?|places?|countr|cities|city)|welche[nmrs]? (orte?|städte|stadt|länder|land)"
    r"|in which|in welche", re.I)


def _clean_plan(js: dict, question: str) -> dict:
    """Keep only what the search understands; a plan the model got wrong becomes a plain search."""
    tool = js.get("tool") if js.get("tool") in ("search", "places") else "search"
    if tool == "places" and not _WHERE_WORDS.search(question):
        tool = "search"
    plan: dict = {"tool": tool}
    for k in ("query", "person", "place"):
        v = js.get(k)
        if isinstance(v, str) and v.strip() and v.strip().lower() not in ("empty", "none", "null", "-"):
            plan[k] = v.strip()[:120]
    if _TIME_WORDS.search(question):
        for k in ("from", "to"):
            v = str(js.get(k) or "").strip()
            if _DATE.fullmatch(v):
                plan[k] = v
    if js.get("kind") in ("photo", "video"):
        plan["kind"] = js["kind"]
    if js.get("sort") in ("best", "newest", "oldest"):
        plan["sort"] = js["sort"]
    if not js:
        plan["query"] = question       # the model gave no JSON: search for the question itself
    if plan["tool"] == "search" and not any(k in plan for k in ("query", "person", "place", "from", "to")):
        plan["query"] = question
    return plan


def _grounded(conn, plan: dict, question: str) -> dict:
    """Leave out a person or place the question does not mention (the model filling in a name
    from the lists; a place counts under any of its names, Köln or Cologne), and add the people,
    places and years the question does name but the model left out."""
    from imagesorter.search import split_names

    q = question.lower()
    plan = dict(plan)
    named = split_names(conn, question)
    if "person" not in plan and named.people:
        plan["person"] = named.people[0][1]
    if "place" not in plan and named.places:
        plan["place"] = named.places[0][2]
    if named.when and "from" not in plan and "to" not in plan:
        plan["from"] = plan["to"] = named.when[0]
    years = sorted(set(re.findall(r"\b(?:19|20)\d{2}\b", question)))
    if years and "from" not in plan and "to" not in plan:
        plan["from"], plan["to"] = years[0], years[-1]
    names = {n.lower() for n in (plan.get("person"), plan.get("place")) if n}
    names |= {label["name"].lower() for label in named.labels()}
    if plan.get("query", "").lower().strip("?!. ") in names:
        plan.pop("query")             # the name again, as words to look for
    if "person" in plan and not any(len(w) >= 3 and w in q for w in plan["person"].lower().split()):
        plan.pop("person")
    if "place" in plan:
        known = places.names_in_library(conn)
        target = known.get(plan["place"].lower())
        names = [n for n, v in known.items() if v == target] if target else [plan["place"].lower()]
        if not any(n in q for n in names):
            plan.pop("place")
    if plan["tool"] == "search" and not any(k in plan for k in ("query", "person", "place", "from", "to")):
        plan["query"] = question
    return plan


# -- step 2: the search --------------------------------------------------------------------------
def _filters(conn, plan: dict) -> tuple[dict, list[str]]:
    """The plan's filters as the app's; names the library does not know are left out (and noted)."""
    args = {k: plan[k] for k in ("kind", "from", "to", "person", "place") if k in plan}
    dropped = []
    for k in ("person", "place"):
        if k in args:
            try:
                claude._filters(conn, {k: args[k]})
            except claude.ToolError:
                dropped.append(args.pop(k))
    return claude._filters(conn, args), dropped


def _run(app, conn, plan: dict) -> dict:
    filters, dropped = _filters(conn, plan)
    if plan["tool"] == "places":
        return _places(conn, filters, dropped)
    st = {"enabled": True, "pictures": False, "picture_px": 384, "paths": False, "blur": True}
    text = plan.get("query", "")
    sort = plan.get("sort") or ("best" if text else "newest")
    args = {**{k: plan[k] for k in ("kind", "from", "to", "person", "place") if k in plan and plan[k] not in dropped},
            "query": text, "sort": sort, "limit": 50}
    try:
        data = json.loads(claude.search(app, conn, st, args).content[0]["text"])
    except claude.ToolError as e:
        raise AskError(str(e)) from e
    items = data.get("items", [])
    cids = ["c1:" + it["id"] for it in items]
    at = {"c1:" + it["id"]: it["match"]["at_s"] for it in items if it.get("match", {}).get("at_s") is not None}
    lines = [_line(i + 1, it) for i, it in enumerate(items[:SHOWN])]
    total = data.get("total", len(items))
    found = f"{total} found, the first {min(SHOWN, len(items))} shown" if total > SHOWN else f"{total} found"
    if data.get("note") and items:
        found += "; " + data["note"].lower().rstrip(".")
    if dropped:
        found += f"; nothing in the library is called {', '.join(dropped)}"
    return {"cids": cids, "at": at, "listing": "\n".join(lines), "found": found, "total": total}


def _line(n: int, it: dict) -> str:
    bits = [it.get("taken") or "date unknown", it["kind"]]
    if it.get("place"):
        bits.append(it["place"])
    if it.get("people"):
        bits.append("with " + ", ".join(it["people"]))
    if it.get("summary"):
        bits.append(f'"{it["summary"]}"')
    m = it.get("match") or {}
    if m.get("said"):
        bits.append(f'someone says "{m["said"]}"')
    elif m.get("seen"):
        bits.append(f"shows {m['seen']}")
    return f"[{n}] " + "; ".join(bits)


def _places(conn, filters: dict, dropped: list[str]) -> dict:
    where, args = library.filter_sql(filters)
    rows = conn.execute(
        f"SELECT mp.place_id, mp.cc, mp.city, mp.country, COUNT(*) AS n,"
        f" MIN(CASE WHEN {library.DATED} THEN m.taken_sort END) AS a, MAX(CASE WHEN {library.DATED} THEN m.taken_sort END) AS b"
        f" FROM media_place mp JOIN media m USING (content_id)"
        f" WHERE mp.cc IS NOT NULL AND {where} GROUP BY COALESCE(mp.place_id, mp.cc) ORDER BY a IS NULL, a", args).fetchall()
    lines, cids, out = [], [], []
    for i, r in enumerate(rows[:30]):
        a, b = (r["a"] or "")[:10], (r["b"] or "")[:10]
        span = "date unknown" if not a else a if a == b else f"{a} to {b}"
        where_ = f"{r['city']}, {r['country']}" if r["city"] else f"{r['country']} (town unknown)"
        lines.append(f"[{i + 1}] {where_}: {r['n']} photos and videos, {span}")
        out.append({"town": r["city"], "country": r["country"], "items": r["n"], "first": (r["a"] or "")[:10],
                    "last": (r["b"] or "")[:10]})
        first = conn.execute(           # one photo or video from each place, to show
            f"SELECT m.content_id FROM media_place mp JOIN media m USING (content_id)"
            f" WHERE COALESCE(mp.place_id, mp.cc)=? AND {where} ORDER BY {library.OLDEST_FIRST} LIMIT 1",
            [r["place_id"] if r["place_id"] is not None else r["cc"], *args]).fetchone()
        if first:
            cids.append(first[0])
    found = f"{len(rows)} places" + (f"; nothing in the library is called {', '.join(dropped)}" if dropped else "")
    return {"cids": cids, "at": {}, "listing": "\n".join(lines), "found": found, "total": len(rows), "places": out}


# -- step 3: the answer ---------------------------------------------------------------------------
def _clean_answer(text: str, n: int) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    js = ai_vlm.parse_json(text) if text.startswith("{") else None
    if isinstance(js, dict):
        text = str(js.get("answer") or next(iter(js.values()), ""))
    text = re.sub(r"\*\*|__|^#+ ", "", text, flags=re.M)      # no Markdown in the app
    text = re.sub(r"\[(\d+)\]", lambda m: m[0] if 1 <= int(m[1]) <= max(n, SHOWN) else "", text)
    text = " ".join(text.split())
    filler = re.match(r"(?:based on|according to|laut|anhand) (?:the |den |der )?[\w' ]{0,30}?"
                      r"(?:records|library|bibliothek|daten|einträgen?)[^,.]{0,20}, ", text, re.I)
    if filler and len(text) > filler.end():      # "Based on the library's records, ..." says nothing
        text = text[filler.end()].upper() + text[filler.end() + 1:]
    return text[:800]
