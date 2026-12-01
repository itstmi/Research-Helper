import pytest

from research_helper.db import Database
from research_helper.mail import SandboxMail
from research_helper.tools import Context, approve_review, build_tools

GOOD_BODY = (
    "Dear Dr Rahman, I am preparing the systematic review 'Vitamin D in TB' (PROSPERO CRD42026000001) "
    "at Aga Khan University, ORCID 0000-0001-2345-6789. Could you share the anonymised participant data? "
    "If you prefer not to be contacted, reply 'no' and we will not contact you again. Ayesha"
)


@pytest.fixture
def tools(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.5555/sandbox.001")
    mail = SandboxMail(db, tmp_path / "files")
    tools = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    return db, mail, tools, case, researcher


def test_invented_email_is_rejected(tools):
    db, _, t, case, _ = tools
    assert "error" in t["record_contact"](case, "a.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    assert t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")["ok"]


def test_email_without_trust_details_is_blocked(tools):
    db, _, t, case, _ = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    result = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request",
                             "Hi, send data please http://x.y")
    assert result["error"]
    assert any("Links" in p for p in result["problems"])
    assert any("ORCID" in p for p in result["problems"])


def test_first_email_waits_for_approval_then_sends(tools):
    db, mail, t, case, researcher = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    result = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)
    assert result["status"] == "awaiting_approval"

    # Waiting for a reply makes no sense before the email is out, and the case must not sleep forever.
    held = t["set_next_step"](case, "request", "waiting_reply", 336, "Asked the author", "test")
    assert held["state"] == "working" and held["wake_at"] is None and "note" in held

    approve_review(db, mail, researcher, db.list_reviews(researcher)[0]["id"])
    statuses = [m["status"] for m in db.list_messages(case)]
    assert statuses == ["sent"]
    after = db.get_case(case)
    assert after["state"] == "waiting_reply" and after["next_wake_at"] is not None

    again = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)
    assert "A request was already sent for this case" in again["problems"]


def test_reminder_only_after_fourteen_days(tools):
    db, mail, t, case, researcher = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    approve_review(db, mail, researcher, db.list_reviews(researcher)[0]["id"])
    t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)

    early = t["send_email"](case, "ayesha.rahman@example.org", "reminder", "Reminder", GOOD_BODY)
    assert any("14 days" in p for p in early["problems"])

    db.skip_time(14 * 24 + 1)
    assert t["send_email"](case, "ayesha.rahman@example.org", "reminder", "Reminder", GOOD_BODY)["status"] == "sent"


def test_cannot_step_backwards(tools):
    db, _, t, case, _ = tools
    db.update_case(case, step="coauthor")
    assert "error" in t["set_next_step"](case, "request", "working", 1, "Asked again", "test")


def test_live_mailbox_keeps_drafts_without_gmail(tmp_path):
    pytest.importorskip("httpx")
    from research_helper.gmail import Gmail
    from research_helper.mail import LiveMail
    db = Database(tmp_path / "live.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.5555/sandbox.001")
    db.set_setting(f"review_{review}_approved", "yes")
    mail = LiveMail(db, Gmail("", "", "", ""), tmp_path)
    tools = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path, sandbox=True)).values() for f in group}
    tools["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    result = tools["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)
    assert result["status"] == "awaiting_approval"
    assert [m["status"] for m in db.list_messages(case)] == ["awaiting_approval"]


