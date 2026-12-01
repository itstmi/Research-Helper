"""Tools the agents call. Rules live here so a wrong agent decision is stopped in code."""
import asyncio
import functools
import inspect
import json
import re
import threading
from datetime import timedelta

from research_helper import config, fetch, sandbox_data
from research_helper.files import describe_table, verify_checksum
from research_helper.sources import data_links_in, email_in_source, find_upon_request, html_text

STEPS = ["request", "reminder", "coauthor", "editor", "closed"]
REMINDER_AFTER_HOURS = 14 * 24
DAILY_EMAIL_LIMIT = 40
# How many paper searches one review may run. The sandbox has 45 papers, so a few searches find them all.
SEARCH_LIMIT = 8
SANDBOX_SEARCH_LIMIT = 4
DATA_VERDICTS = {"complete", "partial", "unclear"}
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


DATA_ROUTES = {"found", "request", "none"}


class Context:
    def __init__(self, db, mail, files_dir, sources=None, sandbox=True, web_search=None, download=None):
        self.db = db
        self.mail = mail
        self.files_dir = files_dir
        self.sources = sources
        self.sandbox = sandbox
        self.web_search = web_search  # async query -> [{url, title}], live only
        self.download = download or fetch.download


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
            "data_links": data_links_in(paper["statement"], case["doi"]) + paper.get("datasets", []),
            "fulltext_url": None, "fulltext_is_free": False,
        }
    if not ctx.sources:
        return None
    return ctx.sources(case["doi"])


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def email_snippets(text, width=120):
    """Each email in a text with the words around it, so a long text with no line breaks stays readable.
    The cut is moved to the nearest space, so no word is broken in half."""
    snippets = []
    text = text or ""
    for match in EMAIL_RE.finditer(text):
        start, end = max(0, match.start() - width), min(len(text), match.end() + 40)
        if start > 0:
            space = text.find(" ", start, match.start())
            start = space + 1 if space != -1 else start
        if end < len(text):
            space = text.rfind(" ", match.end(), end)
            end = space if space != -1 else end
        snippets.append(" ".join(text[start:end].split()))
    return snippets


POLICY_RE = re.compile(r"[^.\n]*\bdata\b[^.\n]*\b(request|availab|shar|deposit|policy)[^.\n]*\.?", re.IGNORECASE)


def policy_sentences(text):
    """Sentences about sharing data, kept from a journal page so a data policy can be checked later."""
    found = (" ".join(m.group(0).split()) for m in POLICY_RE.finditer(text or ""))
    return [line for line in found if len(line) >= 30][:20]


def _sources(paper):
    """Every text we hold for a paper, each with the address it came from."""
    return paper.get("sources") or [{"name": "paper", "url": paper["source_url"], "text": paper["text"]}]


def _in_thread(fn):
    """The same tool for ADK, run off the event loop so a slow source does not stall other papers."""
    @functools.wraps(fn)
    async def run(*args, **kwargs):
        return await asyncio.to_thread(fn, *args, **kwargs)
    return run


def build_tools(ctx, threaded=False):
    tools = _build_tools(ctx)
    if not threaded:
        return tools
    return {name: [t if inspect.iscoroutinefunction(t) else _in_thread(t) for t in group] for name, group in tools.items()}


