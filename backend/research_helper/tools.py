"""Tools the agents call. Rules live here so a wrong agent decision is stopped in code."""
import json
import re
from datetime import timedelta

from research_helper import sandbox_data
from research_helper.files import describe_table, verify_checksum
from research_helper.sources import email_in_source, find_upon_request

STEPS = ["request", "reminder", "coauthor", "editor", "closed"]
REMINDER_AFTER_HOURS = 14 * 24
DAILY_EMAIL_LIMIT = 40
REPLY_LABELS = {
    "data_sent", "partial_data", "refused", "bounce", "dua_required", "protocol_required",
    "out_of_office", "ask_other_author", "editor_reply", "other",
}
CASE_STATES = {"working", "waiting_reply", "waiting_researcher", "data_received", "closed"}
ORIGIN_MEANING = {
    "topic": "Found by the paper finder from the researcher's topic. Check the paper really says data is available "
             "upon request before asking anyone.",
    "dois": "Given by the researcher as an included paper. Check the paper really says data is available upon "
            "request before asking anyone.",
    "marked": "The researcher has read this paper and confirms it says data is available upon request. Do not close "
              "the case because the sentence is missing from the text we could read; go ahead and ask.",
}


class Context:
    def __init__(self, db, mail, files_dir, sources=None, sandbox=True):
        self.db = db
        self.mail = mail
        self.files_dir = files_dir
        self.sources = sources
        self.sandbox = sandbox


def _paper(ctx, case):
    if ctx.sandbox:
        paper = sandbox_data.paper_by_doi(case["doi"])
        if not paper:
            return None
        return {
            "title": paper["title"], "journal": paper["journal"], "year": paper["year"],
            "text": sandbox_data.full_text(paper), "statement": paper["statement"],
            "authors": [{"name": a["name"], "corresponding": a["corresponding"]} for a in paper["authors"]],
            "reported": paper["reported"], "source_url": f"sandbox://{case['doi']}",
        }
    if not ctx.sources:
        return None
    return ctx.sources(case["doi"])


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def email_snippets(text, width=120):
    """Each email in a text with the words around it, so a long text with no line breaks stays readable."""
    snippets = []
    for match in EMAIL_RE.finditer(text or ""):
        start, end = max(0, match.start() - width), min(len(text), match.end() + 40)
        snippets.append(" ".join(text[start:end].split()))
    return snippets


def _sources(paper):
    """Every text we hold for a paper, each with the address it came from."""
    return paper.get("sources") or [{"name": "paper", "url": paper["source_url"], "text": paper["text"]}]


