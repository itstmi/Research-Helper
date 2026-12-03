import pytest

from research_helper.db import Database
from research_helper.mail import SandboxMail
from research_helper.tools import Context, approve_review, build_tools, edit_waiting_email

BODY = (
    "Dear Dr Rahman, I am preparing the systematic review 'Vitamin D in TB' (PROSPERO CRD42026000001) "
    "at Aga Khan University, ORCID 0000-0001-2345-6789. Could you share the anonymised participant data? "
    "If you prefer not to be contacted, reply 'no' and we will not contact you again. Ayesha"
)
AUTHOR = "ayesha.rahman@example.org"


@pytest.fixture
def setup(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.5555/sandbox.001")
    mail = SandboxMail(db, tmp_path / "files")
    t = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    t["record_contact"](case, AUTHOR, "corresponding", "Ayesha Rahman", "paper")
    draft = t["send_email"](case, AUTHOR, "request", "Data request", BODY)
    assert draft["status"] == "awaiting_approval"
    return db, mail, researcher, review, draft["message_id"]


def test_the_researcher_edits_one_waiting_email_and_it_is_sent_as_edited(setup):
    db, mail, researcher, review, draft = setup
    edited = BODY.replace("Could you share", "Would you be able to share")
    assert edit_waiting_email(db, researcher, review, draft, "  Data   request ", edited) == {"ok": True}
    message = db.get_message(draft)
    assert message["body"] == edited and message["subject"] == "Data request"
    assert approve_review(db, mail, researcher, review, message_ids=[draft])["sent"] == [draft]
    assert db.get_message(draft)["body"] == edited


def test_an_edit_that_breaks_a_rule_is_not_saved(setup):
    db, _, researcher, review, draft = setup
    result = edit_waiting_email(db, researcher, review, draft, "Data request",
                                BODY.replace("ORCID 0000-0001-2345-6789", "") + " See https://example.org")
    assert any("ORCID" in p for p in result["problems"]) and any("Links" in p for p in result["problems"])
    assert db.get_message(draft)["body"] == BODY
    assert "error" in edit_waiting_email(db, researcher, review, draft, "", BODY)


def test_only_a_waiting_email_of_ones_own_review_can_be_edited(setup):
    db, mail, researcher, review, draft = setup
    other = db.add_researcher("someone@uni.edu.pk", "Someone")
    assert "error" in edit_waiting_email(db, other, review, draft, "Data request", BODY)
    approve_review(db, mail, researcher, review, message_ids=[draft])
    assert "error" in edit_waiting_email(db, researcher, review, draft, "Data request", BODY + " Thanks")
    assert db.get_message(draft)["body"] == BODY
