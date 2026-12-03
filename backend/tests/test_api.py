import os

import pytest

pytest.importorskip("fastapi")


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    folder = tmp_path_factory.mktemp("api")
    os.environ.update({
        "DATABASE_PATH": str(folder / "live.db"),
        "SANDBOX_DIR": str(folder / "sandboxes"),
        "LEGACY_SANDBOX_DB": str(folder / "no_legacy_sandbox.db"),
        "FILES_DIR": str(folder / "files"),
        "SIGNUP_CODE": "night owl",
        "TURNSTILE_SECRET": "test-secret",
        "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "TOKEN_KEY": "",
    })
    import importlib

    from research_helper import config
    importlib.reload(config)
    from research_helper import api as module
    importlib.reload(module)

    async def always_human(token, ip):
        return token == "ok"

    module.turnstile_ok = always_human
    return module


@pytest.fixture
def client(api):
    from fastapi.testclient import TestClient
    return TestClient(api.app, base_url="https://testserver")


def signup(client, email, code="Night Owl ", token="ok"):
    return client.post("/api/signup", json={
        "email": email, "password": "a long enough password", "name": "Test Person",
        "orcid": "0000-0002-1825-0097", "institution": "AKU", "access_code": code, "turnstile_token": token,
    })


def test_signup_needs_human_check_and_access_code(client):
    assert signup(client, "a@uni.edu.pk", token="bad").status_code == 400
    assert signup(client, "a@uni.edu.pk", code="wrong").status_code == 400
    assert signup(client, "a@uni.edu.pk").status_code == 200
    assert client.get("/api/me").json()["researcher"]["email"] == "a@uni.edu.pk"


def test_pages_need_login(api):
    from fastapi.testclient import TestClient
    anonymous = TestClient(api.app, base_url="https://testserver")
    assert anonymous.get("/api/reviews").status_code == 401
    assert anonymous.get("/api/reviews?mode=sandbox").status_code == 401


def test_sandbox_and_live_are_separate(client):
    signup(client, "b@uni.edu.pk")
    created = client.post("/api/reviews?mode=sandbox", json={"title": "Sandbox review", "prospero_id": "CRD420260001234"})
    assert created.status_code == 200
    review_id = created.json()["id"]
    from research_helper import sandbox_data
    assert len(client.get(f"/api/reviews/{review_id}/cases?mode=sandbox").json()) == sandbox_data.SHOWCASE
    assert client.get("/api/reviews").json() == []
    assert client.post(f"/api/reviews/{review_id}/advance?mode=sandbox", json={"hours": 24}).status_code == 200
    assert client.post(f"/api/reviews/{review_id}/advance?mode=sandbox", json={}).status_code == 400
    step = client.get(f"/api/reviews/{review_id}/events?mode=sandbox").json()["next"]
    assert step["kind"] in ("due", "later", "approve", "done")