def _build_tools(ctx):
    db = ctx.db
    # Tools can run at the same time (several papers, or several calls in one model turn). A rule that reads a
    # count and then writes must not be passed by two calls at once, so those tools take turns.
    rules_lock = threading.RLock()

    def serial(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            with rules_lock:
                return fn(*args, **kwargs)
        return run

    def log(case_id, agent, action, detail):
        db.log_event(agent, action, detail, case_id=case_id)

    # Shared

    def read_case(case_id: int) -> dict:
        """Current state of one case: paper, contacts, messages (newest last), files and recent decisions."""
        case = db.get_case(case_id)
        if not case:
            return {"error": "No such case"}
        researcher = db.get_researcher_for_case(case_id)
        contacts = db.list_contacts(case_id)
        emails = {c["id"]: c["email"] for c in contacts}
        return {
            "case": case,
            "researcher": {k: researcher[k] for k in ("name", "orcid", "institution", "supervisor",
                                                       "review_title", "prospero_id")},
            # status bounced or refused: the code will not send to that address again.
            "contacts": contacts,
            "journal_policy": db.get_setting(f"case_{case_id}_policy"),
            "messages": [
                {k: m[k] for k in ("id", "direction", "kind", "subject", "label", "status", "created_at")}
                | {"to": emails.get(m["contact_id"]) if m["direction"] == "out" else None, "body": m["body"][:1500]}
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
            db.update_case(case_id, title=paper["title"], statement=paper.get("statement") or found)
        if paper.get("fulltext_url") and case["fulltext_url"] is None:
            db.update_case(case_id, fulltext_url=paper["fulltext_url"])
        view = {k: v for k, v in paper.items() if k != "sources"}
        view["sources"] = [{"name": src["name"], "url": src["url"]} for src in _sources(paper)]
        view["lines_with_emails"] = [f"[{src['name']}] {snippet}" for src in _sources(paper)
                                     for snippet in email_snippets(src["text"])][:40]
        if not paper.get("full_text_found", True) and not paper.get("statement"):
            # Without the full text nobody has read the data statement: the paper did not say "no data".
            view["note"] = ("The full text could not be read, so this paper's data statement is unknown. "
                            + ("A source failed just now; it is read again within the hour. " if paper.get("source_errors")
                               else "")
                            + "If you choose route none, say in the reason that the full text could not be read.")
        return view | {"upon_request_sentence": found, "origin": case["origin"],
                       "origin_meaning": ORIGIN_MEANING.get(case["origin"], "")}

    # Orchestrator

    def set_next_step(case_id: int, step: str, state: str, wake_in_hours: float, decision: str, reason: str) -> dict:
        """Record what you decided and why, and move the case: step (request, reminder, coauthor, editor, closed),
        state (working, waiting_reply, waiting_researcher, data_received, closed) and hours until you look again.
        decision is one short plain sentence for the researcher; reason says why."""
        case = db.get_case(case_id)
        if not case:
            return {"error": "No such case"}
        if step not in STEPS:
            return {"error": f"step must be one of {STEPS}"}
        if state not in CASE_STATES:
            return {"error": f"state must be one of {sorted(CASE_STATES)}"}
        if case["state"] == "waiting_researcher" and state != "waiting_researcher":
            return {"error": "This paper waits for the researcher. Keep state waiting_researcher; the researcher's "
                             "answer on the paper's page, or a new reply from the author, moves it on."}
        if STEPS.index(step) < STEPS.index(case["step"]):
            return {"error": f"Cannot go back from {case['step']} to {step}"}
        if step == "reminder" and case["step"] == "request":
            sent = [m for m in db.list_messages(case_id) if m["direction"] == "out" and m["status"] == "sent"]
            if not sent:
                return {"error": "No request has been sent yet"}
        if state == "data_received" and not db.list_files(case_id):
            return {"error": "No file has arrived for this case, so it cannot be data_received"}
        wake = None
        if step != "closed" and state not in ("closed", "data_received", "waiting_researcher"):
            wake = (db.now() + timedelta(hours=max(wake_in_hours, 1))).isoformat(timespec="seconds")
        fields = {"step": step, "state": state, "next_wake_at": wake}
        held = any(m["status"] == "awaiting_approval" for m in db.list_messages(case_id))
        held = held and state not in ("closed", "waiting_researcher")
        if held:
            # Nothing has gone out yet, so there is nothing to wait for. Approving sends the email
            # and sets the wait from the real send time.
            fields.update(state="working", next_wake_at=None)
        if case["data_route"] is None:
            # A case must always land in a group: written to means request, closed without an email means none.
            asked = any(m["direction"] == "out" for m in db.list_messages(case_id))
            if asked:
                fields["data_route"] = "request"
            elif state == "closed":
                fields["data_route"] = "none"
        db.update_case(case_id, **fields)
        if held:
            reason = f"{reason} The email waits for the researcher's approval and the wait starts when it is sent."
        log(case_id, "orchestrator", "decision", {"decision": decision, "reason": reason, "step": step,
                                                  "state": fields["state"], "wake_at": fields["next_wake_at"]})
        if fields["state"] in ("waiting_researcher", "data_received") and case["state"] != fields["state"]:
            _notify(case_id, fields["state"], decision, reason)
        result = {"ok": True, "step": step, "state": fields["state"], "wake_at": fields["next_wake_at"]}
        if held:
            result["note"] = "The email waits for the researcher's approval. Approving sends it and sets the wait, so do nothing more now."
        return result

    def set_data_route(case_id: int, route: str, reason: str, link_urls: list[str]) -> dict:
        """Decide how the researcher gets this paper's data. route: found (the data is already public: give the
        links from read_paper's data_links that lead to it), request (the paper offers data on request, so ask the
        authors), none (neither; the case closes and the reason goes in the report). Links are saved for any
        route, so partly public data is still shown. Only links listed in data_links are accepted."""
        case = db.get_case(case_id)
        paper = _paper(ctx, case) if case else None
        if not paper:
            return {"error": "Paper not found. Read the paper first."}
        if route not in DATA_ROUTES:
            return {"error": f"route must be one of {sorted(DATA_ROUTES)}"}
        offered = {link["url"].lower(): link for link in paper.get("data_links") or []}
        unknown = [u for u in link_urls if u.lower() not in offered]
        if unknown:
            return {"error": "Only use links from data_links in read_paper", "not_allowed": unknown}
        if route == "found" and not link_urls:
            return {"error": "A found route needs at least one link to the data"}
        asked = any(m["direction"] == "out" for m in db.list_messages(case_id))
        if route != "request" and (asked or case["state"] not in ("working", "new")):
            return {"error": "Authors have already been written to for this case. Keep route request and save any links."}
        if case["data_route"] and case["data_route"] != route:
            return {"error": f"The route is already {case['data_route']}. Only links can be added to it."}
        unread = not paper.get("full_text_found", True) and not paper.get("statement")
        if route == "none" and unread and paper.get("source_errors") and not db.get_setting(f"case_{case_id}_route_wait"):
            # A source was failing while the paper was read. Wait once, so an outage never closes a paper.
            db.set_setting(f"case_{case_id}_route_wait", "1")
            return {"error": "A source failed while this paper was read, so its data statement may be missing. Do "
                             "not decide the route now: call set_next_step with step request, state working and "
                             "wake_in_hours 1, and say the paper is read again in an hour."}
        for url in link_urls:
            link = offered[url.lower()]
            db.add_data_link(case_id, link["url"], link["label"], link["source"])
        fields = {"data_route": route}
        if route in ("found", "none"):
            fields.update(state="closed", step="closed", next_wake_at=None)
        db.update_case(case_id, **fields)
        log(case_id, "orchestrator", "data_route", {"route": route, "reason": reason, "links": link_urls,
                                                     "full_text_read": not unread})
        return {"ok": True, "route": route, "links_saved": len(link_urls)}

    def _notify(case_id, state, decision, reason):
        notify_researcher(db, ctx.mail, case_id, state, decision, reason)

    # Contact-finder

    # Only what our own searches returned may be read, and an address is only saved when it is written in
    # the paper or in a text read here. Both lists live in the database, so a restart keeps them.
    def _remember(case_id, name, url, text):
        kept = email_snippets(text) + policy_sentences(text)
        db.add_case_source(case_id, name, url, "\n".join(kept))

    def _allow(case_id, values):
        key = f"case_{case_id}_allowed"
        db.set_setting(key, json.dumps(sorted(set(json.loads(db.get_setting(key, "[]"))) | set(values))))

    def _allowed(case_id, value):
        return value in set(json.loads(db.get_setting(f"case_{case_id}_allowed", "[]")))

    def find_author_papers(case_id: int, author_name: str) -> dict:
        """The author's newest open access papers (for a newer email when the paper's address bounced or none
        was printed). Then call read_other_paper on the ones worth reading."""
        case = db.get_case(case_id)
        paper = _paper(ctx, case) if case else None
        if not paper:
            return {"error": "Paper not found"}
        author = next((a for a in paper["authors"] if a["name"] == author_name), None)
        if ctx.sandbox:
            return {"papers": [], "note": "The sandbox has no other papers."}
        if not author or not author.get("openalex_id"):
            return {"error": "Use an author name exactly as read_paper lists it, for an author with an OpenAlex id"}
        try:
            works = ctx.sources.author_works(author["openalex_id"], case["doi"])
        except Exception as error:
            return {"error": f"Lookup failed: {type(error).__name__}"}
        _allow(case_id, [w["doi"] for w in works])
        log(case_id, "contact_finder", "author_papers", {"author": author_name, "found": len(works)})
        return {"papers": works}

    def read_other_paper(case_id: int, doi: str) -> dict:
        """Read one paper returned by find_author_papers and list every email written in it with its context."""
        doi = doi.strip().lower()
        if not _allowed(case_id, doi):
            return {"error": "Only papers returned by find_author_papers for this case can be read"}
        other = ctx.sources(doi)
        if not other:
            return {"error": "Could not load that paper"}
        for src in _sources(other):
            _remember(case_id, f"Other paper {doi} ({src['name']})", src["url"], src["text"])
        snippets = [f"[{src['name']}] {snip}" for src in _sources(other) for snip in email_snippets(src["text"])][:30]
        log(case_id, "contact_finder", "read_other_paper", {"doi": doi, "emails_seen": len(snippets)})
        return {"title": other["title"], "year": other["year"], "lines_with_emails": snippets}

    async def web_search(case_id: int, query: str) -> dict:
        """Search Google for a page that shows the author's current email, such as a university staff page or
        a lab page. Returns page addresses only; read a page with read_web_page before you trust anything."""
        if ctx.sandbox or ctx.web_search is None:
            return {"pages": [], "note": "Web search is not available here."}
        try:
            pages = await ctx.web_search(query)
        except Exception as error:
            return {"error": f"Search failed: {type(error).__name__}"}
        _allow(case_id, [p["url"] for p in pages])
        log(case_id, "contact_finder", "web_search", {"query": query, "pages": len(pages)})
        return {"pages": pages[:8]}

    def read_web_page(case_id: int, url: str) -> dict:
        """Open one page returned by web_search and list every email written on it with its context."""
        from research_helper.fetch import FetchError

        if not _allowed(case_id, url):
            return {"error": "Only pages returned by web_search for this case can be read"}
        try:
            final_url, content_type, data = ctx.download(url, max_bytes=5 * 1024 * 1024)
        except FetchError as error:
            return {"error": f"Could not open the page: {error}"}
        text = html_text(data) if "html" in content_type or data.lstrip()[:1] == b"<" else data.decode("utf-8", "replace")
        _remember(case_id, f"Web page {final_url}", final_url, text)
        snippets = email_snippets(text)[:30]
        policy = policy_sentences(text)
        log(case_id, "contact_finder", "read_web_page", {"url": final_url, "emails_seen": len(snippets)})
        return {"url": final_url, "lines_with_emails": snippets, "data_policy_lines": policy, "text_start": text[:1500]}

    def record_contact(case_id: int, email: str, role: str, name: str, source: str) -> dict:
        """Save a contact. role: corresponding, coauthor or editor. source: 'paper' (the paper and every other text
        you read for this case: other papers, web pages) or 'journal'. The address must appear word for word in
        one of those texts, or it is rejected."""
        case = db.get_case(case_id)
        paper = _paper(ctx, case) if case else None
        if not paper:
            return {"error": "Paper not found. Check the DOI."}
        if source == "journal" and ctx.sandbox:
            editor = sandbox_data.EDITORS.get(paper["journal"])
            source_text, source_url = (editor or ""), f"journal://{paper['journal']}"
        elif source == "journal":
            # Live: the editorial address must be written on a journal page read with read_web_page.
            match = next((src for src in db.list_case_sources(case_id)
                          if src["name"].startswith("Web page") and email_in_source(email, src["text"])), None)
            source_text, source_url = (match["text"], match["url"]) if match else ("", "")
        else:
            # The address must be written in one of the texts we fetched; the matching one is kept as evidence.
            texts = _sources(paper) + db.list_case_sources(case_id)
            match = next((src for src in texts if email_in_source(email, src["text"])), None)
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
        """The journal's editorial office address and data sharing policy. In the sandbox both come from the
        journal list. Live, this tells you how to find them on the journal's own website."""
        case = db.get_case(case_id)
        paper = _paper(ctx, case) if case else None
        if not paper:
            return {"error": "Paper not found. Check the DOI."}
        if ctx.sandbox:
            policy = sandbox_data.DATA_POLICIES.get(paper["journal"])
            if policy:
                db.set_setting(f"case_{case_id}_policy", json.dumps({"text": policy, "url": f"journal://{paper['journal']}"}))
            return {"journal": paper["journal"], "editor_email": sandbox_data.EDITORS.get(paper["journal"]),
                    "data_policy": policy}
        saved = db.get_setting(f"case_{case_id}_policy")
        return {"journal": paper.get("journal"), "editor_email": None,
                "data_policy": json.loads(saved)["text"] if saved else None,
                "how": (f"1. web_search for '{paper.get('journal')} data availability policy' and read the journal's own "
                        f"page with read_web_page; if a data_policy_lines sentence says authors must share data, call "
                        f"record_journal_policy with that page and sentence. 2. web_search for '{paper.get('journal')} "
                        f"editorial office email' and read the journal's contact page; save the address with "
                        f"record_contact, role editor, source journal. Use only the journal's or publisher's own pages.")}

    def record_journal_policy(case_id: int, url: str, sentence: str) -> dict:
        """Save the journal's data sharing policy: a sentence from a journal page you read with read_web_page.
        The journal editor can only be written to when this is saved."""
        sentence = " ".join(sentence.split())
        page = next((src for src in db.list_case_sources(case_id) if src["url"] == url), None)
        if not page or sentence.lower() not in page["text"].lower() or len(sentence) < 20:
            return {"error": "Use a sentence exactly as data_policy_lines showed it, from a page read for this case"}
        db.set_setting(f"case_{case_id}_policy", json.dumps({"text": sentence, "url": url}))
        log(case_id, "contact_finder", "policy_saved", {"url": url, "policy": sentence})
        return {"ok": True}

    # Correspondence

    def send_email(case_id: int, contact_email: str, kind: str, subject: str, body: str) -> dict:
        """Send one email. kind: request, reminder, coauthor, editor or reply.
        The first email of a review waits for the researcher's approval."""
        researcher = db.get_researcher_for_case(case_id)
        contact = next((c for c in db.list_contacts(case_id) if c["email"] == contact_email.lower()), None)
        problems = check_email(db, case_id, researcher, contact, kind, body)
        if not problems and db.get_case(case_id)["data_route"] is None:
            db.update_case(case_id, data_route="request")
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
            db.set_message_contact(message_id, contact["id"])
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
        # A form or protocol only the researcher can give, or a reply the agent is unsure about, goes to the
        # researcher in code. Delivery failures and out of office notes are machine messages and never unsure.
        unsure = confidence < 0.7 and label not in {"bounce", "out_of_office"}
        needs_human = unsure or label in {"dua_required", "protocol_required"}
        db.update_message(message_id, label=label, status="labelled")
        result = {"ok": True, "sent_to_researcher": needs_human}
        # A dead or refusing address is closed in code, so no later email can reach it.
        if label in ("bounce", "refused"):
            contact = _contact_for_reply(case_id, message)
            if contact:
                db.set_contact_status(contact["id"], "bounced" if label == "bounce" else "refused")
                result["contact_closed"] = contact["email"]
                result["note"] = ("This address will not be written to again. Ask the contact finder for a newer "
                                  "address of the same author or another listed author."
                                  if label == "bounce" else "Nobody on this paper will be written to again.")
        log(case_id, "correspondence", "reply_labelled",
            {"message_id": message_id, "label": label, "confidence": confidence, "summary": summary,
             "sent_to_researcher": needs_human, "contact_closed": result.get("contact_closed")})
        if needs_human:
            why = (f"The author asked for something only you can give: {summary}" if not unsure
                   else f"The agents are not sure what this reply means, so you decide: {summary}")
            hand_to_researcher(db, ctx.mail, case_id, why)
            result["note"] = "The paper now waits for the researcher. Record your decision with state waiting_researcher."
        return result

    def _contact_for_reply(case_id, message):
        """Who a reply is about: the sender when it is a saved contact, otherwise the last address we wrote to.
        A delivery failure is always about the last address we wrote to."""
        contacts = db.list_contacts(case_id)
        # Gmail writes "Name <address>", the sandbox only the address; take the address either way.
        line = (re.search(r"^From:(.*)$", message["body"], re.MULTILINE) or [None, ""])[1]
        sender = (EMAIL_RE.search(line) or [""])[0].lower()
        named = next((c for c in contacts if c["email"] == sender), None)
        if named:
            return named
        sent = [m for m in db.list_messages(case_id)
                if m["direction"] == "out" and m["status"] == "sent" and m["id"] < message["id"] and m["contact_id"]]
        return next((c for c in contacts if sent and c["id"] == sent[-1]["contact_id"]), None)

    # Data-checker

    def inspect_file(case_id: int, file_id: int) -> dict:
        """Read-only look at a received file: checksum check, columns, row count, values per column and empty
        cells. A text file, such as a description of the columns, comes back as text."""
        record = db.get_file(file_id)
        if not record or record["case_id"] != case_id:
            return {"error": "No such file for this case"}
        intact = verify_checksum(record["path"], record["sha256"])
        try:
            summary = describe_table(record["path"])
        except Exception as error:
            summary = {"error": f"Could not read as a table: {error}"}
        return {"filename": record["filename"], "checksum_ok": intact, "sha256": record["sha256"]} | summary

    def report_data_check(case_id: int, verdict: str, missing: str, summary: str) -> dict:
        """Record what all the files received so far cover compared with the paper. verdict: complete (the unit,
        rows and groups the paper reports are all there), partial (some of it is missing; say exactly what in
        missing), unclear (the files cannot be matched to the paper; say why). summary: one or two plain sentences
        for the researcher. Data itself is never changed."""
        if verdict not in DATA_VERDICTS:
            return {"error": f"verdict must be one of {sorted(DATA_VERDICTS)}"}
        files = db.list_files(case_id)
        if not files:
            return {"error": "No file has arrived for this case"}
        db.update_case(case_id, data_check=verdict)
        log(case_id, "data_checker", "data_checked", {"verdict": verdict, "missing": missing, "summary": summary,
                                                      "files": [f["filename"] for f in files]})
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
        limit = SANDBOX_SEARCH_LIMIT if ctx.sandbox else SEARCH_LIMIT
        with rules_lock:
            done = int(db.get_setting(f"search_count_{review_id}", "0"))
            if done >= limit:
                return {"error": f"You have run {done} searches, the most allowed. Add the papers that fit from what "
                                 "you found, then call finish_search."}
            db.set_setting(f"search_count_{review_id}", done + 1)
        if ctx.sandbox:
            matched, note = sandbox_data.search(query)
            works = [{"doi": p["doi"], "title": p["title"], "year": p["year"], "journal": p["journal"],
                      "is_oa": True, "abstract": f"{p['methods']} {p['statement']}"} for p in matched] if page == 1 else []
            note = note or ("The sandbox test lab has 45 made-up papers in total. These are all that match; another "
                            "query will not find more.")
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

    set_next_step, set_data_route, record_contact, send_email, label_reply, add_paper = (
        serial(f) for f in (set_next_step, set_data_route, record_contact, send_email, label_reply, add_paper))
    return {
        "paper_finder": [read_review, search_papers, add_paper, finish_search],
        "orchestrator": [read_case, read_paper, set_data_route, set_next_step],
        "contact_finder": [read_case, read_paper, record_contact, journal_details, record_journal_policy,
                           find_author_papers, read_other_paper, web_search, read_web_page],
        "correspondence": [read_case, read_paper, send_email, label_reply],
        "data_checker": [read_case, read_paper, inspect_file, report_data_check],
    }


def notify_researcher(db, mail, case_id, state, decision, reason):
    """Tell the researcher by email when a paper needs them or data arrived. Live only sends; the sandbox logs."""
    researcher = db.get_researcher_for_case(case_id)
    title = db.get_case(case_id)["title"] or db.get_case(case_id)["doi"]
    subject = (f"Research Helper: a paper needs you ({title[:60]})" if state == "waiting_researcher"
               else f"Research Helper: data arrived ({title[:60]})")
    body = (f"{decision}\n\n{reason}\n\nPaper: {title}\nOpen it: {config.SITE_URL}/#/papers/{case_id}\n\n"
            "This note comes from your own mailbox. Research Helper sends it only to you.")
    notify = getattr(mail, "notify", None)
    if notify:
        notify(researcher, case_id, subject, body)


def hand_to_researcher(db, mail, case_id, why):
    """Put a paper in the researcher's hands: it waits for them and they get a note. Used by code, not left to an agent."""
    case = db.get_case(case_id)
    if case["state"] in ("closed", "waiting_researcher"):
        return
    db.update_case(case_id, state="waiting_researcher", next_wake_at=None)
    db.log_event("scheduler", "needs_you", {"why": why}, case_id=case_id)
    notify_researcher(db, mail, case_id, "waiting_researcher", "A paper needs you.", why)


def check_email(db, case_id, researcher, contact, kind, body, message_id=None):
    """Every rule an email must pass, checked when the agent writes it and again when the researcher approves it.
    message_id is the waiting email being approved, so it is not counted against itself."""
    problems = []
    if contact is None:
        problems.append("Recipient is not a saved, verified contact")
    if kind not in {"request", "reminder", "coauthor", "editor", "reply"}:
        problems.append("Unknown email kind")
    if re.search(r"https?://|www\.", body, re.IGNORECASE):
        problems.append("Links are not allowed")
    for label, value in (("review title", researcher["review_title"]), ("ORCID", researcher["orcid"]),
                         ("institution", researcher["institution"]), ("PROSPERO ID", researcher["prospero_id"]),
                         ("researcher's name", researcher.get("name")), ("supervisor", researcher.get("supervisor"))):
        if value and value.lower() not in body.lower():
            problems.append(f"Missing {label}: {value}")
    if "anonymi" not in body.lower():
        problems.append("Must ask for anonymised data only")
    if "no further" not in body.lower() and "opt out" not in body.lower() and "not contact you again" not in body.lower():
        problems.append("Missing a line telling the author how to stop further emails")
    # Phrases that make an email read like a machine wrote it.
    for phrase in ("\u2014", "hope this email finds you", "hope this message finds you", "delve", "i am reaching out",
                   "i'm reaching out", "valuable insights", "thank you for your time and consideration"):
        if phrase in body.lower():
            problems.append(f"Rewrite in plain words, without: {phrase}")

    # An email a rule stopped at approval never left, so it does not count as sent: the agents may write it again.
    messages = [m for m in db.list_messages(case_id) if m["id"] != message_id and m["status"] != "blocked"]
    contacts = {c["id"]: c for c in db.list_contacts(case_id)}
    # An author who said no, or an address that bounced, is closed in code.
    if any(m["direction"] == "in" and m["label"] == "refused" for m in messages) or \
            any(c["status"] == "refused" for c in contacts.values()):
        problems.append("An author said no. Nobody on this paper is written to again")
    status = (contact or {}).get("status", "active")
    if status == "bounced":
        problems.append("This address bounced. Ask the contact finder for a newer address or another author")

    sent = [m for m in messages if m["direction"] == "out"]
    # Emails that reached someone: an email to an address that later bounced does not count.
    live = [m for m in sent if contacts.get(m["contact_id"], {}).get("status") != "bounced"]
    to_this = [m for m in live if contact and m["contact_id"] == contact.get("id")]
    if kind == "request" and live and any(m["kind"] == "request" for m in live):
        problems.append("A request was already sent for this case")
    if kind == "reminder":
        if any(m["kind"] == "reminder" for m in live):
            problems.append("Only one reminder is allowed")
        requests = [m for m in to_this if m["kind"] in ("request", "coauthor") and m["status"] == "sent"]
        if not requests:
            problems.append("No request has been sent to this address yet")
        elif db.now().isoformat() < (_parse(requests[0]["created_at"]) + timedelta(hours=REMINDER_AFTER_HOURS)).isoformat():
            problems.append("A reminder can only go 14 days after the request")
    if kind == "coauthor":
        if not any(m["kind"] == "request" for m in sent):
            problems.append("A co-author is written to only after the request to the first author")
        if to_this:
            problems.append("This co-author was already written to")
        # One co-author per paper. Only an address that bounced frees the turn for another one.
        elif any(m["kind"] == "coauthor" for m in live):
            problems.append("A co-author was already written to for this paper. Only one co-author is asked")
    is_editor = bool(contact) and contact.get("role") == "editor"
    if kind == "editor" and contact and not is_editor:
        problems.append("Editor emails go only to the journal's editorial address")
    if kind == "editor" or is_editor:
        # The editor rules hold whatever kind of email is used to reach the editorial address.
        if kind not in ("editor", "reply"):
            problems.append("The journal editor is written to only with kind editor")
        if kind == "editor" and any(m["kind"] == "editor" for m in sent):
            problems.append("The editor is contacted only once")
        if kind == "reply" and not any(m["kind"] == "editor" for m in to_this):
            problems.append("A reply to the editor is only possible after the editor email")
        if not db.get_setting(f"case_{case_id}_policy"):
            problems.append("The journal's data policy has not been found, so the editor is not written to")
    if kind == "reply":
        last_out = max((m["id"] for m in sent), default=0)
        # Only a labelled reply that a person wrote can be answered; an unread message may be a bounce.
        answers = [m for m in messages if m["direction"] == "in" and m["id"] > last_out
                   and m["label"] and m["label"] not in ("bounce", "out_of_office")]
        if not answers:
            problems.append("A reply answers a labelled message from the author; there is none waiting for an answer. "
                            "Label new messages first")

    if researcher and sent_in_last_day(db, researcher["id"]) >= DAILY_EMAIL_LIMIT:
        problems.append("Daily email limit reached")
    return problems


def _parse(stamp):
    from datetime import datetime
    return datetime.fromisoformat(stamp)


def sent_in_last_day(db, researcher_id):
    since = (db.now() - timedelta(days=1)).isoformat(timespec="seconds")
    return db.count_sent_since(since, researcher_id)


def approve_review(db, mail, researcher_id, review_id, message_ids=None):
    """Send waiting emails of a review. With message_ids only those are sent; without, all of them, and later
    emails of the review follow the same pattern without asking again."""
    if message_ids is None:
        db.set_setting(f"review_{review_id}_approved", "yes")
    sent = []
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT m.* FROM messages m JOIN cases c ON c.id = m.case_id JOIN reviews r ON r.id = c.review_id "
            "WHERE m.status = 'awaiting_approval' AND r.researcher_id = ? AND r.id = ?",
            (researcher_id, review_id),
        ).fetchall()
    if message_ids is not None:
        rows = [row for row in rows if row["id"] in set(message_ids)]
    blocked, held = [], 0
    for row in rows:
        if sent_in_last_day(db, researcher_id) >= DAILY_EMAIL_LIMIT:
            # The rest wait for tomorrow. Approving again then sends them.
            held = len(rows) - len(sent) - len(blocked)
            break
        to = db.get_setting(f"pending_to_{row['id']}")
        # Things may have changed since the email was written (a refusal, a bounce), so every rule is checked again.
        contact = next((c for c in db.list_contacts(row["case_id"]) if c["id"] == row["contact_id"]), None)
        problems = check_email(db, row["case_id"], db.get_researcher_for_case(row["case_id"]), contact,
                               row["kind"], row["body"], message_id=row["id"])
        if problems:
            db.update_message(row["id"], status="blocked")
            db.log_event("researcher", "email_blocked", {"to": to, "kind": row["kind"], "problems": problems},
                         case_id=row["case_id"])
            if db.get_case(row["case_id"])["state"] not in ("closed", "data_received", "waiting_researcher"):
                # The agents look at the paper again and choose what to do instead.
                db.update_case(row["case_id"], state="working", next_wake_at=db.now().isoformat(timespec="seconds"))
            blocked.append(row["id"])
            continue
        mail.send(row["case_id"], to, row["subject"], row["body"], kind=row["kind"], message_id=row["id"])
        db.log_event("researcher", "approved_email", {"message_id": row["id"], "to": to}, case_id=row["case_id"])
        # The wait counts from the real send: 14 days after a request, 7 after anything else.
        hours = 336 if row["kind"] == "request" else 168
        wake = (db.now() + timedelta(hours=hours)).isoformat(timespec="seconds")
        db.update_case(row["case_id"], state="waiting_reply", next_wake_at=wake)
        sent.append(row["id"])
    return {"sent": sent, "blocked": blocked, "held": held}
