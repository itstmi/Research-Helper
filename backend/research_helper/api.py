import asyncio
import base64
import binascii
import hashlib
import hmac
import logging
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator

from research_helper import clock, config, sandbox_data
from research_helper.db import Database
from research_helper.engine import Engine
from research_helper.files import RESEARCHER_EXTENSIONS, RESEARCHER_MAX_BYTES, content_problem, store_file
from research_helper.gmail import Gmail, GmailError
from research_helper.llm import build_models
from research_helper.mail import LiveMail, SandboxMail
from research_helper.report import prisma_report
from research_helper.sources import Core, Crossref, DataCite, LivePapers, OpenAlex, PubMed, Unpaywall, WebSearch
from research_helper.tools import DAILY_EMAIL_LIMIT, Context, approve_review, build_tools, sent_in_last_day

log = logging.getLogger(__name__)

SESSION_COOKIE = "rh_session"
SESSION_HOURS = 12
TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
DOI_PATTERN = re.compile(r"^10\.\d{4,9}/\S+$")
DOI_IN_TEXT = re.compile(r"10\.\d{4,9}/\S+")
STEP_ORDER = ["request", "reminder", "coauthor", "editor"]


def clean_dois(lines):
    """DOIs as researchers paste them: bare (10.x/y), as a link (https://doi.org/, http://dx.doi.org/),
    or with a label (doi:10.x, DOI: 10.x). Returns the clean DOIs in order and the lines with none in them."""
    dois, bad = [], []
    for line in lines:
        text = unquote(line.strip()).lower()
        if not text:
            continue
        found = [_trim_doi(d) for d in DOI_IN_TEXT.findall(text)]
        good = [d for d in found if DOI_PATTERN.match(d)]
        if not good:
            bad.append(line.strip()[:80])
        dois += good
    return list(dict.fromkeys(dois)), bad


def _trim_doi(doi):
    """Drops what a link or a sentence adds around a DOI: ?query, #fragment, a trailing slash or full stop, and a
    closing bracket that is not part of the DOI. Brackets inside a DOI, as in 10.1016/s0140-6736(20)30183-5, stay."""
    doi = re.split(r"[?#]", doi, maxsplit=1)[0]
    while doi and doi[-1] in ".,;:/\"'>]}" or (doi.endswith(")") and doi.count(")") > doi.count("(")):
        doi = doi[:-1]
    return doi


class Workspace:
    """Live and sandbox each have their own database, files, mailbox, clock and agents."""

    def __init__(self, name, db, mail, files_dir, sandbox):
        self.name = name
        self.db = db
        self.mail = mail
        self.files_dir = files_dir
        self.sandbox = sandbox
        self.engine = None
        self.lock = asyncio.Lock()

    def start(self, models, sources=None, web_search=None):
        tools = build_tools(Context(self.db, self.mail, self.files_dir, sources=sources, sandbox=self.sandbox,
                                    web_search=web_search), threaded=True)
        self.engine = Engine(self.db, self.mail, tools, models)

    async def tick(self):
        if self.lock.locked() or not self.engine:
            return
        async with self.lock:
            try:
                await self.engine.tick()
            except Exception:
                log.exception("%s scheduler tick failed", self.name)


gmail = Gmail(config.GOOGLE_CLIENT_ID, config.GOOGLE_CLIENT_SECRET, config.GMAIL_REDIRECT_URI, config.TOKEN_KEY)
live_db = Database(config.DATABASE_PATH)
SPACES = {
    "live": Workspace("live", live_db, LiveMail(live_db, gmail, config.FILES_DIR), config.FILES_DIR, sandbox=False),
}
SANDBOXES = {}  # researcher id -> that researcher's own sandbox workspace
MODEL = {"llm": None}


