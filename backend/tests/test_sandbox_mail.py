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
        # The detector must agree with how each made-up paper is meant to be grouped.
        offers = "request" in paper["statement"] and not paper.get("datasets")
        assert bool(find_upon_request(paper["statement"], in_data_statement=True)) == offers, paper["doi"]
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


def _rows(db, case):
    tables = [describe_table(f["path"]) for f in db.list_files(case) if f["filename"].endswith(".csv")]
    return sum(t["row_count"] for t in tables), set().union(*(t["distinct_values"].get("arm", []) or
                                                              next(iter([v for k, v in t["distinct_values"].items()
                                                                         if k in ("arm", "group", "loan", "creek")]), [])
                                                              for t in tables))


def test_data_comes_with_real_group_names_and_a_column_description(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.001")
    mail.send(case, "ayesha.rahman@example.org", "Data request", "Dear Dr Rahman")
    db.skip_time(73)
    mail.fetch_new()
    files = {f["filename"]: f for f in db.list_files(case)}
    assert set(files) == {"dataset.csv", "columns.txt"}
    table = describe_table(files["dataset.csv"]["path"])
    assert table["row_count"] == 120 and table["distinct_values"]["arm"] == ["placebo", "vitamin D"]
    text = describe_table(files["columns.txt"]["path"])["text"]
    assert "arm: study group: vitamin D or placebo" in text and "participant_id: anonymised code" in text


def test_partial_without_reason_sends_the_rest_when_asked(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.002")
    mail.send(case, "bilal.ahmed@example.org", "Data request", "Dear Dr Ahmed")
    db.skip_time(49)
    first = mail.fetch_new()
    body = db.get_message(first[0]["message_id"])["body"]
    assert "zinc group" in body and "because" not in body
    assert _rows(db, case)[0] == 100
    mail.send(case, "bilal.ahmed@example.org", "Re: data request", "Thank you, could you send the placebo group?", kind="reply")
    db.skip_time(49)
    assert len(mail.fetch_new()) == 1
    assert _rows(db, case)[0] == 200


def test_partial_with_a_reason_gives_the_reason(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.032")
    mail.send(case, "sumaira.baig@example.org", "Data request", "Dear Dr Baig")
    db.skip_time(49)
    body = db.get_message(mail.fetch_new()[0]["message_id"])["body"]
    assert "ethics committee does not allow it" in body


def test_agreement_then_the_researcher_sends_it_and_the_data_follows(setup):
    db, review, mail = setup
    case = db.add_case(review, "10.5555/sandbox.003")
    mail.send(case, "sana.malik@example.org", "Data request", "Dear Dr Malik")
    db.skip_time(25)
    assert "data use agreement" in db.get_message(mail.fetch_new()[0]["message_id"])["body"]
    mail.send(case, "sana.malik@example.org", "Re: data request", "Signed agreement attached.", kind="reply",
              attachment=("agreement.pdf", b"%PDF-1.4"))
    db.skip_time(49)
    assert len(mail.fetch_new()) == 1
    assert {f["filename"] for f in db.list_files(case)} == {"study_data.csv", "columns.txt"}

