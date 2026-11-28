from datetime import timedelta

import pytest

from research_helper.db import Database


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.db")


def make_case(db):
    researcher = db.add_researcher("Ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789")
    review = db.add_review(researcher, "Vitamin D and TB", prospero_id="CRD42026000001")
    case = db.add_case(review, " 10.1000/XYZ ")
    return researcher, review, case


def test_case_is_only_visible_to_its_owner(db):
    owner, review, case = make_case(db)
    other = db.add_researcher("bilal@uni.edu.pk", "Bilal")

    assert db.get_case_for_researcher(case, owner)["doi"] == "10.1000/xyz"
    assert db.get_case_for_researcher(case, other) is None
    assert db.list_cases(review, other) == []


def test_update_case_rejects_unknown_fields(db):
    _, _, case = make_case(db)
    with pytest.raises(ValueError):
        db.update_case(case, review_id=99)


def test_time_skip_makes_case_due(db):
    _, _, case = make_case(db)
    wake = (db.now() + timedelta(days=14)).isoformat(timespec="seconds")
    db.update_case(case, next_wake_at=wake)
    assert db.due_cases() == []

    db.skip_time(24 * 14 + 1)
    assert [c["id"] for c in db.due_cases()] == [case]


def test_events_keep_detail_as_json(db):
    _, _, case = make_case(db)
    db.log_event("contact_finder", "found_email", {"email": "a@b.org", "source": "PMC"}, case_id=case)
    events = db.list_events(case_id=case)
    assert events[0]["detail"]["source"] == "PMC"


def test_report_boxes_always_add_up(tmp_path):
    from research_helper.report import prisma_report
    db = Database(tmp_path / "r.db")
    researcher = db.add_researcher("r@uni.edu.pk", "R")
    review = db.add_review(researcher, "Review", prospero_id="CRD42026000001")
    not_asked = db.add_case(review, "10.1/a")
    silent = db.add_case(review, "10.1/b")
    db.add_message(silent, "out", "Dear", status="sent", subject="s", kind="request")
    unclear = db.add_case(review, "10.1/c")
    db.add_message(unclear, "out", "Dear", status="sent", subject="s", kind="request")
    reply = db.add_message(unclear, "in", "Let me check", status="received", subject="re")
    db.update_message(reply, label="other", status="labelled")
    t = prisma_report(db, review, researcher)["totals"]
    assert t["papers"] == t["not_asked"] + t["requested"] == 3
    assert t["requested"] == t["replied"] + t["no_response"] == 2
    assert t["replied"] == t["data_received"] + t["partial"] + t["refused"] + t["needs_researcher"] + t["other_reply"] == 1


def test_splitting_the_old_shared_sandbox_keeps_only_your_records(tmp_path):
    db = Database(tmp_path / "s.db")
    mine = db.add_researcher("me@uni.edu.pk", "Me")
    other = db.add_researcher("you@uni.edu.pk", "You")
    my_case = db.add_case(db.add_review(mine, "Mine", prospero_id="CRD42026000001"), "10.1/a")
    their_case = db.add_case(db.add_review(other, "Theirs", prospero_id="CRD42026000002"), "10.1/b")
    db.add_message(their_case, "out", "x", status="sent", subject="s", kind="request")
    db.log_event("orchestrator", "decision", {"d": 1}, case_id=their_case)
    db.log_event("orchestrator", "decision", {"d": 2}, case_id=my_case)
    db.keep_only_researcher(mine)
    assert [r["title"] for r in db.list_reviews(mine)] == ["Mine"]
    assert db.list_reviews(other) == []
    assert db.get_researcher(other) is None
    assert len(db.list_events(case_id=my_case)) == 1