def sandbox_for(researcher_id):
    """Each researcher's sandbox is created the first time they open it and kept for the server's life."""
    space = SANDBOXES.get(researcher_id)
    if space is None:
        path = config.SANDBOX_DIR / f"researcher_{researcher_id}.db"
        if not path.exists() and config.LEGACY_SANDBOX_DB.exists():
            # Keep earlier sandbox reviews: copy the old shared file, then drop everyone else's records.
            path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(config.LEGACY_SANDBOX_DB) as source, sqlite3.connect(path) as target:
                source.backup(target)
            Database(path).keep_only_researcher(researcher_id)
        db = Database(path)
        files = config.SANDBOX_DIR / f"researcher_{researcher_id}_files"
        space = Workspace(f"sandbox {researcher_id}", db, SandboxMail(db, files), files, sandbox=True)
        if MODEL["llm"] is not None:
            space.start(MODEL["llm"])
        SANDBOXES[researcher_id] = space
    return space
hasher = PasswordHasher()
failed_logins = {}


async def live_scheduler():
    while True:
        await SPACES["live"].tick()
        await asyncio.sleep(config.SCHEDULER_SECONDS)


@asynccontextmanager
async def lifespan(app):
    # One model per agent (MODEL_<AGENT> in .env); agents with the same setting share one model object.
    model = build_models(config.AGENT_MODELS, config.GEMINI_MODEL, config.gemini_keys(), config.OPENAI_API_KEY)
    try:
        email = config.CONTACT_EMAIL or None
        live_sources = LivePapers(
            OpenAlex(config.openalex_key()), crossref=Crossref(email), core=Core(config.CORE_API_KEY or None),
            unpaywall=Unpaywall(email) if email else None, pubmed=PubMed(email), datacite=DataCite())
        if not email:
            log.warning("CONTACT_EMAIL is missing; open access PDFs from Unpaywall are skipped")
    except RuntimeError:
        live_sources = None
        log.warning("OPENALEX_API_KEY is missing; live reviews cannot read papers")
    MODEL["llm"] = model
    # Google Search for author pages uses the first Gemini key (the paid one on this server).
    search = WebSearch(config.gemini_keys()[0], config.GEMINI_MODEL).search
    SPACES["live"].start(model, sources=live_sources, web_search=search)
    task = asyncio.create_task(live_scheduler())
    yield
    task.cancel()


app = FastAPI(title="Research Helper API", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # Registered before CORS so CORS wraps it: even a crash reaches the browser as a readable error.
    try:
        response = await call_next(request)
    except Exception:
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        response = JSONResponse({"detail": "Something went wrong on the server. Try again in a minute."}, status_code=500)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def real_now():
    return datetime.now(timezone.utc)


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request):
    # Requests arrive through Cloudflare Tunnel, which passes the visitor's address in this header.
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")


