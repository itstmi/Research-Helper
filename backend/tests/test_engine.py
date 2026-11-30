import asyncio

import pytest

pytest.importorskip("google.adk")

from research_helper.db import Database
from research_helper.engine import Engine


class NoMail:
    def fetch_new(self):
        return []


def test_four_papers_at_a_time_and_one_run_per_paper(tmp_path):
    db = Database(tmp_path / "e.db")
    researcher = db.add_researcher("e@uni.edu.pk", "E")
    review = db.add_review(researcher, "R", prospero_id="CRD42026000001")
    now = db.now().isoformat(timespec="seconds")
    for n in range(9):
        case = db.add_case(review, f"10.1/{n}")
        db.update_case(case, state="working", next_wake_at=now)

    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.case_locks = db, NoMail(), {}
    running, peak, seen = 0, 0, []

    async def fake_wake(case_id, reason):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        seen.append(case_id)
        await asyncio.sleep(0.05)
        running -= 1

    engine.wake = fake_wake

    async def go():
        Engine.slots = asyncio.Semaphore(4)
        await asyncio.gather(engine.tick(), engine.tick())

    asyncio.run(go())
    assert peak == 4
    assert sorted(seen) == sorted(set(seen)) and len(seen) == 9


def test_search_that_ends_without_finish_is_closed(tmp_path):
    db = Database(tmp_path / "s.db")
    researcher = db.add_researcher("s@uni.edu.pk", "S")
    review = db.add_review(researcher, "R", input_kind="topic", topic="zinc pneumonia", paper_target=5)

    class Sessions:
        async def create_session(self, **kwargs):
            return type("S", (), {"id": "x"})()

    class Finder:
        session_service = Sessions()

        async def run_async(self, **kwargs):
            if False:
                yield None

    engine = Engine.__new__(Engine)
    engine.db, engine.finder, engine.search_locks = db, Finder(), {}
    asyncio.run(engine.search(review))
    assert db.get_review_by_id(review)["search_state"] == "done"
    assert [e["action"] for e in db.list_review_events(review, researcher)] == ["search_started", "search_finished"]


def test_reply_wakes_a_case_whatever_it_waited_for(tmp_path):
    db = Database(tmp_path / "r.db")
    researcher = db.add_researcher("r@uni.edu.pk", "R")
    review = db.add_review(researcher, "R", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.1/r")
    db.update_case(case, state="waiting_researcher", next_wake_at=None)

    class OneReply:
        def fetch_new(self):
            return [{"case_id": case, "message_id": 1}]

    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.case_locks = db, OneReply(), {}
    seen = []

    async def fake_wake(case_id, reason):
        seen.append(case_id)

    engine.wake = fake_wake

    async def go():
        Engine.slots = asyncio.Semaphore(4)
        await engine.tick()

    asyncio.run(go())
    assert seen == [case]


def test_papers_found_in_a_round_are_read_in_the_same_round(tmp_path):
    db = Database(tmp_path / "n.db")
    researcher = db.add_researcher("n@uni.edu.pk", "N")
    review = db.add_review(researcher, "R", input_kind="topic", topic="zero tillage", paper_target=5)
    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.case_locks = db, NoMail(), {}
    woken = []

    async def fake_search(review_id):
        case = db.add_case(review_id, "10.5555/sandbox.017")
        db.update_case(case, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))
        db.set_search_state(review_id, "done")

    async def fake_wake(case_id, reason):
        woken.append(case_id)

    engine.search, engine.wake = fake_search, fake_wake

    async def go():
        Engine.slots = asyncio.Semaphore(4)
        await engine.tick()

    asyncio.run(go())
    assert len(woken) == 1
