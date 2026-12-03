from datetime import timedelta

import pytest

from research_helper import sandbox_data as s
from research_helper.db import Database
from research_helper.mail import SandboxMail
from research_helper.tools import Context, approve_review, build_tools

BODY = ("Dear colleague, I am preparing the systematic review 'Transport and traffic' (PROSPERO CRD42026000001) at "
        "Aga Khan University, ORCID 0000-0001-2345-6789. Could you share the anonymised data? If you prefer not to "
        "be contacted, reply 'no' and we will not contact you again. Ayesha")


class Lab:
    def __init__(self, tmp_path, number):
        self.db = Database(tmp_path / "t.db")
        self.researcher = self.db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                                 institution="Aga Khan University")
        self.review = self.db.add_review(self.researcher, "Transport and traffic", prospero_id="CRD42026000001")
        self.paper = s.paper_by_doi(f"10.5555/sandbox.{number:03d}")
        self.case = self.db.add_case(self.review, self.paper["doi"])
        self.mail = SandboxMail(self.db, tmp_path / "files")
        self.t = {f.__name__: f for group in build_tools(Context(self.db, self.mail, tmp_path / "files")).values()
                  for f in group}
        self.db.set_setting(f"review_{self.review}_approved", "yes")

    def __getattr__(self, name):
        tool = self.t[name]
        return lambda *args, **kwargs: tool(self.case, *args, **kwargs)

    def ok(self, result):
        assert "error" not in result and "problems" not in result, result
        return result

    def request(self):
        author = self.paper["authors"][0]
        self.ok(self.record_contact(author["email"], "corresponding", author["name"], "paper"))
        assert self.ok(self.send_email(author["email"], "request", "Data request", BODY))["status"] == "sent"

    def arrive(self, hours):
        self.db.skip_time(hours)
        return [m["message_id"] for m in self.mail.fetch_new()]

    def state(self):
        return self.db.get_case(self.case)


def test_lost_data_goes_to_the_coauthor_at_once(tmp_path):
    lab = Lab(tmp_path, 47)
    lab.request()
    (reply,) = lab.arrive(41)
    assert lab.ok(lab.label_reply(reply, "cannot_share", 0.9, "Data lost"))["contact_closed"] == "kashif.nawaz@example.org"
    lab.ok(lab.record_contact("ammara.sheikh@example.org", "coauthor", "Ammara Sheikh", "paper"))
    assert lab.ok(lab.send_email("ammara.sheikh@example.org", "coauthor", "Data request", BODY))["status"] == "sent"
    lab.ok(lab.set_next_step("coauthor", "waiting_reply", 168, "Asked the co-author", "Data lost"))
    assert lab.arrive(61) and lab.db.list_files(lab.case)
    lab.ok(lab.report_data_check("complete", "", "All there"))
    lab.ok(lab.set_next_step("closed", "data_received", 0, "Data received", "Complete"))


def test_question_answered_then_data(tmp_path):
    lab = Lab(tmp_path, 48)
    lab.request()
    (question,) = lab.arrive(31)
    lab.ok(lab.label_reply(question, "other", 0.9, "Asks what the review is about"))
    lab.ok(lab.send_email("hafsa.latif@example.org", "reply", "Re: data request", BODY))
    lab.ok(lab.set_next_step("request", "waiting_reply", 336, "Answered", "Question"))
    assert lab.arrive(37) and lab.db.list_files(lab.case)


def test_promise_waits_for_the_named_date(tmp_path):
    lab = Lab(tmp_path, 49)
    lab.request()
    (promise,) = lab.arrive(21)
    lab.ok(lab.label_reply(promise, "other", 0.9, "Will send later"))
    date = (lab.db.now() + timedelta(days=18)).date().isoformat()
    lab.ok(lab.set_next_step("request", "waiting_reply", 0, "Waiting", "Promised", wake_on=date))
    assert lab.arrive(17 * 24 - 20) and lab.db.list_files(lab.case)


