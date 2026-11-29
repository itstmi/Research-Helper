import pytest

from research_helper import sandbox_data
from research_helper.db import Database
from research_helper.files import describe_table, verify_checksum
from research_helper.mail import SandboxMail
from research_helper.sources import email_in_source, find_upon_request


@pytest.fixture
def setup(tmp_path):
    db = Database(tmp_path / "test.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha")
    review = db.add_review(researcher, "Demo review")
    mail = SandboxMail(db, tmp_path / "files")
    return db, review, mail


def test_every_sandbox_paper_has_statement_and_listed_email():
    for paper in sandbox_data.PAPERS:
        text = sandbox_data.full_text(paper)
        # Paper 9 has public data and paper 10 offers none; every other paper offers data on request.
        if paper["doi"] not in ("10.5555/sandbox.009", "10.5555/sandbox.010"):
            assert find_upon_request(paper["statement"], in_data_statement=True), paper["doi"]
        for author in paper["authors"]:
            assert email_in_source(author["email"], text)


def test_yes_reply_arrives_after_three_days_with_file(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.001")
    mail.send(case, "ayesha.rahman@example.org", "Data request", "Dear Dr Rahman ...")

    db.skip_time(48)
    assert mail.fetch_new() == []

    db.skip_time(25)
    delivered = mail.fetch_new()
    assert len(delivered) == 1
    files = db.list_files(case)
    assert files[0]["filename"] == "dataset.csv"
    assert verify_checksum(files[0]["path"], files[0]["sha256"])
    assert describe_table(files[0]["path"])["row_count"] == 120


def test_bounce_is_immediate(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.004")
    mail.send(case, "omar.farooq@example.org", "Data request", "Dear Dr Farooq ...")
    delivered = mail.fetch_new()
    body = db.list_messages(case)[-1]["body"]
    assert delivered and "could not be delivered" in body


def test_out_of_office_then_reply_after_reminder(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.008")
    mail.send(case, "zainab.abbas@example.org", "Data request", "...")
    mail.fetch_new()
    assert "out of office" in db.list_messages(case)[-1]["subject"].lower()
    assert db.list_files(case) == []
    mail.send(case, "zainab.abbas@example.org", "Reminder", "...", kind="reminder")
    db.skip_time(31)
    mail.fetch_new()
    assert db.list_files(case)


def test_sandbox_refuses_real_addresses(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.001")
    with pytest.raises(ValueError):
        mail.send(case, "someone@aku.edu", "Data request", "...")