@pytest.fixture
def topic_tools(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789")
    review = db.add_review(researcher, "Supplements", prospero_id="CRD42026000001", input_kind="topic",
                           topic="vitamin d and zinc supplements", paper_target=2)
    mail = SandboxMail(db, tmp_path / "files")
    tools = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    return db, tools, review, researcher


def test_paper_finder_adds_only_searched_papers_up_to_target(topic_tools):
    db, t, review, researcher = topic_tools
    assert "error" in t["add_paper"](review, "10.5555/sandbox.001", "fits")
    found = t["search_papers"](review, "vitamin zinc")
    dois = [w["doi"] for w in found["works"]]
    assert "10.5555/sandbox.001" in dois and "10.5555/sandbox.002" in dois
    assert t["add_paper"](review, dois[0], "fits")["ok"]
    assert t["add_paper"](review, dois[0], "fits")["note"] == "already added"
    assert t["add_paper"](review, dois[1], "fits")["ok"]
    assert "error" in t["add_paper"](review, dois[2] if len(dois) > 2 else "10.5555/sandbox.003", "fits")
    cases = db.list_cases(review, researcher)
    assert {c["origin"] for c in cases} == {"topic"}
    assert all(c["state"] == "working" for c in cases)
    assert t["finish_search"](review, "done")["ok"]
    assert db.get_review_by_id(review)["search_state"] == "done"


def test_paper_finder_tools_refuse_other_reviews(tools):
    db, _, t, case, researcher = tools
    review = db.get_case(case)["review_id"]
    assert "error" in t["search_papers"](review, "vitamin")
    assert "error" in t["read_review"](review)


def test_read_paper_explains_origin(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("a@b.pk", "A")
    review = db.add_review(researcher, "R", input_kind="marked")
    case = db.add_case(review, "10.5555/sandbox.001", origin="marked")
    tools = {f.__name__: f for group in build_tools(Context(db, SandboxMail(db, tmp_path / "f"), tmp_path / "f")).values()
             for f in group}
    paper = tools["read_paper"](case)
    assert paper["origin"] == "marked"
    assert "Do not close" in paper["origin_meaning"]


def test_contact_must_appear_in_one_of_the_paper_sources(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("a@b.pk", "A")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/econ")
    paper = {"title": "Zinc", "journal": "J", "year": 2025, "text": "full text without emails",
             "source_url": "https://core.ac.uk/works/1", "statement": None, "authors": [],
             "sources": [{"name": "CORE", "url": "https://core.ac.uk/works/1", "text": "full text without emails"},
                         {"name": "PubMed", "url": "https://pubmed.ncbi.nlm.nih.gov/1/",
                          "text": "Bilal Ahmed: Uni. Electronic address: bilal@uni.edu.pk"}]}
    ctx = Context(db, SandboxMail(db, tmp_path / "f"), tmp_path / "f", sources=lambda doi: paper, sandbox=False)
    t = {f.__name__: f for group in build_tools(ctx).values() for f in group}
    assert "error" in t["record_contact"](case, "made.up@uni.edu.pk", "corresponding", "B", "paper")
    assert t["record_contact"](case, "bilal@uni.edu.pk", "corresponding", "Bilal Ahmed", "paper")["ok"]
    assert db.list_contacts(case)[0]["source_url"] == "https://pubmed.ncbi.nlm.nih.gov/1/"
    view = t["read_paper"](case)
    assert view["lines_with_emails"] == ["[PubMed] Bilal Ahmed: Uni. Electronic address: bilal@uni.edu.pk"]
    assert "text" not in view["sources"][0]


def test_data_route_accepts_only_links_from_the_paper(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("a@b.pk", "A")
    review = db.add_review(researcher, "R")
    public = db.add_case(review, "10.5555/sandbox.009")
    tools = {f.__name__: f for group in build_tools(Context(db, SandboxMail(db, tmp_path / "f"), tmp_path / "f")).values()
             for f in group}
    paper = tools["read_paper"](public)
    links = [l["url"] for l in paper["data_links"]]
    assert links == ["https://data.example.org/sandbox-009"]
    assert "error" in tools["set_data_route"](public, "found", "made up", ["https://zenodo.org/record/1"])
    assert "error" in tools["set_data_route"](public, "found", "no link", [])
    assert tools["set_data_route"](public, "found", "repository", links)["ok"]
    case = db.get_case(public)
    assert (case["data_route"], case["state"], case["next_wake_at"]) == ("found", "closed", None)
    assert db.list_data_links(public)[0]["url"] == links[0]


def test_data_links_from_statement():
    from research_helper.sources import data_links_in
    statement = ("Data Availability Statement: The data are openly available in Zenodo at https://doi.org/10.5281/zenodo.123 "
                 "and in the supplementary material.")
    urls = [l["url"] for l in data_links_in(statement, "10.1/article")]
    assert urls == ["https://doi.org/10.5281/zenodo.123", "https://doi.org/10.1/article"]
    assert data_links_in("Data are available on request.", "10.1/a") == []


def test_web_pages_and_other_papers_must_come_from_our_own_search(tmp_path):
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("a@b.pk", "A")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/econ")
    paper = {"title": "Zinc", "journal": "J", "year": 2025, "text": "no emails here", "source_url": "https://x.org/1",
             "statement": None, "authors": [{"name": "Bilal Ahmed", "corresponding": True, "openalex_id": "https://openalex.org/A1"}]}

    class Sources:
        def __call__(self, doi):
            return paper

        def author_works(self, author_id, exclude):
            return [{"doi": "10.1/newer", "title": "Newer", "year": 2026}]

    page = b"<html><body><p>Dr Bilal Ahmed</p><a href='mailto:bilal@uni.edu.pk'>Email</a><script>x='fake@x.org'</script></body></html>"
    ctx = Context(db, SandboxMail(db, tmp_path / "f"), tmp_path / "f", sources=Sources(), sandbox=False,
                  download=lambda url, max_bytes=0: (url, "text/html", page))
    t = {f.__name__: f for group in build_tools(ctx).values() for f in group}
    assert "error" in t["read_web_page"](case, "https://uni.edu.pk/staff/bilal")
    assert "error" in t["read_other_paper"](case, "10.1/newer")
    assert t["find_author_papers"](case, "Bilal Ahmed")["papers"][0]["doi"] == "10.1/newer"
    db.set_setting(f"case_{case}_allowed", '["https://uni.edu.pk/staff/bilal"]')
    read = t["read_web_page"](case, "https://uni.edu.pk/staff/bilal")
    assert any("bilal@uni.edu.pk" in line for line in read["lines_with_emails"])
    assert not any("fake@x.org" in line for line in read["lines_with_emails"])
    saved = t["record_contact"](case, "bilal@uni.edu.pk", "corresponding", "Bilal Ahmed", "paper")
    assert saved["ok"]
    assert db.list_contacts(case)[0]["source_url"] == "https://uni.edu.pk/staff/bilal"


def test_data_route_cannot_close_a_case_that_was_already_asked(tools):
    db, _, t, case, _ = tools
    t["read_paper"](case)
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    assert t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)["ok"]
    assert db.get_case(case)["data_route"] == "request"
    assert "error" in t["set_data_route"](case, "none", "changed my mind", [])
    assert t["set_data_route"](case, "request", "keep asking", [])["ok"]


def test_old_cases_get_a_group_on_migration(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    db = Database(path)
    researcher = db.add_researcher("a@b.pk", "A")
    review = db.add_review(researcher, "R")
    asked, closed = db.add_case(review, "10.1/a"), db.add_case(review, "10.1/b")
    db.add_message(asked, "out", "Dear", status="sent", subject="s", kind="request")
    db.update_case(closed, state="closed")
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE cases DROP COLUMN data_route")
    db = Database(path)
    assert db.get_case(asked)["data_route"] == "request"
    assert db.get_case(closed)["data_route"] == "none"


def test_threaded_tools_keep_name_signature_and_result(tools):
    import asyncio
    import inspect
    db, mail, _, case, _ = tools
    threaded = {f.__name__: f for g in build_tools(Context(db, mail, "f"), threaded=True).values() for f in g}
    read = threaded["read_paper"]
    assert inspect.iscoroutinefunction(read)
    assert list(inspect.signature(read).parameters) == ["case_id"]
    assert read.__doc__ and asyncio.run(read(case))["title"]


def test_approve_one_email_sends_only_that_one(tmp_path):
    db = Database(tmp_path / "one.db")
    researcher = db.add_researcher("o@uni.edu.pk", "O", orcid="0000-0001-2345-6789", institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    ids = []
    for n in range(2):
        case = db.add_case(review, f"10.1/{n}")
        contact = db.add_contact(case, f"a{n}@example.org", "corresponding", "paper", "a@example.org", verified=True)
        ids.append(db.add_message(case, "out", GOOD_BODY, status="awaiting_approval", subject="S", kind="request",
                                  contact_id=contact))
        db.set_setting(f"pending_to_{ids[-1]}", f"a{n}@example.org")

    class Mail:
        sent = []
        def send(self, case_id, to, subject, body, kind=None, message_id=None):
            self.sent.append(message_id)
            db.update_message(message_id, status="sent")

    mail = Mail()
    assert approve_review(db, mail, researcher, review, [ids[0]])["sent"] == [ids[0]]
    assert mail.sent == [ids[0]] and db.get_setting(f"review_{review}_approved") is None
    assert approve_review(db, mail, researcher, review)["sent"] == [ids[1]]
    assert db.get_setting(f"review_{review}_approved") == "yes"


def test_machine_phrases_are_refused(tmp_path):
    from research_helper.tools import check_email
    db = Database(tmp_path / "p.db")
    researcher = db.add_researcher("p@uni.edu.pk", "P")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/1")
    details = {"id": researcher, "review_title": None, "orcid": None, "institution": None, "prospero_id": None}
    body = ("I hope this email finds you well. Could you share the anonymised data? "
            "If you prefer not to be contacted, reply 'no' and we will not contact you again.")
    problems = check_email(db, case, details, {"role": "author"}, "request", body)
    assert any("hope this email finds you" in p for p in problems)
    plain = body.replace("I hope this email finds you well. ", "")
    assert not check_email(db, case, details, {"role": "author"}, "request", plain)


def _sent_request(db, mail, t, case, researcher, email="omar.farooq@example.org", name="Omar Farooq"):
    db.set_setting(f"review_{db.get_case(case)['review_id']}_approved", "yes")
    t["record_contact"](case, email, "corresponding", name, "paper")
    return t["send_email"](case, email, "request", "Data request", GOOD_BODY)


def test_a_bounced_address_is_closed_and_a_coauthor_is_written_to_at_once(tmp_path):
    db = Database(tmp_path / "b.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.5555/sandbox.004")
    mail = SandboxMail(db, tmp_path / "files")
    t = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    assert _sent_request(db, mail, t, case, researcher)["status"] == "sent"
    bounce = mail.fetch_new()[0]["message_id"]  # the bounce comes straight back
    labelled = t["label_reply"](case, bounce, "bounce", 0.99, "The address does not exist")
    assert labelled["contact_closed"] == "omar.farooq@example.org"
    assert db.list_contacts(case)[0]["status"] == "bounced"

    reminder = t["send_email"](case, "omar.farooq@example.org", "reminder", "Reminder", GOOD_BODY)
    assert any("bounced" in p for p in reminder["problems"])
    assert t["record_contact"](case, "hina.javed@example.org", "coauthor", "Hina Javed", "paper")["ok"]
    assert t["send_email"](case, "hina.javed@example.org", "coauthor", "Data request", GOOD_BODY)["status"] == "sent"
    again = t["send_email"](case, "hina.javed@example.org", "coauthor", "Data request", GOOD_BODY)
    assert "This co-author was already written to" in again["problems"]


def test_after_a_no_nobody_on_the_paper_is_written_to(tools):
    db, mail, t, case, researcher = tools
    _sent_request(db, mail, t, case, researcher, "ayesha.rahman@example.org", "Ayesha Rahman")
    no = db.add_message(case, "in", "From: ayesha.rahman@example.org\n\nNo, please do not contact me.", status="received")
    t["label_reply"](case, no, "refused", 0.95, "Said no")
    assert db.list_contacts(case)[0]["status"] == "refused"
    t["record_contact"](case, "imran.qureshi@example.org", "coauthor", "Imran Qureshi", "paper")
    blocked = t["send_email"](case, "imran.qureshi@example.org", "coauthor", "Data request", GOOD_BODY)
    assert any("said no" in p for p in blocked["problems"])


def test_editor_needs_the_journal_policy_and_a_reply_needs_a_message(tmp_path):
    db = Database(tmp_path / "e.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, "10.5555/sandbox.005")
    mail = SandboxMail(db, tmp_path / "files")
    t = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    _sent_request(db, mail, t, case, researcher, "nadia.hussain@example.org", "Nadia Hussain")
    assert any("there is none" in p for p in t["send_email"](case, "nadia.hussain@example.org", "reply", "Re", GOOD_BODY)["problems"])
    assert t["record_contact"](case, "editor.maternal@example.org", "editor", "Editorial office", "journal")["ok"]
    early = t["send_email"](case, "editor.maternal@example.org", "editor", "Data", GOOD_BODY)
    assert any("data policy" in p for p in early["problems"])
    assert t["journal_details"](case)["data_policy"]
    assert t["send_email"](case, "editor.maternal@example.org", "editor", "Data", GOOD_BODY)["status"] == "sent"


def test_live_journal_policy_must_be_a_sentence_from_a_page_we_read(tmp_path):
    db = Database(tmp_path / "j.db")
    researcher = db.add_researcher("a@b.pk", "A")
    case = db.add_case(db.add_review(researcher, "R"), "10.1/econ")
    paper = {"title": "Zinc", "journal": "Journal of Zinc", "year": 2025, "text": "x", "source_url": "https://x.org/1",
             "statement": None, "authors": []}
    page = (b"<html><p>Data policy</p><p>Authors must make the data behind their findings available on reasonable "
            b"request.</p><p>Contact the editorial office at office@zincjournal.org</p></html>")
    ctx = Context(db, SandboxMail(db, tmp_path / "f"), tmp_path / "f", sources=lambda doi: paper, sandbox=False,
                  download=lambda url, max_bytes=0: (url, "text/html", page))
    t = {f.__name__: f for group in build_tools(ctx).values() for f in group}
    assert "how" in t["journal_details"](case)
    db.set_setting(f"case_{case}_allowed", '["https://zincjournal.org/policy"]')
    read = t["read_web_page"](case, "https://zincjournal.org/policy")
    sentence = read["data_policy_lines"][0]
    assert "error" in t["record_journal_policy"](case, "https://zincjournal.org/policy", "Authors must share everything always.")
    assert t["record_journal_policy"](case, "https://zincjournal.org/policy", sentence)["ok"]
    assert t["record_contact"](case, "office@zincjournal.org", "editor", "Editorial office", "journal")["ok"]
    assert "error" in t["record_contact"](case, "made.up@zincjournal.org", "editor", "Editor", "journal")


def test_data_check_keeps_one_verdict_and_needs_a_file(tools):
    db, mail, t, case, _ = tools
    assert "error" in t["report_data_check"](case, "complete", "", "Nothing yet")
    from research_helper.files import store_file
    store_file(db, mail.files_dir, case, "data.csv", "id,arm\n1,placebo\n")
    assert "error" in t["report_data_check"](case, "fine", "", "x")
    assert t["report_data_check"](case, "partial", "the vitamin D group", "Only the placebo group came")["ok"]
    assert db.get_case(case)["data_check"] == "partial"


def test_needs_you_and_data_arrived_tell_the_researcher(tools):
    db, mail, t, case, _ = tools
    t["set_next_step"](case, "request", "waiting_researcher", 0, "The author wants a signed agreement", "Sign it")
    notes = [e for e in db.list_events(case_id=case) if e["action"] == "researcher_notified"]
    assert len(notes) == 1 and "needs you" in notes[0]["detail"]["subject"]
    assert db.get_case(case)["next_wake_at"] is None
    assert "error" in t["set_next_step"](case, "request", "data_received", 0, "Data came", "x")


def test_searches_are_capped(topic_tools):
    db, t, review, _ = topic_tools
    for _ in range(4):
        assert "works" in t["search_papers"](review, "vitamin")
    assert "error" in t["search_papers"](review, "zinc")


def test_snippets_never_cut_a_word():
    from research_helper.tools import email_snippets
    text = "Correspondence to Professor Bilal Ahmed, Department of Medicine, bilal@uni.edu.pk, Lahore Pakistan today"
    snippet = email_snippets(text, width=30)[0]
    assert snippet.split()[0] in text.split() and snippet.split()[-1] in text.split()


def _sandbox_tools(tmp_path, doi):
    db = Database(tmp_path / "x.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    review = db.add_review(researcher, "Vitamin D in TB", prospero_id="CRD42026000001")
    case = db.add_case(review, doi)
    mail = SandboxMail(db, tmp_path / "files")
    t = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    return db, mail, t, case, researcher


def test_editor_rules_hold_whatever_kind_is_used(tmp_path):
    db, mail, t, case, researcher = _sandbox_tools(tmp_path, "10.5555/sandbox.005")
    _sent_request(db, mail, t, case, researcher, "nadia.hussain@example.org", "Nadia Hussain")
    assert t["record_contact"](case, "editor.maternal@example.org", "editor", "Editorial office", "journal")["ok"]
    for kind in ("coauthor", "request", "reminder"):
        problems = t["send_email"](case, "editor.maternal@example.org", kind, "Data", GOOD_BODY)["problems"]
        assert any("data policy" in p for p in problems) and any("kind editor" in p for p in problems)


def test_only_one_coauthor_unless_the_first_bounced(tools):
    db, mail, t, case, researcher = tools
    _sent_request(db, mail, t, case, researcher, "ayesha.rahman@example.org", "Ayesha Rahman")
    t["record_contact"](case, "imran.qureshi@example.org", "coauthor", "Imran Qureshi", "paper")
    assert t["send_email"](case, "imran.qureshi@example.org", "coauthor", "Data request", GOOD_BODY)["status"] == "sent"
    second = db.add_contact(case, "third.author@example.org", "coauthor", "paper", "third.author@example.org",
                            verified=True)
    blocked = t["send_email"](case, "third.author@example.org", "coauthor", "Data request", GOOD_BODY)
    assert any("Only one co-author" in p for p in blocked["problems"])
    # The first co-author's address bounced, so another one may be asked.
    db.set_contact_status(db.list_contacts(case)[1]["id"], "bounced")
    assert second and t["send_email"](case, "third.author@example.org", "coauthor", "Data request", GOOD_BODY)["status"] == "sent"


def test_a_reply_needs_a_labelled_message(tools):
    db, mail, t, case, researcher = tools
    _sent_request(db, mail, t, case, researcher, "ayesha.rahman@example.org", "Ayesha Rahman")
    incoming = db.add_message(case, "in", "From: ayesha.rahman@example.org\n\nWhich variables?", status="received")
    unread = t["send_email"](case, "ayesha.rahman@example.org", "reply", "Re", GOOD_BODY)
    assert any("Label new messages first" in p for p in unread["problems"])
    t["label_reply"](case, incoming, "other", 0.9, "Asks which variables")
    assert t["send_email"](case, "ayesha.rahman@example.org", "reply", "Re", GOOD_BODY)["status"] == "sent"


def test_approving_later_checks_every_rule_again(tools):
    db, mail, t, case, researcher = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    waiting = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)["message_id"]
    # Before the researcher approves, the author is known to have said no (for example from an earlier thread).
    db.set_contact_status(db.list_contacts(case)[0]["id"], "refused")
    outcome = approve_review(db, mail, researcher, db.get_case(case)["review_id"])
    assert outcome["sent"] == [] and outcome["blocked"] == [waiting]
    assert db.get_message(waiting)["status"] == "blocked"
    assert any(e["action"] == "email_blocked" for e in db.list_events(case_id=case))


def test_a_bounce_from_a_named_sender_closes_that_address(tools):
    db, mail, t, case, researcher = tools
    _sent_request(db, mail, t, case, researcher, "ayesha.rahman@example.org", "Ayesha Rahman")
    t["record_contact"](case, "imran.qureshi@example.org", "coauthor", "Imran Qureshi", "paper")
    t["send_email"](case, "imran.qureshi@example.org", "coauthor", "Data request", GOOD_BODY)
    # Live Gmail writes the display name first. The no comes from Ayesha, not from the last address written to.
    no = db.add_message(case, "in", "From: Ayesha Rahman <Ayesha.Rahman@example.org>\n\nNo thank you.", status="received")
    t["label_reply"](case, no, "refused", 0.95, "Said no")
    statuses = {c["email"]: c["status"] for c in db.list_contacts(case)}
    assert statuses == {"ayesha.rahman@example.org": "refused", "imran.qureshi@example.org": "active"}


def test_an_unsure_label_hands_the_paper_to_the_researcher_in_code(tools):
    db, mail, t, case, researcher = tools
    _sent_request(db, mail, t, case, researcher, "ayesha.rahman@example.org", "Ayesha Rahman")
    odd = db.add_message(case, "in", "From: ayesha.rahman@example.org\n\nMaybe later, see attached?", status="received")
    result = t["label_reply"](case, odd, "other", 0.4, "Unclear answer about later")
    assert result["sent_to_researcher"] and db.get_case(case)["state"] == "waiting_researcher"
    assert any(e["action"] == "needs_you" for e in db.list_events(case_id=case))
    assert "error" in t["set_next_step"](case, "request", "waiting_reply", 336, "Wait", "x")
    assert t["set_next_step"](case, "request", "waiting_researcher", 0, "The researcher decides", "x")["ok"]
    bounce = db.add_message(case, "in", "From: mailer-daemon@example.org\n\nUndeliverable", status="received")
    assert not t["label_reply"](case, bounce, "bounce", 0.5, "Bounce")["sent_to_researcher"]


def test_data_files_of_every_accepted_kind_are_described(tmp_path):
    import io
    import json
    import zipfile
    from research_helper.files import describe_table

    def xlsx(rows):
        cells = "".join(
            f'<row r="{r + 1}">' + "".join(f'<c r="{chr(65 + c)}{r + 1}" t="inlineStr"><is><t>{v}</t></is></c>'
                                           for c, v in enumerate(row)) + "</row>" for r, row in enumerate(rows))
        ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as book:
            book.writestr("xl/workbook.xml", f'<workbook {ns} {rel}><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>')
            book.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                          '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
            book.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{cells}</sheetData></worksheet>")
        return buffer.getvalue()

    rows = [["id", "arm"], ["1", "placebo"], ["2", "zinc"]]
    (tmp_path / "d.xlsx").write_bytes(xlsx(rows))
    sheet = describe_table(tmp_path / "d.xlsx")
    assert sheet["columns"] == ["id", "arm"] and sheet["row_count"] == 2 and sheet["sheet"] == "Data"

    (tmp_path / "d.json").write_text(json.dumps({"records": [{"id": 1, "arm": "placebo"}, {"id": 2}]}))
    assert describe_table(tmp_path / "d.json")["empty_cells"] == {"id": 0, "arm": 1}

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("data/d.csv", "id,arm\n1,placebo\n")
        archive.writestr("readme.txt", "Column arm is the trial group.")
        archive.writestr("old.sav", b"\x00\x01")
    (tmp_path / "d.zip").write_bytes(buffer.getvalue())
    inside = describe_table(tmp_path / "d.zip")
    assert inside["file_count"] == 3 and inside["read"]["data/d.csv"]["row_count"] == 1
    assert "text" in inside["read"]["readme.txt"] and "unreadable" in inside["read"]["old.sav"]

    (tmp_path / "d.dta").write_bytes(b"\x00")
    assert "unreadable" in describe_table(tmp_path / "d.dta")
    (tmp_path / "bad.xlsx").write_bytes(b"not a zip")
    assert "unreadable" in describe_table(tmp_path / "bad.xlsx")


def test_an_email_for_an_unregistered_review_needs_no_prospero_id(tmp_path):
    db = Database(tmp_path / "np.db")
    researcher = db.add_researcher("ayesha@uni.edu.pk", "Ayesha", orcid="0000-0001-2345-6789",
                                   institution="Aga Khan University")
    case = db.add_case(db.add_review(researcher, "Vitamin D in TB"), "10.5555/sandbox.001")
    mail = SandboxMail(db, tmp_path / "files")
    t = {f.__name__: f for group in build_tools(Context(db, mail, tmp_path / "files")).values() for f in group}
    body = GOOD_BODY.replace(" (PROSPERO CRD42026000001)", "")
    _sent_request(db, mail, t, case, researcher, "ayesha.rahman@example.org", "Ayesha Rahman")
    from research_helper.tools import check_email
    contact = db.list_contacts(case)[0]
    assert not any("PROSPERO" in p for p in check_email(db, case, db.get_researcher_for_case(case), contact, "reminder", body))


def test_a_file_must_be_what_its_name_says(tmp_path):
    import io
    import zipfile
    from research_helper.files import content_problem, describe_table, store_file
    db = Database(tmp_path / "f.db")
    case = db.add_case(db.add_review(db.add_researcher("f@uni.edu.pk", "F"), "R"), "10.1/f")
    # A program renamed to look like data is refused, and so is a file whose content does not match its name.
    for name, content in (("data.csv", b"MZ\x90\x00 program"), ("data.xlsx", b"just text"), ("data.pdf", b"PK\x03\x04"),
                          ("data.txt", b"a,b\x00\x00binary"), ("run.zip", b"\x7fELF program")):
        with pytest.raises(ValueError):
            store_file(db, tmp_path / "files", case, name, content)
    assert content_problem(".pdf", b"%PDF-1.7 ...") is None and content_problem(".csv", b"a,b\n1,2\n") is None
    # A column called MZ is still a table, and Excel's "Unicode text" (UTF-16) is still text.
    assert content_problem(".csv", b"MZ_score,arm\n1,zinc\n") is None
    assert content_problem(".txt", "id\tarm\n1\tzinc\n".encode("utf-16")) is None
    risky = io.BytesIO()
    with zipfile.ZipFile(risky, "w") as archive:
        archive.writestr("data.csv", "a,b\n1,2\n")
        archive.writestr("setup.exe", b"MZ\x90\x00\x03\x00")
    assert "not data" in content_problem(".zip", risky.getvalue())
    # PDF and SAS files are kept for the researcher to open; a Word table is read like any table.
    assert store_file(db, tmp_path / "files", case, "tables.pdf", b"%PDF-1.7 data")["size"] > 0
    pdf = next(f for f in db.list_files(case) if f["filename"] == "tables.pdf")
    assert "unreadable" in describe_table(pdf["path"])
    buffer = io.BytesIO()
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    row = lambda *cells: "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in cells) + "</w:tr>"
    with zipfile.ZipFile(buffer, "w") as word:
        word.writestr("word/document.xml", f"<w:document {ns}><w:body><w:tbl>{row('id', 'arm')}{row('1', 'zinc')}"
                                           f"{row('2', 'placebo')}</w:tbl></w:body></w:document>")
    stored = store_file(db, tmp_path / "files", case, "data.docx", buffer.getvalue())
    table = describe_table(next(f for f in db.list_files(case) if f["id"] == stored["file_id"])["path"])
    assert table["columns"] == ["id", "arm"] and table["row_count"] == 2


def test_real_data_files_pass_and_hidden_programs_do_not():
    import io
    import zipfile
    from research_helper.files import content_problem

    def zipped(**files):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, data in files.items():
                archive.writestr(name.replace("_dot_", "."), data)
        return buffer.getvalue()

    # Kept: password protected Office files, an .xls that is text or a renamed .xlsx, a PDF with bytes before
    # %PDF, a compressed SAS transport file.
    for extension, content in ((".xlsx", b"\xd0\xcf\x11\xe0 encrypted"), (".docx", b"\xd0\xcf\x11\xe0 encrypted"),
                               (".xls", b"id\tarm\n1\tzinc\n"), (".xls", zipped(a_dot_xml=b"<x/>")),
                               (".pdf", b"\r\n%PDF-1.4 data"), (".xpt", b"**COMPRESSED** data")):
        assert content_problem(extension, content) is None, extension
    # Refused: a damaged zip (never an unhandled error), a zip in a zip holding a program, other archives inside,
    # scripts and names ending in a dot, and an Office file that is really a zip of programs.
    damaged = bytearray(zipped(data_dot_csv=b"a,b\n" * 200))
    damaged[40:60] = b"\x00" * 20
    assert "cannot be opened" in content_problem(".zip", bytes(damaged))
    inner = zipped(setup_dot_exe=b"MZ\x90\x00")
    assert "not data" in content_problem(".zip", zipped(inner_dot_zip=inner))
    assert "another archive" in content_problem(".zip", zipped(more_dot_7z=b"7z"))
    assert "not data" in content_problem(".zip", zipped(page_dot_hta=b"<html>"))
    assert "not data" in content_problem(".zip", zipped(**{"run_dot_bat_dot_": b"echo"}))
    assert "program" in content_problem(".docx", zipped(word_dot_bin=b"MZ\x90\x00\x03"))


def test_an_email_stopped_at_approval_does_not_count_as_sent(tools):
    db, mail, t, case, researcher = tools
    t["record_contact"](case, "ayesha.rahman@example.org", "corresponding", "Ayesha Rahman", "paper")
    t["record_contact"](case, "imran.qureshi@example.org", "coauthor", "Imran Qureshi", "paper")
    waiting = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request", GOOD_BODY)["message_id"]
    # The researcher changes their institution before approving, so the waiting email no longer passes.
    db.update_researcher(researcher, "Ayesha", "0000-0001-2345-6789", "King Edward Medical University", None)
    outcome = approve_review(db, mail, researcher, db.get_case(case)["review_id"])
    assert outcome["blocked"] == [waiting]
    # Nothing left, so the request can be written again, and the co-author is not next yet.
    early = t["send_email"](case, "imran.qureshi@example.org", "coauthor", "Data request",
                            GOOD_BODY.replace("Dr Rahman", "Dr Qureshi").replace("Aga Khan", "King Edward Medical"))
    assert "error" in early
    again = t["send_email"](case, "ayesha.rahman@example.org", "request", "Data request",
                            GOOD_BODY.replace("Aga Khan University", "King Edward Medical University"))
    assert "error" not in again and again.get("message_id") != waiting


def test_a_one_column_table_is_read(tmp_path):
    from research_helper.files import describe_table
    (tmp_path / "age.csv").write_text("age\n34\n51\n29\n")
    (tmp_path / "age.tsv").write_text("age\n34\n")
    assert describe_table(tmp_path / "age.csv")["row_count"] == 3
    assert describe_table(tmp_path / "age.tsv")["columns"] == ["age"]


def test_a_paper_whose_full_text_could_not_be_read_is_not_counted_as_offering_no_data(tmp_path):
    from research_helper.report import prisma_report
    db = Database(tmp_path / "t.db")
    researcher = db.add_researcher("a@b.pk", "A")
    review = db.add_review(researcher, "R")
    case = db.add_case(review, "10.1/paywall")
    paper = {"title": "Zinc", "journal": "J", "year": 2025, "text": "Zinc", "source_url": "https://doi.org/10.1/paywall",
             "statement": None, "authors": [], "data_links": [], "full_text_found": False, "source_errors": True}
    ctx = Context(db, SandboxMail(db, tmp_path / "f"), tmp_path / "f", sources=lambda doi: paper, sandbox=False)
    t = {f.__name__: f for group in build_tools(ctx).values() for f in group}
    assert "full text could not be read" in t["read_paper"](case)["note"]
    # A source was failing: the first "none" waits an hour instead of closing the paper.
    assert "error" in t["set_data_route"](case, "none", "nothing found", [])
    assert db.get_case(case)["state"] != "closed"
    assert t["set_data_route"](case, "none", "The full text could not be read", [])["ok"]
    report = prisma_report(db, review, researcher)
    assert report["totals"]["not_read"] == 1 and report["totals"]["not_eligible"] == 0
    assert report["studies"][0]["outcome"].startswith("data statement not checked")
    assert "full text could not be obtained" in report["methods_text"]
