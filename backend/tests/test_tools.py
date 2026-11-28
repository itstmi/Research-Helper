import pytest

from research_helper.db import Database
from research_helper.mail import SandboxMail
from research_helper.tools import Context, approve_review, build_tools

GOOD_BODY = (
    "Dear Dr Rahman, I am preparing the systematic review 'Vitamin D in TB' (PROSPERO CRD42026000001) "
    "at Aga Khan University, ORCID 0000-0001-2345-6789. Could you share the anonymised participant data? "
    "If you prefer not to be contacted, reply 'no' and we will not contact you again."
)


@pytest.fixture
def tools(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.5555/sandbox.001")
    mail = SandboxMail(db, tmp_path / "files")
    tools = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    return db, mail, tools, case, researcher


def test_invented_email_is_rejected(tools):
    db, _, t, case, _ = tools
    assert "error" in t["record_contact"](case, "a.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    assert t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")["ok"]


def test_email_without_trust_details_is_blocked(tools):
    db, _, t, case, _ = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    result = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request",
                             "Hi, send data please http://x.y")
    assert result["error"]
    assert any("Links" in p for p in result["problems"])
    assert any("ORCID" in p for p in result["problems"])


def test_first_email_waits_for_approval_then_sends(tools):
    db, mail, t, case, researcher = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    result = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)
    assert result["status"] == "awaiting_approval"

    approve_review(db, mail, researcher, db.list_reviews(researcher)[0]["id"])
    statuses = [m["status"] for m in db.list_messages(case)]
    assert statuses == ["sent"]

    again = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)
    assert "A request was already sent for this case" in again["problems"]


def test_reminder_only_after_fourteen_days(tools):
    db, mail, t, case, researcher = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    approve_review(db, mail, researcher, db.list_reviews(researcher)[0]["id"])
    t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)

    early = t["send_email"](case, "ayesha.rahman@example.org", "reminder", "Reminder", GOOD_BODY)
    assert any("14 days" in p for p in early["problems"])

    db.skip_time(14 * 24 + 1)
    assert t["send_email"](case, "ayesha.rahman@example.org", "reminder", "Reminder", GOOD_BODY)["status"] == "sent"


def test_cannot_step_backwards(tools):
    db, _, t, case, _ = tools
    db.update_case(case, step="coauthor")
    assert "error" in t["set_next_step"](case, "request", "working", 1, "test")


def test_live_mailbox_keeps_drafts_without_gmail(tmp_path):
    pytest.importorskip("httpx")
    from research_helper.gmail import Gmail
    from research_helper.mail import LiveMail
    db = Database(tmp_path / "live.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.5555/sandbox.001")
    db.set_setting(f"review_{review}_approved", "yes")
    mail = LiveMail(db, Gmail("", "", "", ""), tmp_path)
    tools = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path, sandbox=True)).values() for f in group}
    tools["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    result = tools["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)
    assert result["status"] == "awaiting_approval"
    assert [m["status"] for m in db.list_messages(case)] == ["awaiting_approval"]
