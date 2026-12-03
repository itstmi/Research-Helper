import json
import logging
import mimetypes
import re
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formataddr

from research_helper import sandbox_data
from research_helper.files import store_file
from research_helper.gmail import GmailError, GmailRevoked, read_message

log = logging.getLogger(__name__)

SANDBOX_DOMAIN = "@example.org"
# A made-up reply can name a date: {date+18} is 18 days after our email, written the way people write dates.
DATE_TOKEN_RE = re.compile(r"\{date\+(\d+)\}")


class SandboxMail:
    """Mailbox for demo mode. Fake authors answer on a schedule; the clock can be moved forward."""

    def __init__(self, db, files_dir):
        self.db = db
        self.files_dir = files_dir

    def connected_for(self, researcher_id):
        return True

    def send(self, case_id, to, subject, body, kind="request", message_id=None, attachment=None):
        """Send now. Pass message_id to send a message that was waiting for approval.
        attachment is (filename, bytes), only for the researcher's own replies."""
        if not to.lower().endswith(SANDBOX_DOMAIN):
            raise ValueError("Sandbox mode only sends to example.org addresses")
        if message_id:
            self.db.update_message(message_id, status="sent")
        else:
            message_id = self.db.add_message(case_id, "out", body, status="sent", subject=subject, kind=kind)

        paper, author = sandbox_data.author_by_email(to)
        if author:
            replies = sandbox_data.replies_for(author["scenario"], paper, author, kind)
            sender = author["email"]
        elif to.lower().startswith("editor."):
            replies = sandbox_data.editor_reply(None)
            sender = to.lower()
        else:
            replies = []
            sender = None

        now = self.db.now()

        def dated(text):
            return DATE_TOKEN_RE.sub(lambda m: (now + timedelta(days=int(m.group(1)))).strftime("%d %B %Y"), text)

        for hours, reply in replies:
            reply = {**reply, "from": reply.get("from") or sender, "subject": dated(reply["subject"]),
                     "body": dated(reply["body"])}
            due = (now + timedelta(hours=hours)).isoformat(timespec="seconds")
            self.db.queue_sandbox_reply(case_id, reply, due)
        return message_id

    def fetch_new(self):
        """Deliver replies whose time has come. Returns the new incoming message ids."""
        delivered = []
        for item in self.db.take_due_sandbox_replies():
            reply = item["reply"]
            body = f"From: {reply['from']}\nSubject: {reply['subject']}\n\n{reply['body']}"
            message_id = self.db.add_message(item["case_id"], "in", body, status="received", subject=reply["subject"])
            for file in reply.get("files") or ([reply["file"]] if reply.get("file") else []):
                store_file(self.db, self.files_dir, item["case_id"], file["name"], file["content"], message_id=message_id)
            delivered.append({"case_id": item["case_id"], "message_id": message_id})
        return delivered

    def notify(self, researcher, case_id, subject, body):
        """The sandbox never emails anyone; the note is only logged, as live would email it."""
        self.db.log_event("mailbox", "researcher_notified", {"subject": subject, "sent": False}, case_id=case_id)