def build_tools(ctx):
    db = ctx.db

    def log(case_id, agent, action, detail):
        db.log_event(agent, action, detail, case_id=case_id)

    # Shared

    def read_case(case_id: int) -> dict:
        """Current state of one case: paper, contacts, messages (newest last), files and recent decisions."""
        case = db.get_case(case_id)
        if not case:
            return {"error": "No such case"}
        researcher = db.get_researcher_for_case(case_id)
        return {
            "case": case,
            "researcher": {k: researcher[k] for k in ("name", "orcid", "institution", "supervisor",
                                                       "review_title", "prospero_id")},
            "contacts": db.list_contacts(case_id),
            "messages": [
                {k: m[k] for k in ("id", "direction", "kind", "subject", "label", "status", "created_at")}
                | {"body": m["body"][:1500]}
                for m in db.list_messages(case_id)
            ],
            "files": [{k: f[k] for k in ("id", "filename", "size", "sha256", "created_at")} for f in db.list_files(case_id)],
            "recent_decisions": db.list_events(case_id=case_id)[-10:],
            "now": db.now().isoformat(timespec="seconds"),
        }

    def read_paper(case_id: int) -> dict:
        """Title, authors, full text and the data availability statement of the case's paper."""
        case = db.get_case(case_id)
        paper = _paper(ctx, case) if case else None
        if not paper:
            return {"error": "Paper not found. Check the DOI."}
        found = (find_upon_request(paper["statement"], in_data_statement=True) if paper.get("statement")
                 else find_upon_request(paper["text"]))
        if case["statement"] is None:
            db.update_case(case_id, title=paper["title"], statement=found)
        view = {k: v for k, v in paper.items() if k != "sources"}
        view["sources"] = [{"name": src["name"], "url": src["url"]} for src in _sources(paper)]
        view["lines_with_emails"] = [f"[{src['name']}] {snippet}" for src in _sources(paper)
                                     for snippet in email_snippets(src["text"])][:40]
        return view | {"upon_request_sentence": found, "origin": case["origin"],
                       "origin_meaning": ORIGIN_MEANING.get(case["origin"], "")}

    # Orchestrator

    def record_decision(case_id: int, decision: str, reason: str) -> dict:
        """Write the orchestrator's decision and its reason to the case log."""
        log(case_id, "orchestrator", "decision", {"decision": decision, "reason": reason})
        return {"ok": True}

    def set_next_step(case_id: int, step: str, state: str, wake_in_hours: float, reason: str) -> dict:
        """Move the case to a step (request, reminder, coauthor, editor, closed), set its state
        (working, waiting_reply, waiting_researcher, data_received, closed) and when to wake up again."""
        case = db.get_case(case_id)
        if step not in STEPS:
            return {"error": f"step must be one of {STEPS}"}
        if state not in CASE_STATES:
            return {"error": f"state must be one of {sorted(CASE_STATES)}"}
        if STEPS.index(step) < STEPS.index(case["step"]):
            return {"error": f"Cannot go back from {case['step']} to {step}"}
        if step == "reminder" and case["step"] == "request":
            sent = [m for m in db.list_messages(case_id) if m["direction"] == "out" and m["status"] == "sent"]
            if not sent:
                return {"error": "No request has been sent yet"}
        wake = None
        if step != "closed" and state not in ("closed", "data_received"):
            wake = (db.now() + timedelta(hours=max(wake_in_hours, 0))).isoformat(timespec="seconds")
        db.update_case(case_id, step=step, state=state, next_wake_at=wake)
        log(case_id, "orchestrator", "next_step", {"step": step, "state": state, "wake_at": wake, "reason": reason})
        return {"ok": True, "step": step, "state": state, "wake_at": wake}

    # Contact-finder

    def record_contact(case_id: int, email: str, role: str, name: str, source: str) -> dict:
        """Save a contact. role: corresponding, coauthor or editor. source: 'paper' or 'journal'.
        The address must appear word for word in that source, or it is rejected."""
        case = db.get_case(case_id)
        paper = _paper(ctx, case) if case else None
        if not paper:
            return {"error": "Paper not found. Check the DOI."}
        if source == "journal":
            editor = sandbox_data.EDITORS.get(paper["journal"]) if ctx.sandbox else None
            source_text, source_url = (editor or ""), f"journal://{paper['journal']}"
        else:
            # The address must be written in one of the texts we fetched; the matching one is kept as evidence.
            match = next((src for src in _sources(paper) if email_in_source(email, src["text"])), None)
            source_text, source_url = (match["text"], match["url"]) if match else ("", paper["source_url"])
        if role not in {"corresponding", "coauthor", "editor"}:
            return {"error": "role must be corresponding, coauthor or editor"}
        if not email_in_source(email, source_text):
            log(case_id, "contact_finder", "contact_rejected", {"email": email, "reason": "not found in source"})
            return {"error": "This address does not appear in the source. Use only addresses written there."}
        existing = [c for c in db.list_contacts(case_id) if c["email"] == email.lower()]
        if existing:
            return {"ok": True, "contact_id": existing[0]["id"], "note": "already saved"}
        excerpt = next((snip for snip in email_snippets(source_text) if email.lower() in snip.lower()), email)
        contact_id = db.add_contact(case_id, email, role, source_url, excerpt, name=name, verified=True)
        log(case_id, "contact_finder", "contact_saved", {"email": email, "role": role, "evidence": excerpt, "source": source_url})
        return {"ok": True, "contact_id": contact_id}

    def journal_details(case_id: int) -> dict:
        """The journal's editorial office address and data sharing policy, if known."""
        case = db.get_case(case_id)
        paper = _paper(ctx, case) if case else None
        if not paper:
            return {"error": "Paper not found. Check the DOI."}
        if ctx.sandbox:
            return {"journal": paper["journal"], "editor_email": sandbox_data.EDITORS.get(paper["journal"]),
                    "data_policy": sandbox_data.DATA_POLICIES.get(paper["journal"])}
        return {"journal": paper.get("journal"), "editor_email": None, "data_policy": None}

    # Correspondence

    def send_email(case_id: int, contact_email: str, kind: str, subject: str, body: str) -> dict:
        """Send one email. kind: request, reminder, coauthor, editor or reply.
        The first email of a review waits for the researcher's approval."""
        researcher = db.get_researcher_for_case(case_id)
        contact = next((c for c in db.list_contacts(case_id) if c["email"] == contact_email.lower()), None)
        problems = check_email(db, case_id, researcher, contact, kind, body)
        if problems:
            log(case_id, "correspondence", "email_blocked", {"to": contact_email, "kind": kind, "problems": problems})
            return {"error": "Email not sent", "problems": problems}

        review_key = f"review_{researcher['review_id']}_approved"
        if db.get_setting(review_key) != "yes":
            message_id = db.add_message(case_id, "out", body, status="awaiting_approval", subject=subject,
                                        contact_id=contact["id"], kind=kind)
            db.set_setting(f"pending_to_{message_id}", contact_email.lower())
            log(case_id, "correspondence", "awaiting_approval", {"message_id": message_id, "to": contact_email})
            return {"ok": True, "status": "awaiting_approval", "message_id": message_id}

        try:
            message_id = ctx.mail.send(case_id, contact_email, subject, body, kind=kind)
        except RuntimeError as error:
            message_id = db.add_message(case_id, "out", body, status="awaiting_approval", subject=subject,
                                        contact_id=contact["id"], kind=kind)
            db.set_setting(f"pending_to_{message_id}", contact_email.lower())
            log(case_id, "correspondence", "awaiting_approval", {"message_id": message_id, "to": contact_email,
                                                                  "note": str(error)})
            return {"ok": True, "status": "awaiting_approval", "message_id": message_id, "note": str(error)}
        log(case_id, "correspondence", "email_sent", {"message_id": message_id, "to": contact_email, "kind": kind})
        return {"ok": True, "status": "sent", "message_id": message_id}

    def label_reply(case_id: int, message_id: int, label: str, confidence: float, summary: str) -> dict:
        """Label an incoming reply. label: data_sent, partial_data, refused, bounce, dua_required,
        protocol_required, out_of_office, ask_other_author, editor_reply, other. confidence 0 to 1."""
        message = db.get_message(message_id)
        if not message or message["case_id"] != case_id or message["direction"] != "in":
            return {"error": "No such incoming message for this case"}
        if label not in REPLY_LABELS:
            return {"error": f"label must be one of {sorted(REPLY_LABELS)}"}
        needs_human = confidence < 0.7 or label in {"dua_required", "protocol_required"}
        db.update_message(message_id, label=label, status="labelled")
        log(case_id, "correspondence", "reply_labelled",
            {"message_id": message_id, "label": label, "confidence": confidence, "summary": summary,
             "sent_to_researcher": needs_human})
        return {"ok": True, "sent_to_researcher": needs_human}

    # Data-checker

    def inspect_file(case_id: int, file_id: int) -> dict:
        """Read-only look at a received file: checksum check, columns, row count, empty cells."""
        record = db.get_file(file_id)
        if not record or record["case_id"] != case_id:
            return {"error": "No such file for this case"}
        intact = verify_checksum(record["path"], record["sha256"])
        try:
            summary = describe_table(record["path"])
        except Exception as error:
            summary = {"error": f"Could not read as a table: {error}"}
        return {"filename": record["filename"], "checksum_ok": intact, "sha256": record["sha256"]} | summary

    def report_data_check(case_id: int, file_id: int, complete: bool, gaps: str) -> dict:
        """Record what the received data covers compared with the paper. Data itself is never changed."""
        log(case_id, "data_checker", "data_checked", {"file_id": file_id, "complete": complete, "gaps": gaps})
        return {"ok": True}

    # Paper finder (topic reviews only)

    def _seen(review_id):
        return set(json.loads(db.get_setting(f"search_seen_{review_id}", "[]")))

    def read_review(review_id: int) -> dict:
        """The review's topic, how many papers the researcher wants, and the papers added so far."""
        review = db.get_review_by_id(review_id)
        if not review or review["input_kind"] != "topic":
            return {"error": "Not a topic review"}
        with db.connect() as conn:
            added = [dict(r) for r in conn.execute("SELECT doi, title FROM cases WHERE review_id = ?", (review_id,))]
        return {"title": review["title"], "topic": review["topic"], "papers_wanted": review["paper_target"],
                "papers_added": added, "search_state": review["search_state"]}

    def search_papers(review_id: int, query: str, page: int = 1) -> dict:
        """Search published articles for a query. Returns title, DOI, year, journal, open access and abstract.
        Use your own queries (synonyms, narrower or wider terms) and later pages if the first results are weak."""
        review = db.get_review_by_id(review_id)
        if not review or review["input_kind"] != "topic":
            return {"error": "Not a topic review"}
        page = max(int(page), 1)
        if ctx.sandbox:
            words = {w for w in re.findall(r"[a-z]{4,}", query.lower())}
            matched = [p for p in sandbox_data.PAPERS
                       if words & set(re.findall(r"[a-z]{4,}", f"{p['title']} {p['statement']}".lower()))]
            note = None
            if not matched:
                matched, note = sandbox_data.PAPERS, "The sandbox only holds these made-up papers."
            works = [{"doi": p["doi"], "title": p["title"], "year": p["year"], "journal": p["journal"],
                      "is_oa": True, "abstract": p["statement"]} for p in matched] if page == 1 else []
            result = {"count": len(works), "works": works, "source_url": "sandbox://search", "note": note}
        else:
            openalex = getattr(ctx.sources, "openalex", None)
            if openalex is None:
                return {"error": "Paper search is not set up on this server"}
            try:
                found = openalex.search_works(query, limit=25, page=page)
            except Exception as error:
                return {"error": f"Search failed: {type(error).__name__}. Try again or change the query."}
            works = [{k: w.get(k) for k in ("doi", "title", "year", "journal", "is_oa")}
                     | {"abstract": (w.get("abstract") or "")[:800]} for w in found["works"] if w.get("doi")]
            result = {"count": found["count"], "works": works, "source_url": found["source_url"]}
        seen = _seen(review_id) | {w["doi"] for w in works}
        db.set_setting(f"search_seen_{review_id}", json.dumps(sorted(seen)))
        added = {c["doi"] for c in db.list_cases(review_id, review["researcher_id"])}
        for work in result["works"]:
            work["already_added"] = work["doi"] in added
        db.log_event("paper_finder", "searched", {"query": query, "page": page, "results": len(works),
                                                  "source": result["source_url"]}, review_id=review_id)
        return result

    def add_paper(review_id: int, doi: str, reason: str) -> dict:
        """Add one paper from your search results to the review. Give the reason it fits the topic.
        The agents will then read it and, if it says data is available upon request, ask the authors."""
        review = db.get_review_by_id(review_id)
        if not review or review["input_kind"] != "topic":
            return {"error": "Not a topic review"}
        doi = doi.strip().lower()
        if doi not in _seen(review_id):
            return {"error": "This DOI did not come from search_papers. Only add papers you found with the search."}
        if db.count_cases(review_id) >= (review["paper_target"] or 0):
            return {"error": "The review already has the number of papers the researcher asked for. Call finish_search."}
        if any(c["doi"] == doi for c in db.list_cases(review_id, review["researcher_id"])):
            return {"ok": True, "note": "already added"}
        case_id = db.add_case(review_id, doi, origin="topic")
        db.update_case(case_id, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))
        db.log_event("paper_finder", "paper_added", {"doi": doi, "reason": reason}, case_id=case_id, review_id=review_id)
        return {"ok": True, "case_id": case_id}

    def finish_search(review_id: int, summary: str) -> dict:
        """Stop searching. Say which queries you used and why you stopped."""
        review = db.get_review_by_id(review_id)
        if not review or review["input_kind"] != "topic":
            return {"error": "Not a topic review"}
        db.set_search_state(review_id, "done")
        db.log_event("paper_finder", "search_finished", {"summary": summary, "papers": db.count_cases(review_id)},
                     review_id=review_id)
        return {"ok": True}

    return {
        "paper_finder": [read_review, search_papers, add_paper, finish_search],
        "orchestrator": [read_case, read_paper, record_decision, set_next_step],
        "contact_finder": [read_case, read_paper, record_contact, journal_details],
        "correspondence": [read_case, read_paper, send_email, label_reply],
        "data_checker": [read_case, read_paper, inspect_file, report_data_check],
    }


