"""The sandbox clock: what happens next in a review and when, so the clock can jump straight to it."""

import json
from datetime import datetime

from research_helper import sandbox_data

# What a wake-up means for a request that is waiting, by the step it is on.
WAKE_TEXT = {
    "request": "the reminder is due",
    "reminder": "time to write to a co-author",
    "coauthor": "time to write to the journal editor",
    "editor": "the request closes if nobody answered",
}
OPEN_STATES = ("closed", "data_received", "waiting_researcher")


def _short(title, limit=60):
    title = title or "a paper"
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


def _sender(reply):
    address = (reply.get("from") or "").lower()
    if address.startswith("mailer-daemon"):
        return "a delivery failure notice"
    if address.startswith("editor."):
        return "a reply from the journal editor"
    _, author = sandbox_data.author_by_email(address)
    return f"a reply from {author['name']}" if author else "a reply"


def next_step(db, review_id):
    """The next thing that will happen in this review: {at, what, kind}.
    kind is approve (the researcher must act first), due (the agents can act now), later (move the clock)
    or done (nothing more will happen on its own)."""
    with db.connect() as conn:
        waiting = conn.execute(
            "SELECT COUNT(*) FROM messages m JOIN cases c ON c.id = m.case_id "
            "WHERE c.review_id = ? AND m.status = 'awaiting_approval'", (review_id,)).fetchone()[0]
        reply = conn.execute(
            "SELECT q.due_at, q.reply, c.title, c.doi FROM sandbox_queue q JOIN cases c ON c.id = q.case_id "
            "WHERE c.review_id = ? AND q.delivered = 0 ORDER BY q.due_at LIMIT 1", (review_id,)).fetchone()
        wake = conn.execute(
            f"SELECT next_wake_at, title, doi, step, state FROM cases WHERE review_id = ? AND next_wake_at IS NOT NULL "
            f"AND state NOT IN ({','.join('?' * len(OPEN_STATES))}) ORDER BY next_wake_at LIMIT 1",
            (review_id, *OPEN_STATES)).fetchone()
        needs_you = conn.execute("SELECT COUNT(*) FROM cases WHERE review_id = ? AND state = 'waiting_researcher'",
                                 (review_id,)).fetchone()[0]
    if waiting:
        return {"at": None, "kind": "approve",
                "what": "Approve the first email. Nothing is sent and the clock has nothing to move to until you do"}
    options = []
    if reply:
        options.append((reply["due_at"], f"{_sender(json.loads(reply['reply']))} about {_short(reply['title'] or reply['doi'])}"))
    if wake:
        text = (WAKE_TEXT.get(wake["step"], "the agents look at the paper again") if wake["state"] == "waiting_reply"
                else "the agents read the paper")
        options.append((wake["next_wake_at"], f"{text[0].upper()}{text[1:]}: {_short(wake['title'] or wake['doi'])}"))
    if not options:
        what = (f"Nothing more happens on its own. {needs_you} paper{'s' if needs_you != 1 else ''} wait for you"
                if needs_you else "Nothing more happens on its own. Every paper is settled")
        return {"at": None, "kind": "done", "what": what}
    at, what = min(options)
    kind = "due" if datetime.fromisoformat(at) <= db.now() else "later"
    return {"at": at, "kind": kind, "what": what}


def jump(db, review_id):
    """Move the clock to the next step. Returns the step, or None when there is nothing to move to."""
    step = next_step(db, review_id)
    if step["kind"] == "later":
        hours = (datetime.fromisoformat(step["at"]) - db.now()).total_seconds() / 3600
        db.skip_time(hours + 1 / 60)  # one minute past, so the step is due when the agents look
    return step if step["kind"] in ("later", "due") else None