def test_delay_notice_keeps_the_address_and_data_follows(tmp_path):
    lab = Lab(tmp_path, 50)
    lab.request()
    (notice,) = lab.arrive(2)
    assert "error" in lab.label_reply(notice, "bounce", 0.9, "Delayed")
    lab.ok(lab.label_reply(notice, "other", 0.9, "Only delayed"))
    assert all(c["status"] == "active" for c in lab.db.list_contacts(lab.case))
    (data,) = lab.arrive(71)
    lab.ok(lab.label_reply(data, "data_sent", 0.9, "Data"))
    lab.ok(lab.send_email("nasir.bhatti@example.org", "reply", "Re: data request", BODY))
    (answer,) = lab.arrive(25)
    assert "Everything I have" in lab.db.get_message(answer)["body"] and len(lab.db.list_files(lab.case)) == 2


def test_bounce_moves_to_the_coauthor(tmp_path):
    lab = Lab(tmp_path, 51)
    lab.request()
    (report,) = lab.arrive(1)
    assert lab.ok(lab.label_reply(report, "bounce", 0.95, "Failed"))["contact_closed"] == "fahad.qureshi@example.org"
    lab.ok(lab.record_contact("mehak.arshad@example.org", "coauthor", "Mehak Arshad", "paper"))
    lab.ok(lab.send_email("mehak.arshad@example.org", "coauthor", "Data request", BODY))
    lab.ok(lab.set_next_step("coauthor", "waiting_reply", 168, "Asked the co-author", "Bounce"))
    assert lab.arrive(73) and lab.db.list_files(lab.case)


def test_leave_then_reminder_after_return(tmp_path):
    lab = Lab(tmp_path, 52)
    lab.request()
    (note,) = lab.arrive(1)
    lab.ok(lab.label_reply(note, "out_of_office", 0.95, "On leave"))
    back = (lab.db.now() + timedelta(days=26)).date().isoformat()
    lab.ok(lab.set_next_step("request", "waiting_reply", 0, "Waiting", "On leave", wake_on=back))
    lab.db.skip_time(27 * 24)
    lab.ok(lab.send_email("zeeshan.soomro@example.org", "reminder", "Reminder", BODY))
    lab.ok(lab.set_next_step("reminder", "waiting_reply", 168, "Reminded", "Back from leave"))
    assert lab.arrive(31) and lab.db.list_files(lab.case)


@pytest.mark.parametrize("number,label", [(53, "partial_data"), (54, "data_sent")])
def test_files_arrive_and_close(tmp_path, number, label):
    lab = Lab(tmp_path, number)
    lab.request()
    (reply,) = lab.arrive(49)
    lab.ok(lab.label_reply(reply, label, 0.9, "Files"))
    lab.ok(lab.report_data_check("partial" if number == 53 else "complete", "", "Checked"))
    lab.ok(lab.set_next_step("closed", "data_received", 0, "Data received", "Checked"))
    assert lab.state()["state"] == "data_received"


def test_referred_person_waits_for_approval_then_sends(tmp_path):
    lab = Lab(tmp_path, 46)
    lab.request()
    (pointer,) = lab.arrive(37)
    lab.ok(lab.label_reply(pointer, "ask_other_author", 0.9, "Data manager"))
    lab.ok(lab.record_contact("sana.iqbal@example.org", "coauthor", "Sana Iqbal", "reply"))
    held = lab.ok(lab.send_email("sana.iqbal@example.org", "coauthor", "Data request", BODY))
    assert held["status"] == "awaiting_approval"
    lab.ok(lab.set_next_step("coauthor", "waiting_reply", 168, "Waits for approval", "Referred"))
    assert lab.state()["state"] == "working"
    approve_review(lab.db, lab.mail, lab.researcher, lab.review, message_ids=[held["message_id"]])
    assert lab.state()["state"] == "waiting_reply"
    assert lab.arrive(73) and lab.db.list_files(lab.case)
