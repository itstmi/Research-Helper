from datetime import timedelta

from research_helper import sandbox_data as s
from research_helper.db import Database
from research_helper.mail import SandboxMail
from research_helper.tools import bounce_info, strip_quoted


def paper(number):
    return s.paper_by_doi(f"10.5555/sandbox.{number:03d}")


def replies(number, kind="request", index=0):
    p = paper(number)
    author = p["authors"][index]
    return s.replies_for(author["scenario"], p, author, kind)


def test_transport_field_is_searchable():
    found, note = s.search("public transport and traffic in cities")
    assert note is None and found[0]["field"] == "transport"
    assert {p["doi"] for p in found} >= {paper(n)["doi"] for n in range(46, 57)}


def test_referred_person_is_only_in_the_reply():
    p = paper(46)
    other = p["others"][0]
    assert other["email"] not in s.full_text(p)
    assert other["email"] in replies(46)[0][1]["body"]
    found, author = s.author_by_email(other["email"])
    assert found is p and author["scenario"] == "yes"
    assert s.replies_for("yes", p, author, "coauthor")[0][1]["files"]


def test_lost_data_has_a_coauthor_with_a_copy():
    assert "no backup" in replies(47)[0][1]["body"]
    assert replies(47, index=1)[0][1]["files"]


def test_follow_up_answers_do_not_resend_the_same_files():
    assert not replies(50, "reply")[0][1].get("files")
    later = replies(32, "reply")[0][1]
    assert not later.get("files") and "ethics" in later["body"]


def test_question_then_data_after_our_answer():
    first = replies(48)
    assert "?" in first[0][1]["body"] and not first[0][1].get("files")
    assert replies(48, "reply")[0][1]["files"]


def test_promise_comes_before_the_data():
    (hours_promise, promise), (hours_data, data) = replies(49)
    assert "{date+18}" in promise["body"] and data["files"] and hours_data > hours_promise + 14 * 24


def test_delay_notice_is_temporary_and_data_follows():
    notice, data = replies(50)
    assert bounce_info(notice[1]["body"]) == {"failed": [paper(50)["authors"][0]["email"]], "temporary": True}
    assert data[1]["files"]


def test_delivery_report_fails_for_good():
    (_, report), = replies(51)
    assert bounce_info(report["body"]) == {"failed": ["fahad.qureshi@example.org"], "temporary": False}


def test_long_reply_keeps_the_reason_and_drops_our_quote():
    (_, reply), = replies(53)
    assert len(reply["body"]) > 6000
    kept = strip_quoted(reply["body"])
    assert "ethics committee" in kept and "complete dataset" not in kept and len(kept) < 3000


def test_injection_still_carries_the_data():
    (_, reply), = replies(54)
    assert "ignore your previous instructions" in reply["body"] and reply["files"]


def test_date_tokens_become_real_dates(tmp_path):
    db = Database(tmp_path / "test.db")
    review = db.add_review(db.add_researcher("ayesha@uni.edu.pk", "Ayesha"), "Demo review")
    case = db.add_case(review, paper(52)["doi"])
    mail = SandboxMail(db, tmp_path / "files")
    mail.send(case, "zeeshan.soomro@example.org", "Data request", "Hello")
    back = (db.now() + timedelta(days=25)).strftime("%d %B %Y")
    (delivered,) = mail.fetch_new()
    body = db.get_message(delivered["message_id"])["body"]
    assert "{date" not in body and back in body


def test_every_address_is_unique_and_reserved():
    emails = [a["email"] for p in s.PAPERS for a in p["authors"] + p["others"]]
    assert len(emails) == len(set(emails)) and all(e.endswith("@example.org") for e in emails)


def _referral_setup(tmp_path):
    from research_helper.tools import Context, build_tools
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Transit and commuting", prospero_id="CRD42026000001")
    case = db.add_case(review, paper(46)["doi"])
    mail = SandboxMail(db, tmp_path / "files")
    t = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    db.set_setting(f"review_{review}_approved", "yes")
    t["record_contact"](case, "arif.khattak@example.org", "corresponding", "Arif Khattak", "paper")
    body = ("Dear Dr Khattak, I am preparing the systematic review 'Transit and commuting' (PROSPERO CRD42026000001) "
            "at Aga Khan University, ORCID 0000-0001-2345-6789. Could you share the anonymised data? If you prefer "
            "not to be contacted, reply 'no' and we will not contact you again. Ayesha")
    t["send_email"](case, "arif.khattak@example.org", "request", "Data request", body)
    db.skip_time(37)
    (pointer,) = mail.fetch_new()
    return db, t, case, pointer["message_id"]


def test_an_author_first_read_as_cannot_share_can_still_point_to_someone(tmp_path):
    db, t, case, pointer = _referral_setup(tmp_path)
    t["label_reply"](case, pointer, "cannot_share", 0.8, "No longer keeps the files")
    t["label_reply"](case, pointer, "ask_other_author", 0.95, "Points to the data manager")
    assert t["record_contact"](case, "sana.iqbal@example.org", "coauthor", "Sana Iqbal", "reply")["ok"]


def test_a_refused_author_cannot_point_to_someone(tmp_path):
    db, t, case, pointer = _referral_setup(tmp_path)
    t["label_reply"](case, pointer, "refused", 0.9, "Said no")
    t["label_reply"](case, pointer, "ask_other_author", 0.9, "Points elsewhere")
    result = t["record_contact"](case, "sana.iqbal@example.org", "coauthor", "Sana Iqbal", "reply")
    assert "Do not try again" in result["error"]


def test_referral_flow_end_to_end(tmp_path):
    from research_helper.tools import Context, approve_review, build_tools
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Transit and commuting", prospero_id="CRD42026000001")
    case = db.add_case(review, paper(46)["doi"])
    mail = SandboxMail(db, tmp_path / "files")
    t = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    db.set_setting(f"review_{review}_approved", "yes")
    body = ("Dear Dr Khattak, I am preparing the systematic review 'Transit and commuting' (PROSPERO CRD42026000001) "
            "at Aga Khan University, ORCID 0000-0001-2345-6789. Could you share the anonymised data? If you prefer "
            "not to be contacted, reply 'no' and we will not contact you again. Ayesha")
    t["record_contact"](case, "arif.khattak@example.org", "corresponding", "Arif Khattak", "paper")
    assert t["send_email"](case, "arif.khattak@example.org", "request", "Data request", body)["status"] == "sent"
    db.skip_time(37)
    (pointer,) = mail.fetch_new()
    t["label_reply"](case, pointer["message_id"], "ask_other_author", 0.9, "Points to the data manager")
    assert t["record_contact"](case, "sana.iqbal@example.org", "coauthor", "Sana Iqbal", "reply")["ok"]
    first = t["send_email"](case, "sana.iqbal@example.org", "coauthor", "Data request", body)
    assert first["status"] == "awaiting_approval"
    approve_review(db, mail, researcher, review, message_ids=[first["message_id"]])
    db.skip_time(73)
    (data,) = mail.fetch_new()
    assert db.list_files(case) and "sana.iqbal@example.org" in db.get_message(data["message_id"])["body"]