def test_live_review_checks_dois_and_never_sends(client):
    signup(client, "c@uni.edu.pk")
    bad = client.post("/api/reviews", json={"title": "Live review", "prospero_id": "CRD420260001234", "dois": ["not a doi"]})
    assert bad.status_code == 400
    good = client.post("/api/reviews", json={"title": "Live review", "prospero_id": "CRD420260001234",
                                             "dois": ["https://doi.org/10.1000/ABC", "10.1000/abc"]})
    review_id = good.json()["id"]
    assert len(client.get(f"/api/reviews/{review_id}/cases").json()) == 1
    assert client.post(f"/api/reviews/{review_id}/approve", json={}).status_code == 400
    assert client.post(f"/api/reviews/{review_id}/approve").status_code == 422
    form = client.post(f"/api/reviews/{review_id}/approve", content="message_ids=1",
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert form.status_code == 422
    assert client.post(f"/api/reviews/{review_id}/advance", json={"hours": 24}).status_code == 400


def test_topic_and_marked_reviews(client):
    signup(client, "t@uni.edu.pk")
    base = {"title": "Topic review", "prospero_id": "CRD420260001234"}
    assert client.post("/api/reviews?mode=sandbox", json=base | {"input_kind": "topic", "topic": " "}).status_code == 400
    topic = client.post("/api/reviews?mode=sandbox", json=base | {"input_kind": "topic", "topic": "vitamin d", "paper_target": 3})
    review_id = topic.json()["id"]
    assert client.get(f"/api/reviews/{review_id}/cases?mode=sandbox").json() == []
    review = next(r for r in client.get("/api/reviews?mode=sandbox").json() if r["id"] == review_id)
    assert (review["input_kind"], review["topic"], review["paper_target"], review["search_state"]) == ("topic", "vitamin d", 3, "searching")
    assert client.get(f"/api/reviews/{review_id}/events?mode=sandbox").json()["searching"] is True
    marked = client.post("/api/reviews", json=base | {"input_kind": "marked", "dois": ["10.1000/xyz"]})
    cases = client.get(f"/api/reviews/{marked.json()['id']}/cases").json()
    assert [c["origin"] for c in cases] == ["marked"]


def test_other_researcher_cannot_open_a_case(api):
    from fastapi.testclient import TestClient
    owner = TestClient(api.app, base_url="https://testserver")
    signup(owner, "d@uni.edu.pk")
    review_id = owner.post("/api/reviews?mode=sandbox", json={"title": "Private review", "prospero_id": "CRD420260001234"}).json()["id"]
    case_id = owner.get(f"/api/reviews/{review_id}/cases?mode=sandbox").json()[0]["id"]

    stranger = TestClient(api.app, base_url="https://testserver")
    signup(stranger, "e@uni.edu.pk")
    assert stranger.get(f"/api/cases/{case_id}?mode=sandbox").status_code == 404
    assert stranger.get(f"/api/reviews/{review_id}/events?mode=sandbox").status_code == 404


def test_activity_needs_login_and_reports_the_cap(api, client):
    from fastapi.testclient import TestClient
    assert TestClient(api.app, base_url="https://testserver").get("/api/activity").status_code == 401
    signup(client, "cap@uni.edu.pk")
    data = client.get("/api/activity").json()
    assert data["daily_limit"] == 40 and data["sent_24h"] == 0 and data["left_24h"] == 40
    assert data["email_connected"] is False


def test_gmail_routes_are_safe_without_setup(api, client):
    signup(client, "mail@uni.edu.pk")
    assert client.post("/api/gmail/start").status_code == 503
    back = client.get("/api/gmail/callback?state=made-up&code=x", follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"].endswith("#/account?gmail=expired")
    assert client.post("/api/gmail/disconnect").json() == {"ok": True}
    assert client.get("/api/me").json()["email_connected"] is False


def test_fake_or_expired_sessions_open_nothing(api, client):
    from fastapi.testclient import TestClient
    signup(client, "owner@uni.edu.pk")
    review_id = client.post("/api/reviews?mode=sandbox", json={"title": "Owner review", "prospero_id": "CRD420260001234"}).json()["id"]
    paths = ["/api/me", "/api/reviews?mode=sandbox", f"/api/reviews/{review_id}/events?mode=sandbox",
             f"/api/reviews/{review_id}/cases?mode=sandbox"]

    forged = TestClient(api.app, base_url="https://testserver", cookies={api.SESSION_COOKIE: "made-up-token-value"})
    assert all(forged.get(p).status_code == 401 for p in paths)

    researcher = api.live_db.session_researcher(api._token_hash(client.cookies[api.SESSION_COOKIE]), api.real_now().isoformat())
    api.live_db.add_session(api._token_hash("old-token"), researcher, "2000-01-01T00:00:00+00:00")
    expired = TestClient(api.app, base_url="https://testserver", cookies={api.SESSION_COOKIE: "old-token"})
    assert all(expired.get(p).status_code == 401 for p in paths)

    other = TestClient(api.app, base_url="https://testserver")
    signup(other, "other@uni.edu.pk")
    assert other.get(f"/api/reviews/{review_id}/events?mode=sandbox").status_code == 404
    assert other.get(f"/api/reviews/{review_id}/cases?mode=sandbox").status_code == 404


def test_account_details_can_be_edited(client):
    signup(client, "edit@uni.edu.pk")
    bad = client.post("/api/me", json={"name": "Ayesha Khan", "orcid": "1234", "institution": "AKU"})
    assert bad.status_code == 422
    typo = client.post("/api/me", json={"name": "Ayesha Khan", "orcid": "0000-0002-1825-0098", "institution": "AKU"})
    assert typo.status_code == 422
    saved = client.post("/api/me", json={"name": "Ayesha Khan", "orcid": "0000-0002-1694-233X",
                                         "institution": "Aga Khan University", "supervisor": " Dr Saima "})
    assert saved.status_code == 200
    me = client.get("/api/me").json()["researcher"]
    assert (me["name"], me["orcid"], me["institution"], me["supervisor"], me["email"]) == (
        "Ayesha Khan", "0000-0002-1694-233X", "Aga Khan University", "Dr Saima", "edit@uni.edu.pk")
    client.get("/api/reviews?mode=sandbox")
    from research_helper import api
    assert api.sandbox_for(me["id"]).db.get_researcher(me["id"])["institution"] == "Aga Khan University"


def test_researcher_answers_a_paper_that_needs_them(client, api):
    import base64
    signup(client, "needs@uni.edu.pk")
    review_id = client.post("/api/reviews?mode=sandbox", json={"title": "Sandbox review", "prospero_id": "CRD420260001234",
                                                               "papers": 3}).json()["id"]
    me = client.get("/api/me").json()["researcher"]
    db = api.sandbox_for(me["id"]).db
    case = next(c for c in db.list_cases(review_id, me["id"]) if c["doi"].endswith(".003"))
    contact = db.add_contact(case["id"], "sana.malik@example.org", "corresponding", "sandbox://x", "Sana Malik", name="Sana Malik")
    sent = db.add_message(case["id"], "out", "Dear Dr Malik", status="sent", subject="Data request", kind="request")
    db.set_message_contact(sent, contact)
    db.add_message(case["id"], "in", "From: sana.malik@example.org\n\nPlease sign the agreement.", status="labelled",
                   subject="Re: data request", label="dua_required")

    url = f"/api/cases/{case['id']}/answer?mode=sandbox"
    assert client.post(url, json={"action": "send", "note": "Signed form attached."}).status_code == 400
    db.update_case(case["id"], state="waiting_researcher", next_wake_at=None)
    detail = client.get(f"/api/cases/{case['id']}?mode=sandbox").json()
    assert detail["reply_to"]["email"] == "sana.malik@example.org"
    bad = client.post(url, json={"action": "send", "note": "Dear Dr Malik, the signed agreement is attached.",
                                 "file_name": "virus.exe", "file_b64": base64.b64encode(b"x").decode()})
    assert bad.status_code == 400
    ok = client.post(url, json={"action": "send", "note": "Dear Dr Malik, the signed agreement is attached.",
                                "file_name": "agreement.pdf", "file_b64": base64.b64encode(b"%PDF-1.4").decode()})
    assert ok.status_code == 200
    after = client.get(f"/api/cases/{case['id']}?mode=sandbox").json()
    assert after["case"]["state"] == "waiting_reply"
    assert [f["filename"] for f in after["sent_files"]] == ["agreement.pdf"] and after["files"] == []
    assert after["messages"][-1]["kind"] == "reply"


def test_runs_belong_to_their_owner(client, api):
    signup(client, "runs@uni.edu.pk")
    review_id = client.post("/api/reviews?mode=sandbox", json={"title": "Sandbox review", "prospero_id": "CRD420260001234",
                                                               "papers": 1}).json()["id"]
    me = client.get("/api/me").json()["researcher"]
    db = api.sandbox_for(me["id"]).db
    run = db.start_run("orchestrator", "a new paper to read", "Case id 1", review_id=review_id)
    db.add_run_step(run, "orchestrator", "thinking", None, "Reading the paper first.")
    data = client.get(f"/api/reviews/{review_id}/runs?mode=sandbox").json()
    assert data["runs"][-1]["steps"][0]["content"] == "Reading the paper first."
    step_id = data["runs"][-1]["steps"][0]["id"]
    assert client.get(f"/api/reviews/{review_id}/runs?mode=sandbox&after_step={step_id}").json()["runs"][-1]["steps"] == []
    from fastapi.testclient import TestClient
    stranger = TestClient(api.app, base_url="https://testserver")
    assert signup(stranger, "runs.stranger@uni.edu.pk").status_code == 200
    assert stranger.get(f"/api/reviews/{review_id}/runs?mode=sandbox").status_code == 404


def test_a_new_sandbox_review_starts_at_the_real_time(client, api):
    signup(client, "clock@uni.edu.pk")
    me = client.get("/api/me").json()["researcher"]
    db = api.sandbox_for(me["id"]).db
    db.skip_time(500)
    client.post("/api/reviews?mode=sandbox", json={"title": "Sandbox review", "prospero_id": "CRD420260001234", "papers": 1})
    assert db.get_setting("clock_offset_hours") == "0"


def test_researcher_deletes_their_account_and_everything_in_it(api):
    from fastapi.testclient import TestClient
    me_client = TestClient(api.app, base_url="https://testserver")
    assert signup(me_client, "leaving@uni.edu.pk").status_code == 200
    me = me_client.get("/api/me").json()["researcher"]
    live = me_client.post("/api/reviews", json={"title": "Live review", "prospero_id": "CRD420260001234", "dois": ["10.1000/abc"]})
    sandbox = me_client.post("/api/reviews?mode=sandbox", json={"title": "Sandbox review", "prospero_id": "CRD420260001234", "papers": 2})
    assert live.status_code == sandbox.status_code == 200
    space = api.sandbox_for(me["id"])
    from research_helper.files import store_file
    case = space.db.list_cases(sandbox.json()["id"], me["id"])[0]["id"]
    stored = store_file(space.db, space.files_dir, case, "data.csv", "a,b\n1,2\n")
    db_file = api.config.SANDBOX_DIR / f"researcher_{me['id']}.db"
    assert db_file.exists() and space.db.get_file(stored["file_id"])

    stays = TestClient(api.app, base_url="https://testserver")
    assert signup(stays, "staying@uni.edu.pk").status_code == 200
    kept = stays.post("/api/reviews?mode=sandbox", json={"title": "Kept review", "prospero_id": "CRD420260001234", "papers": 1})

    assert me_client.post("/api/me/delete", json={"confirm_email": "someone@else.pk"}).status_code == 400
    assert me_client.post("/api/me/delete", json={"confirm_email": " Leaving@Uni.edu.pk "}).status_code == 200
    assert me_client.get("/api/me").status_code == 401
    assert api.live_db.get_researcher(me["id"]) is None and api.live_db.list_reviews(me["id"]) == []
    assert not db_file.exists() and not (api.config.SANDBOX_DIR / f"researcher_{me['id']}_files").exists()
    assert me["id"] not in api.SANDBOXES
    assert me_client.post("/api/login", json={"email": "leaving@uni.edu.pk", "password": "a long enough password",
                                                 "turnstile_token": "ok"}).status_code == 401
    assert [r["id"] for r in stays.get("/api/reviews?mode=sandbox").json()] == [kept.json()["id"]]


def test_a_new_sandbox_review_keeps_the_clock_while_another_review_is_at_work(client, api):
    signup(client, "clock2@uni.edu.pk")
    me = client.get("/api/me").json()["researcher"]
    db = api.sandbox_for(me["id"]).db
    client.post("/api/reviews?mode=sandbox", json={"title": "First", "prospero_id": "CRD420260001234", "papers": 1})
    db.skip_time(500)
    client.post("/api/reviews?mode=sandbox", json={"title": "Second", "prospero_id": "CRD420260001234", "papers": 1})
    assert db.get_setting("clock_offset_hours") not in ("0", None)


def test_login_needs_the_human_check(api):
    from fastapi.testclient import TestClient
    first = TestClient(api.app, base_url="https://testserver")
    signup(first, "human.login@uni.edu.pk")
    login = {"email": "human.login@uni.edu.pk", "password": "a long enough password"}
    again = TestClient(api.app, base_url="https://testserver")
    assert again.post("/api/login", json=login).status_code == 422
    assert again.post("/api/login", json=login | {"turnstile_token": "bot"}).status_code == 400
    assert again.get("/api/me").status_code == 401
    assert again.post("/api/login", json=login | {"turnstile_token": "ok"}).status_code == 200
    assert again.get("/api/me").status_code == 200


def test_a_review_without_a_prospero_id_is_fine(client):
    signup(client, "noprospero@uni.edu.pk")
    plain = client.post("/api/reviews?mode=sandbox", json={"title": "Education review", "papers": 1})
    empty = client.post("/api/reviews?mode=sandbox", json={"title": "Economics review", "prospero_id": " ", "papers": 1})
    assert plain.status_code == 200 and empty.status_code == 200
    reviews = {r["title"]: r for r in client.get("/api/reviews?mode=sandbox").json()}
    assert reviews["Education review"]["prospero_id"] is None and reviews["Economics review"]["prospero_id"] is None
    assert client.post("/api/reviews?mode=sandbox", json={"title": "Bad id review", "prospero_id": "12345"}).status_code == 422


def test_dois_are_found_however_they_are_pasted(api):
    dois, bad = api.clean_dois(["10.12669/pjms.41.4.11718", "https://doi.org/10.1000/ABC", "http://dx.doi.org/10.1000/xyz.",
                                "doi:10.5555/sandbox.001", "DOI: 10.1186/s12874-020-00964-6", "https://doi.org/10.1002%2Fsim.1234",
                                "10.1000/abc", "not a doi", "", "(see 10.1016/S0140-6736(20)30183-5).",
                                "https://doi.org/10.1000/q?utm=1#top", "10.1000/slash/"])
    assert dois == ["10.12669/pjms.41.4.11718", "10.1000/abc", "10.1000/xyz", "10.5555/sandbox.001",
                    "10.1186/s12874-020-00964-6", "10.1002/sim.1234", "10.1016/s0140-6736(20)30183-5", "10.1000/q",
                    "10.1000/slash"]
    assert bad == ["not a doi"]


def test_the_researcher_can_ask_for_the_missing_part(client, api):
    from research_helper.files import store_file
    signup(client, "more@uni.edu.pk")
    review_id = client.post("/api/reviews?mode=sandbox", json={"title": "Sandbox review", "papers": 2}).json()["id"]
    me = client.get("/api/me").json()["researcher"]
    space = api.sandbox_for(me["id"])
    first, second = space.db.list_cases(review_id, me["id"])[:2]
    url = f"/api/cases/{first['id']}/ask_more?mode=sandbox"
    note = {"note": "The placebo group is missing"}
    assert client.post(url, json=note).status_code == 400
    store_file(space.db, space.files_dir, first["id"], "data.csv", "id,arm\n1,zinc\n")
    space.db.update_case(first["id"], state="closed", step="closed", next_wake_at=None)
    space.db.add_message(first["id"], "out", "Dear author", status="sent", kind="reminder")
    assert client.post(url, json=note).status_code == 200
    case = space.db.get_case(first["id"])
    assert (case["state"], case["step"]) == ("working", "reminder") and case["next_wake_at"]
    assert space.db.get_setting(f"case_{first['id']}_ask_more") == "The placebo group is missing"
    store_file(space.db, space.files_dir, second["id"], "data.csv", "id,arm\n1,zinc\n")
    space.db.update_case(second["id"], state="data_received")
    space.db.add_message(second["id"], "in", "From: a@example.org\n\nNo more.", status="labelled", label="refused")
    assert client.post(f"/api/cases/{second['id']}/ask_more?mode=sandbox", json=note).status_code == 400


def test_a_paper_waiting_for_the_researcher_is_not_changed_while_the_agents_work(client, api):
    import asyncio
    signup(client, "busy@uni.edu.pk")
    review_id = client.post("/api/reviews?mode=sandbox", json={"title": "Busy review", "papers": 1}).json()["id"]
    me = client.get("/api/me").json()["researcher"]
    space = api.sandbox_for(me["id"])
    case = space.db.list_cases(review_id, me["id"])[0]
    space.db.update_case(case["id"], state="waiting_researcher", next_wake_at=None)
    url = f"/api/cases/{case['id']}/answer?mode=sandbox"

    async def held():
        await space.lock.acquire()
    asyncio.run(held())
    try:
        assert client.post(url, json={"action": "close"}).status_code == 409
    finally:
        space.lock.release()
    assert space.db.get_case(case["id"])["state"] == "waiting_researcher"
    assert client.post(url, json={"action": "close"}).status_code == 200


def test_expired_logins_are_cleared_at_the_next_login(api):
    db = api.live_db
    researcher = db.add_researcher("expired@uni.edu.pk", "Expired")
    db.add_session("stale-hash", researcher, "2000-01-01T00:00:00+00:00")
    db.add_session("fresh-hash", researcher, "2999-01-01T00:00:00+00:00")
    with db.connect() as conn:
        kept = {r["token_hash"] for r in conn.execute("SELECT token_hash FROM sessions WHERE researcher_id = ?", (researcher,))}
    assert kept == {"fresh-hash"}


def test_logins_are_logged_without_the_full_email(api, caplog):
    from fastapi.testclient import TestClient
    first = TestClient(api.app, base_url="https://testserver")
    signup(first, "logged.login@uni.edu.pk")
    api.security_log.addHandler(caplog.handler)
    try:
        again = TestClient(api.app, base_url="https://testserver")
        login = {"email": "logged.login@uni.edu.pk", "turnstile_token": "ok"}
        again.post("/api/login", json=login | {"password": "not the right password"})
        again.post("/api/login", json=login | {"password": "a long enough password"})
    finally:
        api.security_log.removeHandler(caplog.handler)
    lines = [r.getMessage() for r in caplog.records]
    assert any(line.startswith("login failed email=l***@uni.edu.pk") for line in lines)
    assert any(line.startswith("login ok researcher=") for line in lines)
    assert not any("logged.login" in line or "password" in line for line in lines)


def test_changing_the_password_logs_out_other_devices(api):
    from fastapi.testclient import TestClient
    me = TestClient(api.app, base_url="https://testserver")
    signup(me, "change.pw@uni.edu.pk")
    other = TestClient(api.app, base_url="https://testserver")
    old = {"email": "change.pw@uni.edu.pk", "password": "a long enough password", "turnstile_token": "ok"}
    assert other.post("/api/login", json=old).status_code == 200
    new = "a brand new long password"
    assert me.post("/api/me/password", json={"current_password": "wrong one", "new_password": new}).status_code == 400
    assert me.post("/api/me/password", json={"current_password": old["password"], "new_password": "short"}).status_code == 422
    same = {"current_password": old["password"], "new_password": old["password"]}
    assert me.post("/api/me/password", json=same).status_code == 400
    assert me.post("/api/me/password", json={"current_password": old["password"], "new_password": new}).status_code == 200
    assert me.get("/api/me").status_code == 200
    assert other.get("/api/me").status_code == 401
    fresh = TestClient(api.app, base_url="https://testserver")
    assert fresh.post("/api/login", json=old).status_code == 401
    assert fresh.post("/api/login", json=old | {"password": new}).status_code == 200


def test_admin_reset_script_sets_a_new_password(api, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    from fastapi.testclient import TestClient
    me = TestClient(api.app, base_url="https://testserver")
    signup(me, "forgot.pw@uni.edu.pk")
    researcher_id = me.get("/api/me").json()["researcher"]["id"]
    path = Path(__file__).resolve().parent.parent / "scripts" / "reset_password.py"
    spec = importlib.util.spec_from_file_location("reset_password", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    answers = iter(["a reset password from admin", "a reset password from admin"])
    monkeypatch.setattr(script, "getpass", lambda prompt="": next(answers))
    monkeypatch.setattr(script.sys, "argv", ["reset_password.py", str(researcher_id)])
    script.main()
    assert "Password changed" in capsys.readouterr().out
    assert me.get("/api/me").status_code == 401
    login = {"email": "forgot.pw@uni.edu.pk", "password": "a reset password from admin", "turnstile_token": "ok"}
    assert TestClient(api.app, base_url="https://testserver").post("/api/login", json=login).status_code == 200


def test_the_first_load_has_every_run_and_later_polls_only_the_newest(client, api):
    signup(client, "many.runs@uni.edu.pk")
    review_id = client.post("/api/reviews?mode=sandbox", json={"title": "Sandbox review", "prospero_id": "CRD420260001234",
                                                               "papers": 1}).json()["id"]
    db = api.sandbox_for(client.get("/api/me").json()["researcher"]["id"]).db
    for n in range(45):
        run = db.start_run("orchestrator", f"wake {n}", "Case id 1", review_id=review_id)
        db.add_run_step(run, "orchestrator", "says", None, f"step {n}")
    first = client.get(f"/api/reviews/{review_id}/runs?mode=sandbox").json()["runs"]
    assert len(first) >= 45 and first[0]["reason"] == "wake 0"
    step_id = first[-1]["steps"][-1]["id"]
    assert len(client.get(f"/api/reviews/{review_id}/runs?mode=sandbox&after_step={step_id}").json()["runs"]) <= 20
