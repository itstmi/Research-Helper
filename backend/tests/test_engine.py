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
