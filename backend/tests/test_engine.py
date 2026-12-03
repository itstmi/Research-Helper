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

    deleted = []

    class Sessions:
        async def create_session(self, **kwargs):
            return type("S", (), {"id": "x"})()

        async def delete_session(self, **kwargs):
            deleted.append(kwargs["session_id"])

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
        delivered = False

        def fetch_new(self):
            if self.delivered:
                return []
            self.delivered = True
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


def test_a_bounce_that_arrives_while_the_agents_work_is_read_in_the_same_tick(tmp_path):
    db = Database(tmp_path / "b.db")
    researcher = db.add_researcher("b@uni.edu.pk", "B")
    review = db.add_review(researcher, "R", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.1/b")
    db.update_case(case, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))

    class BounceLater:
        calls = 0

        def fetch_new(self):
            # Nothing at the start of the round; the bounce lands while the orchestrator sends the email.
            self.calls += 1
            return [{"case_id": case, "message_id": 9}] if self.calls == 2 else []

    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.case_locks = db, BounceLater(), {}
    reasons = []

    async def fake_wake(case_id, reason):
        reasons.append(reason)
        db.update_case(case_id, state="waiting_reply", next_wake_at="2999-01-01T00:00:00+00:00")

    engine.wake = fake_wake

    async def go():
        Engine.slots = asyncio.Semaphore(4)
        await engine.tick()

    asyncio.run(go())
    assert reasons == ["a new paper to read", "a reply arrived"]


def test_runs_keep_a_trace_with_input_steps_and_time(tmp_path):
    from research_helper import trace
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("t@uni.edu.pk", "T")
    review = db.add_review(researcher, "R", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.1/t")

    deleted = []

    class Sessions:
        async def create_session(self, **kwargs):
            return type("S", (), {"id": "x"})()

        async def delete_session(self, **kwargs):
            deleted.append(kwargs["session_id"])

    class Runner:
        session_service = Sessions()

        async def run_async(self, **kwargs):
            trace.step("orchestrator", "thinking", None, "The paper offers data on request.")
            trace.step("orchestrator", "tool_call", "read_case", {"case_id": case})
            if False:
                yield None

    engine = Engine.__new__(Engine)
    engine.db = db
    asyncio.run(engine._run(Runner(), "case-1", "Case id 1", "orchestrator", "a new paper to read",
                            review_id=review, case_id=case))
    runs = db.list_runs(review, researcher)
    assert len(runs) == 1 and runs[0]["input"] == "Case id 1" and runs[0]["seconds"] is not None
    assert [s["kind"] for s in runs[0]["steps"]] == ["thinking", "tool_call"]
    assert trace.CURRENT.get() is None
    # The run's in-memory session is dropped once the run ends, so the server's memory does not grow.
    assert deleted == ["x"]


def test_a_run_without_a_decision_retries_once_then_goes_to_the_researcher(tmp_path):
    db = Database(tmp_path / "stall.db")
    researcher = db.add_researcher("st@uni.edu.pk", "St")
    review = db.add_review(researcher, "R", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.1/stall")
    db.update_case(case, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))

    class Mail(NoMail):
        def notify(self, *args):
            pass

    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.case_locks = db, Mail(), {}
    runs = []

    async def silent_wake(case_id, reason):
        runs.append(case_id)  # the agent ends without set_next_step

    engine.wake = silent_wake

    async def go():
        Engine.slots = asyncio.Semaphore(4)
        await engine.tick()
        await engine.tick()  # not due again for an hour, so nothing runs
        db.skip_time(2)
        await engine.tick()

    asyncio.run(go())
    assert runs == [case, case]
    assert db.get_case(case)["state"] == "waiting_researcher"
    actions = [e["action"] for e in db.list_events(case_id=case)]
    assert "retry_later" in actions and "needs_you" in actions


def test_the_researchers_missing_part_is_the_reason_until_the_agents_act(tmp_path):
    db = Database(tmp_path / "more.db")
    researcher = db.add_researcher("more@uni.edu.pk", "More")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/more")
    db.update_case(case, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))
    db.set_setting(f"case_{case}_ask_more", "the placebo group is missing")

    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.case_locks = db, NoMail(), {}
    reasons = []

    async def acting_wake(case_id, reason):
        reasons.append(reason)
        later = (db.now() + __import__("datetime").timedelta(days=14)).isoformat(timespec="seconds")
        db.update_case(case_id, state="waiting_reply", next_wake_at=later)

    engine.wake = acting_wake

    async def go():
        Engine.slots = asyncio.Semaphore(4)
        await engine.tick()

    asyncio.run(go())
    assert reasons == ["the researcher says part of the data is still missing: the placebo group is missing"]
    assert not db.get_setting(f"case_{case}_ask_more")