class LiveMail:
    """Real email for live reviews, through each researcher's own Gmail.
    Only threads the agents started are read; nothing else in the mailbox is stored."""

    def __init__(self, db, gmail, files_dir):
        self.db = db
        self.gmail = gmail
        self.files_dir = files_dir

    def connected_for(self, researcher_id):
        return bool(self.gmail.configured and self.db.get_gmail_account(researcher_id))

    def _account(self, researcher_id):
        account = self.db.get_gmail_account(researcher_id) if self.gmail.configured else None
        if not account:
            raise RuntimeError("Gmail is not connected. The email stays saved for your approval.")
        return account

    def _access(self, account):
        try:
            return self.gmail.access_token(account)
        except GmailRevoked:
            self.gmail.forget(account["researcher_id"])
            # Access was removed on Google's side. Forget the token so the account page says so.
            self.db.delete_gmail_account(account["researcher_id"])
            self.db.log_event("mailbox", "gmail_disconnected", {"reason": "Google no longer accepts the connection"})
            raise

    def send(self, case_id, to, subject, body, kind="request", message_id=None, attachment=None):
        researcher = self.db.get_researcher_for_case(case_id)
        account = self._account(researcher["id"])
        access = self._access(account)
        thread = self.db.get_gmail_thread(case_id, to)

        try:
            email = EmailMessage()
            email["From"] = formataddr((researcher["name"], account["email"]))
            email["To"] = to
            email["Subject"] = subject
            if thread and thread["last_header_id"]:
                # Follow-ups stay in the same conversation in the author's inbox.
                email["In-Reply-To"] = thread["last_header_id"]
                email["References"] = thread["last_header_id"]
            email.set_content(body)
            if attachment:
                # Only the researcher's own reply carries a file: their signed agreement or protocol.
                name, content = attachment
                kind_, _, sub = (mimetypes.guess_type(name)[0] or "application/octet-stream").partition("/")
                email.add_attachment(content, maintype=kind_, subtype=sub, filename=name)
            raw = email.as_bytes()
        except ValueError as error:
            raise RuntimeError(f"The email could not be built: {error}") from error

        try:
            sent = self.gmail.send(access, raw, thread_id=thread["thread_id"] if thread else None)
        except GmailRevoked:
            self.gmail.forget(researcher["id"])
            raise

        # From here the email has left. Record it first so it can never be sent twice.
        if message_id:
            self.db.update_message(message_id, status="sent")
        else:
            message_id = self.db.add_message(case_id, "out", body, status="sent", subject=subject, kind=kind)
        seen = (json.loads(thread["seen_ids"]) if thread else []) + [sent["id"]]
        header_id = self.gmail.message_header(access, sent["id"], "Message-ID") or (thread or {}).get("last_header_id")
        self.db.save_gmail_thread(case_id, researcher["id"], to, sent["threadId"], header_id, seen)
        return message_id

    def notify(self, researcher, case_id, subject, body):
        """A short note to the researcher's own mailbox when a paper needs them or data arrived.
        It goes from their Gmail to the same address, so nobody else sees it. A failure never stops the agents."""
        try:
            account = self._account(researcher["id"])
            email = EmailMessage()
            email["From"] = formataddr(("Research Helper", account["email"]))
            email["To"] = account["email"]
            email["Subject"] = subject
            email.set_content(body)
            self.gmail.send(self._access(account), email.as_bytes())
            self.db.log_event("mailbox", "researcher_notified", {"subject": subject, "sent": True}, case_id=case_id)
        except Exception as error:
            self.db.log_event("mailbox", "notify_failed", {"subject": subject, "reason": type(error).__name__},
                              case_id=case_id)

    def fetch_new(self):
        """Read new messages in the agents' own threads. Returns the new incoming message ids."""
        delivered = []
        for row in self.db.list_gmail_threads():
            try:
                account = self.db.get_gmail_account(row["researcher_id"])
                if not account or not self.gmail.configured:
                    continue
                access = self._access(account)
                thread = self.gmail.thread(access, row["thread_id"])
                seen = json.loads(row["seen_ids"])
                for message in thread.get("messages", []):
                    if message["id"] in seen:
                        continue
                    seen.append(message["id"])
                    if "SENT" not in message.get("labelIds", []):
                        delivered.append(self._store_reply(access, row["case_id"], message))
                    # Saved after every message, so a failure later never stores the same reply twice.
                    self.db.mark_gmail_seen(row["id"], seen)
            except GmailRevoked:
                self.gmail.forget(row["researcher_id"])
                log.warning("Gmail access stopped for thread %s", row["id"])
            except Exception:
                # One bad thread must not stop the others or the agents.
                log.warning("Could not read Gmail thread %s", row["id"], exc_info=True)
        return delivered

    def _store_reply(self, access, case_id, message):
        reply = read_message(message)
        body = f"From: {reply['from']}\nSubject: {reply['subject']}\n\n{reply['text']}"
        message_id = self.db.add_message(case_id, "in", body, status="received", subject=reply["subject"])
        for item in reply["attachments"]:
            try:
                content = self.gmail.attachment(access, message["id"], item["id"])
                store_file(self.db, self.files_dir, case_id, item["name"], content, message_id=message_id)
            except Exception as error:
                # Any problem with one attachment is recorded and skipped; it must never stop the reply being
                # marked as read, or the same reply would be stored again on every check.
                reason = str(error) if isinstance(error, (ValueError, GmailError)) else "the file could not be read"
                self.db.log_event("mailbox", "file_skipped", {"name": item["name"], "reason": reason}, case_id=case_id)
        return {"case_id": case_id, "message_id": message_id}
