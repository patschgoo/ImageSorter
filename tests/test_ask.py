"""Ask on this PC: the description model plans one search, ImageSorter runs it, the model answers."""

from __future__ import annotations

import json

import pytest

from imagesorter import ask
from imagesorter.ai import vlm as ai_vlm
from imagesorter.stages import understand as us

from test_app import call
from test_claude import server  # noqa: F401 - the library with Anna, a lake trip and a birthday


class FakeLm:
    """Plans by the question; answers with what it was given."""

    def __init__(self, plans: dict[str, object]):
        self.plans = plans
        self.prompts: list[str] = []

    def generate(self, pictures, prompt, system=None, max_pixels=0, max_new=0, should_stop=None):
        self.prompts.append(prompt)
        if prompt.startswith("Today is"):
            q = prompt.rsplit("Question: ", 1)[1].split("\n", 1)[0]
            plan = self.plans.get(q, {})
            return ai_vlm.Result(plan if isinstance(plan, str) else "```json\n" + json.dumps(plan) + "\n```", 300, 40)
        first = next((ln for ln in prompt.splitlines() if ln.startswith("[1]")), "")
        return ai_vlm.Result(f"<think></think>Found it: {first[4:60]} [1]. Also [99].", 400, 30)


@pytest.fixture
def lm(server, monkeypatch):  # noqa: F811
    fake = FakeLm({
        "When was Anna on a boat?": {"tool": "search", "query": "boat", "person": "Anna", "from": "", "to": "",
                                      "kind": "", "sort": "best"},
        "Where were we in 2024?": {"tool": "places", "from": "2024", "to": "2024"},
        "Show Zoe's birthday": {"tool": "search", "query": "", "person": "Zoe", "sort": "newest"},
        "Kerzen ausblasen?": "no json at all",
    })
    monkeypatch.setattr(us, "get_model", lambda folder, spec, gpu: fake)
    monkeypatch.setattr(ask.ai_models, "is_ready", lambda data_dir, spec: True)
    return fake


def test_a_question_becomes_one_search_and_an_answer(server, lm):  # noqa: F811
    r = ask.ask(server, "When was Anna on a boat?")
    assert r["plan"] == {"tool": "search", "query": "boat", "person": "Anna", "sort": "best"}
    lake = server.cid["lake.mp4"].split(":")[1]
    assert [i["id"] for i in r["items"]] == [lake]
    plan_prompt, answer_prompt = lm.prompts
    assert "Named people in the library: Anna." in plan_prompt and "Zurich" in plan_prompt   # Bob is hidden
    assert "Bob" not in plan_prompt
    assert '[1] 3 August 2024' in answer_prompt or "[1] 2024-08-03" in answer_prompt
    assert "Zurich, Switzerland" in answer_prompt and "with Anna" in answer_prompt and "A boat trip" in answer_prompt
    assert r["answer"].startswith("Found it:") and "[1]" in r["answer"] and "[99]" not in r["answer"]
    assert "think" not in r["answer"]


def test_where_questions_list_places_with_dates(server, lm):  # noqa: F811
    r = ask.ask(server, "Where were we in 2024?")
    assert r["places"] == [{"town": "Zurich", "country": "Switzerland", "items": 1, "first": "2024-08-03",
                            "last": "2024-08-03"}]
    assert "[1] Zurich, Switzerland: 1 photos and videos, 2024-08-03" in lm.prompts[1]
    assert r["items"][0]["id"] == server.cid["lake.mp4"].split(":")[1]


def test_unknown_names_and_bad_plans(server, lm):  # noqa: F811
    r = ask.ask(server, "Show Zoe's birthday")
    assert "nothing in the library is called Zoe" in lm.prompts[1]
    assert r["total"] == 3                           # the name is left out, not the whole search
    r = ask.ask(server, "Kerzen ausblasen?")         # no JSON: the question itself is searched
    assert r["plan"] == {"tool": "search", "query": "Kerzen ausblasen?"}
    with pytest.raises(ask.AskError):
        ask.ask(server, "   ")


def test_ask_needs_the_description_model_and_shares_nothing(server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ask.ai_models, "is_ready", lambda data_dir, spec: False)
    status, r, _ = call(server, "GET", "/api/ask")
    assert status == 200 and r["ready"] is False and r["model"]
    status, r, _ = call(server, "POST", "/api/ask", {"question": "boat?"})
    assert status == 409 and "Describe videos" in r["error"]


def test_ask_over_the_api_works_with_claude_off(server, lm):  # noqa: F811
    status, r, _ = call(server, "POST", "/api/ask", {"question": "When was Anna on a boat?"})
    assert status == 200 and r["items"] and r["took_s"] >= 0
    with server.db() as c:
        assert c.execute("SELECT COUNT(*) FROM claude_log").fetchone()[0] == 0     # nothing went to Claude


def test_a_plan_keeps_only_what_the_question_says(server):  # noqa: F811
    guess = {"tool": "places", "query": "rocket launch", "person": "Anna", "place": "Zurich", "from": "2019",
             "to": "2026", "kind": "photo"}
    plan = ask._clean_plan(guess, "Which photos show a rocket launch?")
    assert plan["tool"] == "search" and "from" not in plan and "to" not in plan      # no "where", no time
    with server.db() as c:
        plan = ask._grounded(c, plan, "Which photos show a rocket launch?")
    assert plan == {"tool": "search", "query": "rocket launch", "kind": "photo"}    # nobody, nowhere named
    plan = ask._clean_plan({"tool": "places", "person": "Anna", "from": "2024"}, "Where was Anna in 2024?")
    with server.db() as c:
        assert ask._grounded(c, plan, "Where was Anna in 2024?") == {"tool": "places", "person": "Anna", "from": "2024"}
        assert ask._grounded(c, {"tool": "search", "place": "Zurich"}, "Fotos aus Zürich")["place"] == "Zurich"
    with server.db() as c:      # what the question names, the plan gets, even when the model left it out
        assert ask._grounded(c, {"tool": "search", "query": "Anna"}, "When was Anna in Zurich in 2024?") == \
            {"tool": "search", "person": "Anna", "place": "Zurich", "from": "2024", "to": "2024"}
    assert ask._clean_answer("We were in **Zurich** [1].", 1) == "We were in Zurich [1]."
    assert ask._clean_answer("Based on the library's records, Mia was in Baikonur [1].", 1) == "Mia was in Baikonur [1]."


def test_one_question_at_a_time(server, lm, monkeypatch):  # noqa: F811
    """A phone sending many questions at once: they take turns, and beyond a few the PC says it is busy."""
    import threading

    gate, running, most = threading.Event(), [0], [0]
    real = lm.generate

    def slow(*a, **k):
        running[0] += 1
        most[0] = max(most[0], running[0])
        gate.wait(5)
        running[0] -= 1
        return real(*a, **k)

    monkeypatch.setattr(lm, "generate", slow)
    results, errors = [], []

    def one():
        try:
            results.append(ask.ask(server, "When was Anna on a boat?"))
        except ask.AskError as e:
            errors.append(str(e))

    threads = [threading.Thread(target=one) for _ in range(1 + ask.MAX_WAITING + 2)]
    threads[0].start()
    for _ in range(100):           # the first one is answering
        if running[0]:
            break
        threading.Event().wait(0.02)
    for t in threads[1:]:
        t.start()
    for _ in range(100):
        if len(errors) == 2:
            break
        threading.Event().wait(0.02)
    gate.set()
    for t in threads:
        t.join(10)
    assert most[0] == 1
    assert len(results) == 1 + ask.MAX_WAITING and len(errors) == 2 and "Try again" in errors[0]
