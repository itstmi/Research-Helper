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
    public = db.add_case(review, "10.1/d")
    db.update_case(public, data_route="found", state="closed")
    db.add_data_link(public, "https://doi.org/10.5281/zenodo.1", "Zenodo", "data statement")
    t = prisma_report(db, review, researcher)["totals"]
    assert t["papers"] == t["not_asked"] + t["requested"] == 4
    assert t["data_public"] == 1 and t["not_asked"] == 2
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


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE researchers (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
                orcid TEXT, institution TEXT, supervisor TEXT, password_hash TEXT, created_at TEXT NOT NULL);
            CREATE TABLE reviews (id INTEGER PRIMARY KEY, researcher_id INTEGER NOT NULL, title TEXT NOT NULL,
                prospero_id TEXT, created_at TEXT NOT NULL);
            CREATE TABLE cases (id INTEGER PRIMARY KEY, review_id INTEGER NOT NULL, doi TEXT NOT NULL, title TEXT,
                statement TEXT, state TEXT NOT NULL DEFAULT 'new', step TEXT NOT NULL DEFAULT 'request',
                next_wake_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (review_id, doi));
            CREATE TABLE events (id INTEGER PRIMARY KEY, case_id INTEGER, agent TEXT NOT NULL, action TEXT NOT NULL,
                detail TEXT NOT NULL, created_at TEXT NOT NULL);
            INSERT INTO researchers VALUES (1, 'a@b.pk', 'A', NULL, NULL, NULL, NULL, '2026-01-01');
            INSERT INTO reviews VALUES (1, 1, 'Old review', NULL, '2026-01-01');
            INSERT INTO cases (id, review_id, doi, created_at, updated_at) VALUES (1, 1, '10.1/a', 'x', 'x');
        """)
    db = Database(path)
    assert db.get_review_by_id(1)["input_kind"] == "dois"
    assert db.get_case(1)["origin"] == "dois"
    db.log_event("paper_finder", "searched", {"query": "x"}, review_id=1)


def test_review_events_include_review_level_events(db):
    researcher, review, case = make_case(db)
    db.log_event("paper_finder", "searched", {"query": "tb"}, review_id=review)
    db.log_event("orchestrator", "decision", {"decision": "ask"}, case_id=case)
    actions = [e["action"] for e in db.list_review_events(review, researcher)]
    assert actions == ["searched", "decision"]
    other = db.add_researcher("x@y.pk", "X")
    assert db.list_review_events(review, other) == []


def test_topic_review_starts_searching(db):
    researcher = db.add_researcher("t@u.pk", "T")
    review = db.add_review(researcher, "Topic review", input_kind="topic", topic="vitamin d tb", paper_target=5)
    assert db.searching_reviews() == [review]
    db.set_search_state(review, "done")
    assert db.searching_reviews() == []


def test_usage_adds_up_per_agent(db):
    db.add_usage("correspondence", 100, 20)
    db.add_usage("correspondence", 50, 5)
    db.add_usage("orchestrator", 10, 1)
    assert db.usage() == {"correspondence": {"calls": 2, "tokens_in": 150, "tokens_out": 25},
                          "orchestrator": {"calls": 1, "tokens_in": 10, "tokens_out": 1}}


def test_update_researcher(tmp_path):
    from research_helper.db import Database
    db = Database(tmp_path / "t.db")
    rid = db.add_researcher("x@uni.edu.pk", "Old Name", orcid="0000-0002-1825-0097", institution="Old")
    db.update_researcher(rid, "New Name", "0000-0002-1825-0097", "New Uni", None)
    r = db.get_researcher(rid)
    assert (r["name"], r["institution"], r["supervisor"], r["email"]) == ("New Name", "New Uni", None, "x@uni.edu.pk")


def test_delete_researcher_removes_everything_of_theirs_and_nothing_else(tmp_path):
    from research_helper.files import store_file
    db = Database(tmp_path / "d.db")
    gone, kept = db.add_researcher("gone@uni.edu.pk", "Gone"), db.add_researcher("kept@uni.edu.pk", "Kept")
    for who in (gone, kept):
        review = db.add_review(who, "R", prospero_id="CRD42026000001")
        case = db.add_case(review, f"10.1/{who}")
        contact = db.add_contact(case, f"a{who}@example.org", "corresponding", "x", "x")
        message = db.add_message(case, "out", "Dear", status="awaiting_approval", contact_id=contact, kind="request")
        db.set_setting(f"pending_to_{message}", "a@example.org")
        db.set_setting(f"review_{review}_approved", "yes")
        store_file(db, tmp_path / "files", case, "data.csv", "a,b\n1,2\n", message_id=message)
        db.log_event("orchestrator", "decision", {"decision": "x"}, case_id=case)
        run = db.start_run("orchestrator", "why", "in", review_id=review, case_id=case)
        db.add_run_step(run, "orchestrator", "thinking", None, "t")
        db.add_session(f"token{who}", who, "2999-01-01")
        db.save_gmail_account(who, f"mail{who}@gmail.com", "sealed")
        db.save_gmail_thread(case, who, f"a{who}@example.org", "t1", None, [])
        db.log_event("researcher", "gmail_connected", {"email": f"mail{who}@gmail.com"})
    paths = db.delete_researcher(gone)
    assert len(paths) == 1
    with db.connect() as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
        settings = [r[0] for r in conn.execute("SELECT key FROM settings")]
    for table in ("researchers", "reviews", "cases", "contacts", "messages", "files", "runs", "run_steps", "sessions",
                  "gmail_accounts", "gmail_threads"):
        assert counts[table] == 1, table
    assert counts["events"] == 2 and len(settings) == 2
    assert db.get_researcher(kept) and db.get_researcher(gone) is None


def test_a_reused_id_never_inherits_old_settings(tmp_path):
    db = Database(tmp_path / "reuse.db")
    researcher = db.add_researcher("re@uni.edu.pk", "Re")
    review = db.add_review(researcher, "Old")
    case = db.add_case(review, "10.1/old")
    db.set_setting(f"review_{review}_approved", "yes")
    db.set_setting(f"case_{case}_policy", "{}")
    with db.connect() as conn:
        conn.execute("DELETE FROM cases WHERE id = ?", (case,))
        conn.execute("DELETE FROM reviews WHERE id = ?", (review,))
    again = db.add_review(researcher, "New")
    assert again == review and db.get_setting(f"review_{again}_approved") is None
    assert db.get_setting(f"case_{db.add_case(again, '10.1/new')}_policy") is None


def test_report_dates_are_pakistan_dates_and_an_editor_reply_is_not_an_investigator_reply(tmp_path):
    from research_helper.report import local_date, prisma_report
    assert local_date("2026-12-01T20:30:00+00:00") == "2026-12-02"
    db = Database(tmp_path / "rep.db")
    researcher = db.add_researcher("rp@uni.edu.pk", "Rp")
    review = db.add_review(researcher, "R")
    case = db.add_case(review, "10.1/ed")
    db.add_message(case, "out", "x", status="sent", kind="request")
    db.add_message(case, "in", "From: editor@j.org\n\nWe will look into it.", status="labelled", label="editor_reply")
    totals = prisma_report(db, review, researcher)["totals"]
    assert totals["replied"] == 0 and totals["no_response"] == 1