def current_researcher(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    researcher_id = live_db.session_researcher(_token_hash(token), real_now().isoformat()) if token else None
    if not researcher_id:
        raise HTTPException(401, "Please log in")
    return live_db.get_researcher(researcher_id)


def workspace(mode: str = Query("live", pattern="^(live|sandbox)$"), researcher=Depends(current_researcher)):
    if mode == "live":
        return SPACES["live"]
    space = sandbox_for(researcher["id"])
    space.db.mirror_researcher(researcher)
    return space


def owned_review(space, review_id, researcher):
    review = space.db.get_review(review_id, researcher["id"])
    if not review:
        raise HTTPException(404, "Review not found")
    return review


EMAIL_PATTERN = r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$"


ORCID_PATTERN = r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$"


def orcid_checksum_ok(orcid):
    """The last character of an ORCID iD is a check digit (ISO 7064 MOD 11-2), so most typing mistakes are caught.
    It does not prove the iD belongs to the person."""
    digits = orcid.replace("-", "")
    total = 0
    for char in digits[:15]:
        total = (total + int(char)) * 2
    result = (12 - total % 11) % 11
    return digits[15] == ("X" if result == 10 else str(result))


class OrcidField(BaseModel):
    orcid: str = Field(pattern=ORCID_PATTERN)

    @field_validator("orcid")
    @classmethod
    def real_check_digit(cls, value):
        if not orcid_checksum_ok(value):
            raise ValueError("This ORCID iD has a typing mistake: its last digit does not match")
        return value


class Signup(OrcidField):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    password: str = Field(min_length=15, max_length=128)
    name: str = Field(min_length=2, max_length=100)
    institution: str = Field(min_length=2, max_length=150)
    supervisor: str = Field(default="", max_length=100)
    access_code: str = Field(min_length=1, max_length=200)
    turnstile_token: str = Field(min_length=1, max_length=4096)


class Profile(OrcidField):
    # The same rules as at signup. The email is the login, so it is not changed here.
    name: str = Field(min_length=2, max_length=100)
    institution: str = Field(min_length=2, max_length=150)
    supervisor: str = Field(default="", max_length=100)


class Login(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    password: str = Field(max_length=128)
    turnstile_token: str = Field(min_length=1, max_length=4096)


class NewReview(BaseModel):
    title: str = Field(min_length=5, max_length=200)
    # Optional: PROSPERO only registers reviews with a health outcome. When given it must look like one.
    prospero_id: str | None = Field(default=None, pattern=r"^CRD\d{8,14}$")

    @field_validator("prospero_id", mode="before")
    @classmethod
    def empty_is_none(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value
    # topic: agents search for papers. dois: the researcher's included papers. marked: papers the researcher
    # has read and knows say "data available upon request".
    input_kind: Literal["topic", "dois", "marked"] = "dois"
    topic: str | None = Field(default=None, max_length=300)
    paper_target: int = Field(default=25, ge=1, le=100)
    dois: list[str] = Field(default_factory=list, max_length=100)
    papers: int = Field(default=sandbox_data.SHOWCASE, ge=1, le=sandbox_data.SHOWCASE)


class Advance(BaseModel):
    # The pages send to_next: the clock jumps to the next step. hours stays for scripts and tests.
    hours: int | None = Field(default=None, ge=1, le=24 * 30)
    to_next: bool = False


def start_session(response, researcher_id):
    token = secrets.token_urlsafe(32)
    expires = real_now() + timedelta(hours=SESSION_HOURS)
    live_db.add_session(_token_hash(token), researcher_id, expires.isoformat())
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=True, samesite="lax",
                        max_age=SESSION_HOURS * 3600)


async def turnstile_ok(token, ip):
    if not config.TURNSTILE_SECRET:
        return False
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            result = await client.post(TURNSTILE_URL, data={"secret": config.TURNSTILE_SECRET, "response": token, "remoteip": ip})
        return result.json().get("success") is True
    except (httpx.HTTPError, ValueError):
        return False


def access_code_ok(answer):
    if not config.SIGNUP_CODE:
        return False
    return hmac.compare_digest(answer.strip().lower().encode(), config.SIGNUP_CODE.strip().lower().encode())


@app.post("/api/signup")
async def signup(data: Signup, request: Request, response: Response):
    if not await turnstile_ok(data.turnstile_token, client_ip(request)):
        raise HTTPException(400, "The human check failed. Reload the page and try again.")
    if not access_code_ok(data.access_code):
        raise HTTPException(400, "The access code is not correct.")
    if live_db.get_researcher_by_email(data.email):
        raise HTTPException(400, "Could not create account")
    researcher_id = live_db.add_researcher(data.email, data.name, orcid=data.orcid, institution=data.institution,
                                           supervisor=data.supervisor or None, password_hash=hasher.hash(data.password))
    start_session(response, researcher_id)
    return {"ok": True}


@app.post("/api/login")
async def login(data: Login, request: Request, response: Response):
    # The human check comes first, so a bot never reaches the password check or the attempt counter.
    if not await turnstile_ok(data.turnstile_token, client_ip(request)):
        raise HTTPException(400, "The human check failed. Reload the page and try again.")
    key = (client_ip(request), data.email.lower())
    attempts = [t for t in failed_logins.get(key, []) if t > time.time() - 900]
    if len(attempts) >= 5:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    researcher = live_db.get_researcher_by_email(data.email)
    try:
        if not researcher or not researcher["password_hash"]:
            raise VerifyMismatchError
        # Argon2 is slow on purpose; it runs off the event loop so other requests are not held up.
        await asyncio.to_thread(hasher.verify, researcher["password_hash"], data.password)
    except VerifyMismatchError:
        failed_logins[key] = attempts + [time.time()]
        raise HTTPException(401, "Email or password is wrong")
    failed_logins.pop(key, None)
    start_session(response, researcher["id"])
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        live_db.delete_session(_token_hash(token))
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(researcher=Depends(current_researcher)):
    account = live_db.get_gmail_account(researcher["id"])
    return {"researcher": researcher, "email_connected": SPACES["live"].mail.connected_for(researcher["id"]),
            "gmail": account["email"] if account else None}


@app.post("/api/me")
def update_me(data: Profile, researcher=Depends(current_researcher)):
    name, institution, supervisor = data.name.strip(), data.institution.strip(), data.supervisor.strip()
    if len(name) < 2 or len(institution) < 2:
        raise HTTPException(400, "Write your full name and institution")
    live_db.update_researcher(researcher["id"], name, data.orcid, institution, supervisor or None)
    live_db.log_event("researcher", "profile_updated", {"fields": ["name", "orcid", "institution", "supervisor"]})
    return {"researcher": live_db.get_researcher(researcher["id"])}


class DeleteAccount(BaseModel):
    # The researcher types their own login email, so the account is never deleted by a slip of the finger.
    confirm_email: str = Field(max_length=254)


def _remove_files(paths):
    for path in paths:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            log.warning("Could not delete a stored file")


def _remove_sandbox(researcher_id):
    """The researcher's own sandbox: its database file and its files folder."""
    SANDBOXES.pop(researcher_id, None)
    db_path = config.SANDBOX_DIR / f"researcher_{researcher_id}.db"
    for path in (db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
        path.unlink(missing_ok=True)
    shutil.rmtree(config.SANDBOX_DIR / f"researcher_{researcher_id}_files", ignore_errors=True)


@app.post("/api/me/delete")
async def delete_account(data: DeleteAccount, response: Response, researcher=Depends(current_researcher)):
    """Delete the account and everything in it: live reviews, emails, files, the agents' records, the sandbox,
    the old shared sandbox's copy and the Gmail connection. It cannot be undone."""
    if data.confirm_email.strip().lower() != researcher["email"].lower():
        raise HTTPException(400, "Type the email you log in with to confirm")
    sandbox = SANDBOXES.get(researcher["id"])
    if SPACES["live"].lock.locked() or (sandbox and sandbox.lock.locked()):
        raise HTTPException(409, "The agents are working right now. Try again in a minute.")
    account = live_db.get_gmail_account(researcher["id"])
    if account:
        gmail.forget(researcher["id"])
        try:
            if gmail.configured:
                await asyncio.to_thread(gmail.revoke, gmail.refresh_token(account))
        except GmailError:
            log.warning("Could not revoke the Gmail token, it is deleted here anyway")
    async with SPACES["live"].lock:
        _remove_files(live_db.delete_researcher(researcher["id"]))
    if sandbox:
        async with sandbox.lock:
            # A round that was already queued for this sandbox finds no agents and stops.
            sandbox.engine = None
            _remove_sandbox(researcher["id"])
    else:
        _remove_sandbox(researcher["id"])
    if config.LEGACY_SANDBOX_DB.exists():
        _remove_files(Database(config.LEGACY_SANDBOX_DB).delete_researcher(researcher["id"]))
    response.delete_cookie(SESSION_COOKIE)
    log.info("An account was deleted at the researcher's request")
    return {"ok": True}


@app.get("/api/activity")
def activity(space=Depends(workspace), researcher=Depends(current_researcher)):
    # Live numbers for the side panels: what the daily email cap has left and the workspace clock.
    sent = sent_in_last_day(space.db, researcher["id"])
    return {"sent_24h": sent, "daily_limit": DAILY_EMAIL_LIMIT, "left_24h": max(DAILY_EMAIL_LIMIT - sent, 0),
            "email_connected": space.mail.connected_for(researcher["id"]), "clock": space.db.now().isoformat(timespec="seconds")}


@app.get("/api/reviews")
def reviews(space=Depends(workspace), researcher=Depends(current_researcher)):
    return space.db.list_reviews(researcher["id"])


@app.post("/api/reviews")
async def new_review(data: NewReview, space=Depends(workspace), researcher=Depends(current_researcher)):
    papers = []
    if data.input_kind == "topic":
        topic = (data.topic or "").strip()
        if len(topic) < 3:
            raise HTTPException(400, "Write the topic of your review")
    elif space.sandbox:
        papers = [(p["doi"], p["title"]) for p in sandbox_data.PAPERS[: data.papers]]
    else:
        dois, bad = clean_dois(data.dois)
        if bad or not dois:
            raise HTTPException(400, f"Check these DOIs: {', '.join(bad) or 'none given'}")
        papers = [(d, None) for d in dois]
    if space.sandbox:
        # A sandbox review starts on today's real date and time; the clock only moves when the researcher asks.
        # The clock is shared by the researcher's sandbox reviews, so it is only reset when no other review
        # still has agents' work going (a paper waiting only for the researcher does not count); otherwise their
        # dates would jump backwards.
        busy = [r for r in space.db.list_reviews(researcher["id"])
                if any(c["state"] not in ("closed", "data_received", "waiting_researcher")
                       for c in space.db.list_cases(r["id"], researcher["id"]))]
        if not busy:
            space.db.set_setting("clock_offset_hours", 0)
    review_id = space.db.add_review(
        researcher["id"], data.title, prospero_id=data.prospero_id, input_kind=data.input_kind,
        topic=data.topic.strip() if data.input_kind == "topic" else None,
        paper_target=data.paper_target if data.input_kind == "topic" else None)
    now = space.db.now().isoformat(timespec="seconds")
    for doi, title in papers:
        case_id = space.db.add_case(review_id, doi, title=title, origin=data.input_kind)
        space.db.update_case(case_id, state="working", next_wake_at=now)
    asyncio.create_task(space.tick())
    return {"id": review_id}


@app.get("/api/reviews/{review_id}/cases")
def cases(review_id: int, space=Depends(workspace), researcher=Depends(current_researcher)):
    owned_review(space, review_id, researcher)
    return [c | {"data_links": space.db.list_data_links(c["id"]) if c["data_route"] == "found" else [],
                 "awaiting_approval": any(m["status"] == "awaiting_approval" for m in space.db.list_messages(c["id"]))}
            for c in space.db.list_cases(review_id, researcher["id"])]


@app.get("/api/cases/{case_id}")
def case_detail(case_id: int, space=Depends(workspace), researcher=Depends(current_researcher)):
    db = space.db
    case = db.get_case_for_researcher(case_id, researcher["id"])
    if not case:
        raise HTTPException(404, "Case not found")
    keep = ("id", "filename", "sha256", "size", "created_at")
    return {
        "case": case,
        "contacts": db.list_contacts(case_id),
        "messages": db.list_messages(case_id),
        "files": [{k: f[k] for k in keep} for f in db.list_files(case_id)],
        "sent_files": [{k: f[k] for k in keep} for f in db.list_files(case_id, origin="researcher")],
        "data_links": db.list_data_links(case_id),
        "events": db.list_events(case_id=case_id),
        "reply_to": _reply_contact(db, case_id),
        "can_send": space.mail.connected_for(researcher["id"]),
    }


def _reply_contact(db, case_id):
    """The author the researcher would answer: the last address we wrote to that still works."""
    contacts = {c["id"]: c for c in db.list_contacts(case_id)}
    for message in reversed(db.list_messages(case_id)):
        contact = contacts.get(message["contact_id"])
        if message["direction"] == "out" and message["status"] == "sent" and contact and contact["status"] == "active":
            return {"email": contact["email"], "name": contact["name"]}
    return None


class Answer(BaseModel):
    # send: the researcher's own reply to the author, with the signed form or protocol attached.
    # done: the researcher dealt with it outside this tool. close: stop asking for this paper.
    action: Literal["send", "done", "close"]
    note: str = Field(default="", max_length=4000)
    file_name: str | None = Field(default=None, max_length=200)
    file_b64: str | None = Field(default=None, max_length=RESEARCHER_MAX_BYTES * 4 // 3 + 8)


class AskMore(BaseModel):
    note: str = Field(min_length=5, max_length=500)


@app.post("/api/cases/{case_id}/ask_more")
async def ask_more(case_id: int, data: AskMore, space=Depends(workspace), researcher=Depends(current_researcher)):
    """The researcher finds part of the data missing after the paper was settled. The agents ask the author for it
    and follow up as usual; the emails keep the review's approval setting."""
    db = space.db
    case = db.get_case_for_researcher(case_id, researcher["id"])
    if not case:
        raise HTTPException(404, "Case not found")
    if case["state"] not in ("data_received", "closed") or not db.list_files(case_id):
        raise HTTPException(400, "Only a paper whose data has arrived can be asked again")
    messages = db.list_messages(case_id)
    if any(m["direction"] == "in" and m["label"] == "refused" for m in messages) or \
            any(c["status"] == "refused" for c in db.list_contacts(case_id)):
        raise HTTPException(400, "An author of this paper said no, so nobody on it is written to again")
    if space.lock.locked():
        raise HTTPException(409, "The agents are working right now. Try again in a minute.")
    note = " ".join(data.note.split())
    step = case["step"]
    if step == "closed":
        # Back to the last step that was really taken, so the follow-ups after it can still happen.
        taken = [m["kind"] for m in messages if m["direction"] == "out" and m["status"] == "sent"]
        step = max((k for k in taken if k in STEP_ORDER), key=STEP_ORDER.index, default="request")
    db.update_case(case_id, state="working", step=step, next_wake_at=db.now().isoformat(timespec="seconds"))
    db.set_setting(f"case_{case_id}_ask_more", note)
    db.log_event("researcher", "asked_for_more", {"note": note}, case_id=case_id)
    asyncio.create_task(space.tick())
    return {"ok": True}


@app.post("/api/cases/{case_id}/answer")
async def answer(case_id: int, data: Answer, space=Depends(workspace), researcher=Depends(current_researcher)):
    """What the researcher does with a paper that needs them. The agents never sign or send a form themselves."""
    db = space.db
    case = db.get_case_for_researcher(case_id, researcher["id"])
    if not case:
        raise HTTPException(404, "Case not found")
    if case["state"] != "waiting_researcher":
        raise HTTPException(400, "This paper is not waiting for you")
    note = data.note.strip()
    later = (db.now() + timedelta(days=14)).isoformat(timespec="seconds")
    if data.action == "close":
        db.update_case(case_id, state="closed", step="closed", next_wake_at=None)
        db.log_event("researcher", "closed_by_researcher", {"note": note or "Closed by the researcher"}, case_id=case_id)
        return {"ok": True}
    if data.action == "done":
        db.update_case(case_id, state="waiting_reply", next_wake_at=later)
        db.log_event("researcher", "handled_myself", {"note": note or "Answered the author outside Research Helper"},
                     case_id=case_id)
        return {"ok": True}

    messages = db.list_messages(case_id)
    if any(m["direction"] == "in" and m["label"] == "refused" for m in messages) or \
            any(c["status"] == "refused" for c in db.list_contacts(case_id)):
        raise HTTPException(400, "An author of this paper said no, so nobody on it is written to again. "
                                 "Close the request instead.")
    to = _reply_contact(db, case_id)
    if not to:
        raise HTTPException(400, "There is no working address for this author. Close the request or answer them yourself.")
    if len(note) < 20:
        raise HTTPException(400, "Write a short message to the author")
    if not space.mail.connected_for(researcher["id"]):
        raise HTTPException(400, "Connect your Gmail on the Account page first.")
    if sent_in_last_day(db, researcher["id"]) >= DAILY_EMAIL_LIMIT:
        raise HTTPException(400, "The daily email limit is reached. Try again tomorrow.")
    attachment = None
    if data.file_b64:
        name = Path(data.file_name or "").name
        if Path(name).suffix.lower() not in RESEARCHER_EXTENSIONS:
            raise HTTPException(400, "Attach a PDF, Word, text or image file")
        try:
            content = base64.b64decode(data.file_b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "The file could not be read. Choose it again.")
        if len(content) > RESEARCHER_MAX_BYTES:
            raise HTTPException(400, "The file is larger than 10 MB")
        # Checked before the email goes out, so a refused file never leaves half sent.
        problem = content_problem(Path(name).suffix.lower(), content)
        if problem:
            raise HTTPException(400, f"{problem}. Choose the file again.")
        attachment = (name, content)
    asked = [m for m in db.list_messages(case_id) if m["direction"] == "in"]
    subject = asked[-1]["subject"] if asked and asked[-1]["subject"] else "Data request"
    subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    contact = next(c for c in db.list_contacts(case_id) if c["email"] == to["email"])
    try:
        message_id = await asyncio.to_thread(space.mail.send, case_id, to["email"], subject, note, "reply", None, attachment)
    except (RuntimeError, ValueError) as error:
        raise HTTPException(502, f"The email was not sent: {error}")
    db.set_message_contact(message_id, contact["id"])
    if attachment:
        store_file(db, space.files_dir, case_id, attachment[0], attachment[1], message_id=message_id, origin="researcher")
    db.update_case(case_id, state="waiting_reply", next_wake_at=later)
    db.log_event("researcher", "answered_author", {"to": to["email"], "file": attachment[0] if attachment else None},
                 case_id=case_id)
    asyncio.create_task(space.tick())
    return {"ok": True}


@app.get("/api/reviews/{review_id}/events")
def events(review_id: int, after_id: int = 0, space=Depends(workspace), researcher=Depends(current_researcher)):
    review = owned_review(space, review_id, researcher)
    searching = review.get("search_state") == "searching"
    return {"events": space.db.list_review_events(review_id, researcher["id"], after_id),
            "busy": space.lock.locked() or searching, "searching": searching,
            "clock": space.db.now().isoformat(timespec="seconds"),
            "next": clock.next_step(space.db, review_id) if space.sandbox else None}


@app.get("/api/reviews/{review_id}/runs")
def runs(review_id: int, after_step: int = 0, space=Depends(workspace), researcher=Depends(current_researcher)):
    """Each agent run with its input, thinking, tool calls, results and time, for the agent view."""
    owned_review(space, review_id, researcher)
    return {"runs": space.db.list_runs(review_id, researcher["id"], after_step=after_step),
            "busy": space.lock.locked()}


@app.get("/api/reviews/{review_id}/pending")
def pending(review_id: int, space=Depends(workspace), researcher=Depends(current_researcher)):
    owned_review(space, review_id, researcher)
    waiting = []
    for case in space.db.list_cases(review_id, researcher["id"]):
        for message in space.db.list_messages(case["id"]):
            if message["status"] == "awaiting_approval":
                waiting.append({"id": message["id"], "case_id": case["id"], "title": case["title"], "subject": message["subject"],
                                "body": message["body"], "kind": message["kind"],
                                "to": space.db.get_setting(f"pending_to_{message['id']}")})
    return {"emails": waiting, "can_send": space.mail.connected_for(researcher["id"])}


class Approve(BaseModel):
    # Leave out to send every waiting email of the review; give ids to send only those.
    message_ids: list[int] | None = Field(default=None, max_length=200)


@app.post("/api/reviews/{review_id}/approve")
async def approve(review_id: int, data: Approve | None = None, space=Depends(workspace),
                  researcher=Depends(current_researcher)):
    review = owned_review(space, review_id, researcher)
    if not space.mail.connected_for(researcher["id"]):
        raise HTTPException(400, "Connect your Gmail on the Account page first. Your emails stay saved here.")
    try:
        # Sending talks to Google, so it runs off the event loop.
        outcome = await asyncio.to_thread(approve_review, space.db, space.mail, researcher["id"], review["id"],
                                          data.message_ids if data else None)
    except RuntimeError as error:
        raise HTTPException(502, f"Gmail did not send the email: {error}. It is still saved here.")
    asyncio.create_task(space.tick())
    return {"sent": len(outcome["sent"]), "blocked": len(outcome["blocked"]), "held": outcome["held"],
            "daily_limit": DAILY_EMAIL_LIMIT}


@app.post("/api/reviews/{review_id}/advance")
async def advance(review_id: int, data: Advance, space=Depends(workspace), researcher=Depends(current_researcher)):
    owned_review(space, review_id, researcher)
    if not space.sandbox:
        raise HTTPException(400, "Time can only be moved in the sandbox")
    if space.lock.locked():
        raise HTTPException(409, "Agents are still working. Wait for them to finish.")
    if data.to_next:
        if not clock.jump(space.db, review_id):
            raise HTTPException(400, clock.next_step(space.db, review_id)["what"])
    elif data.hours:
        space.db.skip_time(data.hours)
    else:
        raise HTTPException(400, "Say how far to move the clock")
    asyncio.create_task(space.tick())
    return {"clock": space.db.now().isoformat(timespec="seconds"), "next": clock.next_step(space.db, review_id)}


@app.get("/api/reviews/{review_id}/report")
def report(review_id: int, space=Depends(workspace), researcher=Depends(current_researcher)):
    owned_review(space, review_id, researcher)
    return prisma_report(space.db, review_id, researcher["id"])


@app.get("/api/files/{file_id}")
def download(file_id: int, space=Depends(workspace), researcher=Depends(current_researcher)):
    record = space.db.get_file(file_id)
    if not record or not space.db.get_case_for_researcher(record["case_id"], researcher["id"]):
        raise HTTPException(404, "File not found")
    return FileResponse(Path(record["path"]), filename=record["filename"], media_type="application/octet-stream")


# Gmail connection (live only; the sandbox never touches a real mailbox)

def _back_to_account(result):
    return RedirectResponse(f"{config.SITE_URL}/#/account?gmail={result}", status_code=303)


@app.post("/api/gmail/start")
def gmail_start(researcher=Depends(current_researcher)):
    if not gmail.configured:
        raise HTTPException(503, "Gmail sign-in is not set up on the server yet.")
    state = secrets.token_urlsafe(32)
    live_db.add_oauth_state(_token_hash(state), researcher["id"])
    return {"url": gmail.auth_url(state, login_hint=researcher["email"])}


@app.get("/api/gmail/callback")
async def gmail_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    researcher_id = live_db.take_oauth_state(_token_hash(state)) if state else None
    if not researcher_id:
        return _back_to_account("expired")
    # The browser that finishes must be the one that started, logged in as the same researcher.
    token = request.cookies.get(SESSION_COOKIE)
    session_owner = live_db.session_researcher(_token_hash(token), real_now().isoformat()) if token else None
    if session_owner != researcher_id:
        return _back_to_account("expired")
    if error or not code:
        return _back_to_account("cancelled")
    try:
        tokens = await asyncio.to_thread(gmail.exchange, code)
        if not gmail.has_all_scopes(tokens) or not tokens.get("refresh_token"):
            if tokens.get("refresh_token"):
                await asyncio.to_thread(gmail.revoke, tokens["refresh_token"])
            return _back_to_account("missing")
        address = await asyncio.to_thread(gmail.profile_email, tokens["access_token"])
    except GmailError:
        log.warning("Gmail sign-in failed", exc_info=True)
        return _back_to_account("failed")
    previous = live_db.get_gmail_account(researcher_id)
    if previous and previous["email"] != address.lower():
        # Threads from the old mailbox cannot be read from the new one. New emails start new threads.
        live_db.clear_gmail_threads(researcher_id)
    live_db.save_gmail_account(researcher_id, address, gmail.seal(tokens["refresh_token"]))
    gmail.forget(researcher_id)
    live_db.log_event("researcher", "gmail_connected", {"email": address})
    return _back_to_account("connected")


@app.post("/api/gmail/disconnect")
async def gmail_disconnect(researcher=Depends(current_researcher)):
    account = live_db.get_gmail_account(researcher["id"])
    if account:
        live_db.delete_gmail_account(researcher["id"])
        gmail.forget(researcher["id"])
        try:
            if gmail.configured:
                await asyncio.to_thread(gmail.revoke, gmail.refresh_token(account))
        except GmailError:
            log.warning("Could not revoke the old Gmail token, it was deleted here anyway")
        live_db.log_event("researcher", "gmail_disconnected", {"email": account["email"]})
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True}
