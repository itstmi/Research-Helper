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