def test_a_paper_handed_to_the_researcher_forgets_the_old_missing_part_request(tmp_path):
    db = Database(tmp_path / "forget.db")
    researcher = db.add_researcher("fg@uni.edu.pk", "Fg")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/fg")
    db.update_case(case, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))
    db.set_setting(f"case_{case}_ask_more", "the 6 month follow-up")

    class Mail(NoMail):
        def notify(self, *args):
            pass

    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.case_locks = db, Mail(), {}

    async def silent_wake(case_id, reason):
        pass

    engine.wake = silent_wake

    async def go():
        Engine.slots = asyncio.Semaphore(4)
        await engine.tick()
        db.skip_time(2)
        await engine.tick()

    asyncio.run(go())
    assert db.get_case(case)["state"] == "waiting_researcher"
    assert not db.get_setting(f"case_{case}_ask_more")


def test_the_wake_message_always_carries_the_researchers_note(tmp_path):
    db = Database(tmp_path / "note.db")
    researcher = db.add_researcher("nt@uni.edu.pk", "Nt", orcid="0000-0002-1825-0097", institution="AKU")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/nt")
    db.set_setting(f"case_{case}_ask_more", "the placebo group")
    engine = Engine.__new__(Engine)
    engine.db, engine.runner = db, None
    sent = []

    async def fake_run(runner, session, message, agent, reason, **kwargs):
        sent.append(message)

    engine._run = fake_run
    asyncio.run(engine.wake(case, "a reply arrived"))
    assert "a reply arrived" in sent[0] and "still missing: the placebo group" in sent[0]


def test_a_reply_on_a_closed_paper_says_so_and_the_wake_message_has_no_empty_supervisor(tmp_path):
    db = Database(tmp_path / "closed.db")
    researcher = db.add_researcher("cl@uni.edu.pk", "Cl", orcid="0000-0002-1825-0097", institution="AKU")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/cl")
    db.update_case(case, state="closed", step="closed", next_wake_at=None)

    class TwoReplies:
        def fetch_new(self):
            return [{"case_id": case, "message_id": 1}, {"case_id": case, "message_id": 2}]

    engine = Engine.__new__(Engine)
    engine.db, engine.mail, engine.runner = db, TwoReplies(), None
    assert engine._deliver() == {case: "a reply arrived on a paper that was already closed"}
    assert db.get_case(case)["state"] == "working"
    sent = []

    async def fake_run(runner, session, message, agent, reason, **kwargs):
        sent.append(message)

    engine._run = fake_run
    asyncio.run(engine.wake(case, "a reply arrived"))
    assert "supervisor" not in sent[0] and "AKU. Review: 'R'" in sent[0]


def test_a_paper_whose_email_was_stopped_at_approval_is_told_why(tmp_path):
    db = Database(tmp_path / "why.db")
    researcher = db.add_researcher("w@uni.edu.pk", "W")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/why")
    db.add_message(case, "out", "Dear", status="blocked", subject="s", kind="request")
    db.log_event("researcher", "email_blocked", {"problems": ["Missing institution: AKU"]}, case_id=case)
    db.update_case(case, state="working")
    engine = Engine.__new__(Engine)
    engine.db = db
    reason = engine._reason(db.get_case(case))
    assert "stopped at approval" in reason and "Missing institution: AKU" in reason
