import base64
import json

import pytest

pytest.importorskip("httpx")
pytest.importorskip("cryptography")

from research_helper.db import Database
from research_helper.gmail import Gmail, TokenBox, read_message
from research_helper.mail import LiveMail

KEY = base64.b64encode(b"k" * 32).decode()


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def test_token_box_round_trip_and_hides_token():
    box = TokenBox(KEY)
    sealed = box.seal("1//refresh-token")
    assert "refresh" not in sealed
    assert box.open(sealed) == "1//refresh-token"
    with pytest.raises(ValueError):
        TokenBox("short")


def test_auth_url_asks_only_send_and_read():
    gmail = Gmail("id", "secret", "https://api.example/api/gmail/callback", KEY)
    url = gmail.auth_url("state123")
    assert "gmail.send" in url and "gmail.readonly" in url and "state=state123" in url
    assert "access_type=offline" in url
    assert Gmail.has_all_scopes({"scope": "https://www.googleapis.com/auth/gmail.send"}) is False


def test_oauth_state_is_single_use(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    researcher = db.add_researcher("a@uni.edu.pk", "A")
    db.add_oauth_state("hash1", researcher)
    assert db.take_oauth_state("hash1") == researcher
    assert db.take_oauth_state("hash1") is None


def test_read_message_takes_text_and_attachments():
    message = {"payload": {"headers": [{"name": "From", "value": "Dr X <x@uni.edu>"}, {"name": "Subject", "value": "Re: data"}],
                           "mimeType": "multipart/mixed",
                           "parts": [{"mimeType": "text/plain", "body": {"data": b64("Here it is")}},
                                     {"mimeType": "text/csv", "filename": "data.csv", "body": {"attachmentId": "att1"}}]}}
    reply = read_message(message)
    assert reply["from"].startswith("Dr X") and reply["text"] == "Here it is"
    assert reply["attachments"] == [{"name": "data.csv", "id": "att1"}]


class FakeGmail:
    configured = True

    def __init__(self):
        self.sent = []
        self.thread_messages = []

    def access_token(self, account):
        return "access"

    def send(self, access, raw, thread_id=None):
        self.sent.append((raw, thread_id))
        return {"id": f"m{len(self.sent)}", "threadId": "t1"}

    def message_header(self, access, message_id, name):
        return f"<{message_id}@mail.gmail.com>"

    def thread(self, access, thread_id):
        return {"messages": self.thread_messages}

    def attachment(self, access, message_id, attachment_id):
        return b"id,arm\n1,A\n"


def test_live_mail_sends_in_one_thread_and_reads_only_new_replies(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    researcher = db.add_researcher("a@uni.edu.pk", "Ayesha Khan")
    review = db.add_review(researcher, "Review", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.1/x")
    db.save_gmail_account(researcher, "ayesha@gmail.com", "sealed")
    fake = FakeGmail()
    mail = LiveMail(db, fake, tmp_path / "files")
    assert mail.connected_for(researcher)

    mail.send(case, "author@uni.edu", "Data request", "Dear author")
    assert b"From: Ayesha Khan <ayesha@gmail.com>" in fake.sent[0][0] and fake.sent[0][1] is None
    mail.send(case, "author@uni.edu", "Data request", "Reminder", kind="reminder")
    assert fake.sent[1][1] == "t1" and b"In-Reply-To: <m1@mail.gmail.com>" in fake.sent[1][0]

    fake.thread_messages = [
        {"id": "m1", "labelIds": ["SENT"]}, {"id": "m2", "labelIds": ["SENT"]},
        {"id": "r1", "labelIds": ["INBOX"], "payload": {
            "headers": [{"name": "From", "value": "author@uni.edu"}, {"name": "Subject", "value": "Re: Data request"}],
            "mimeType": "multipart/mixed",
            "parts": [{"mimeType": "text/plain", "body": {"data": b64("Attached")}},
                      {"mimeType": "text/csv", "filename": "data.csv", "body": {"attachmentId": "a1"}}]}},
    ]
    delivered = mail.fetch_new()
    assert len(delivered) == 1
    assert db.list_files(case)[0]["filename"] == "data.csv"
    assert mail.fetch_new() == []
    assert json.loads(db.get_gmail_thread(case, "author@uni.edu")["seen_ids"]) == ["m1", "m2", "r1"]