def check_email(db, case_id, researcher, contact, kind, body):
    problems = []
    if contact is None:
        problems.append("Recipient is not a saved, verified contact")
    if kind not in {"request", "reminder", "coauthor", "editor", "reply"}:
        problems.append("Unknown email kind")
    if re.search(r"https?://|www\.", body, re.IGNORECASE):
        problems.append("Links are not allowed")
    for label, value in (("review title", researcher["review_title"]), ("ORCID", researcher["orcid"]),
                         ("institution", researcher["institution"]), ("PROSPERO ID", researcher["prospero_id"])):
        if value and value.lower() not in body.lower():
            problems.append(f"Missing {label}: {value}")
    if "anonymi" not in body.lower():
        problems.append("Must ask for anonymised data only")
    if "no further" not in body.lower() and "opt out" not in body.lower() and "not contact you again" not in body.lower():
        problems.append("Missing a line telling the author how to stop further emails")

    sent = [m for m in db.list_messages(case_id) if m["direction"] == "out"]
    if kind == "request" and any(m["kind"] == "request" for m in sent):
        problems.append("A request was already sent for this case")
    if kind == "reminder":
        if any(m["kind"] == "reminder" for m in sent):
            problems.append("Only one reminder is allowed")
        requests = [m for m in sent if m["kind"] == "request" and m["status"] == "sent"]
        if not requests:
            problems.append("No request has been sent yet")
        elif db.now().isoformat() < (_parse(requests[0]["created_at"]) + timedelta(hours=REMINDER_AFTER_HOURS)).isoformat():
            problems.append("A reminder can only go 14 days after the request")
    if kind == "editor" and any(m["kind"] == "editor" for m in sent):
        problems.append("The editor is contacted only once")
    if kind == "editor" and contact and contact["role"] != "editor":
        problems.append("Editor emails go only to the journal's editorial address")

    if researcher and sent_in_last_day(db, researcher["id"]) >= DAILY_EMAIL_LIMIT:
        problems.append("Daily email limit reached")
    return problems


def _parse(stamp):
    from datetime import datetime
    return datetime.fromisoformat(stamp)


def sent_in_last_day(db, researcher_id):
    since = (db.now() - timedelta(days=1)).isoformat(timespec="seconds")
    return db.count_sent_since(since, researcher_id)


def approve_review(db, mail, researcher_id, review_id):
    """Researcher approves the first email; every waiting email of that review is sent."""
    db.set_setting(f"review_{review_id}_approved", "yes")
    sent = []
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT m.* FROM messages m JOIN cases c ON c.id = m.case_id JOIN reviews r ON r.id = c.review_id "
            "WHERE m.status = 'awaiting_approval' AND r.researcher_id = ? AND r.id = ?",
            (researcher_id, review_id),
        ).fetchall()
    for row in rows:
        if sent_in_last_day(db, researcher_id) >= DAILY_EMAIL_LIMIT:
            # The rest wait for tomorrow. Approving again then sends them.
            break
        to = db.get_setting(f"pending_to_{row['id']}")
        mail.send(row["case_id"], to, row["subject"], row["body"], kind=row["kind"], message_id=row["id"])
        db.log_event("researcher", "approved_email", {"message_id": row["id"], "to": to}, case_id=row["case_id"])
        sent.append(row["id"])
    return sent
