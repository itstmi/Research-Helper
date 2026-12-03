from datetime import timedelta

from research_helper import clock
from research_helper.db import Database
from research_helper.mail import SandboxMail


def setup(tmp_path):
    db = Database(tmp_path / "test.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha")
    review = db.add_review(researcher, "Demo review")
    return db, review, SandboxMail(db, tmp_path / "files")


def test_approval_blocks_the_clock(tmp_path):
    db, review, _ = setup(tmp_path)
    case = db.add_case(review, "10.5555/sandbox.001", title="Vitamin D trial")
    db.add_message(case, "out", "Dear Dr Rahman", status="awaiting_approval", subject="Data request")
    assert clock.next_step(db, review)["kind"] == "approve"
    assert clock.next_step(db, review)["what"].startswith("Approve the waiting email.")
    assert clock.jump(db, review) is None
    db.add_message(case, "out", "Dear Dr Rahman", status="awaiting_approval", subject="Data request")
    assert clock.next_step(db, review)["what"].startswith("Approve the 2 waiting emails.")


def test_jump_lands_on_the_next_reply(tmp_path):
    db, review, mail = setup(tmp_path)
    case = db.add_case(review, "10.5555/sandbox.001", title="Vitamin D trial")
    wake = (db.now() + timedelta(days=14)).isoformat(timespec="seconds")
    db.update_case(case, state="waiting_reply", step="request", next_wake_at=wake)
    mail.send(case, "ayesha.rahman@example.org", "Data request", "Dear Dr Rahman")  # replies after 72 hours

    step = clock.next_step(db, review)
    assert step["kind"] == "later" and "Ayesha Rahman" in step["what"]
    before = db.now()
    assert clock.jump(db, review)
    moved = (db.now() - before).total_seconds() / 3600
    assert 72 <= moved < 72.1
    assert len(mail.fetch_new()) == 1


def test_reminder_is_named_and_done_when_settled(tmp_path):
    db, review, _ = setup(tmp_path)
    case = db.add_case(review, "10.5555/sandbox.007", title="Probiotics trial")
    wake = (db.now() + timedelta(days=14)).isoformat(timespec="seconds")
    db.update_case(case, state="waiting_reply", step="request", next_wake_at=wake)
    db.add_message(case, "out", "Dear Dr Shah", status="sent", subject="Data request", kind="request")
    assert clock.next_step(db, review)["what"].startswith("No reply to the request yet, so the reminder is due")
    db.add_message(case, "out", "Dear Dr Shah, a reminder", status="sent", subject="Reminder", kind="reminder")
    assert "co-author" in clock.next_step(db, review)["what"]

    db.update_case(case, state="closed", next_wake_at=None)
    step = clock.next_step(db, review)
    assert step["kind"] == "done" and clock.jump(db, review) is None


def test_new_paper_is_not_called_a_reminder(tmp_path):
    db, review, _ = setup(tmp_path)
    case = db.add_case(review, "10.5555/sandbox.017", title="Zero tillage wheat")
    db.update_case(case, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))
    step = clock.next_step(db, review)
    assert step["kind"] == "due" and "reminder" not in step["what"]
