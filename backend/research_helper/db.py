import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS researchers (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    orcid TEXT,
    institution TEXT,
    supervisor TEXT,
    password_hash TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    researcher_id INTEGER NOT NULL REFERENCES researchers(id),
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    researcher_id INTEGER NOT NULL REFERENCES researchers(id),
    title TEXT NOT NULL,
    prospero_id TEXT,
    input_kind TEXT NOT NULL DEFAULT 'dois',
    topic TEXT,
    paper_target INTEGER,
    search_state TEXT NOT NULL DEFAULT 'none',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    review_id INTEGER NOT NULL REFERENCES reviews(id),
    doi TEXT NOT NULL,
    title TEXT,
    statement TEXT,
    state TEXT NOT NULL DEFAULT 'new',
    step TEXT NOT NULL DEFAULT 'request',
    next_wake_at TEXT,
    origin TEXT NOT NULL DEFAULT 'dois',
    data_route TEXT,
    fulltext_url TEXT,
    data_check TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (review_id, doi)
);

-- Texts the contact-finder read for a case beyond the paper (other papers, web pages), kept as the
-- lines around each email so an address can be checked against them after a restart too.
CREATE TABLE IF NOT EXISTS case_sources (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Public places where a paper's data can be downloaded. The tool never opens or checks these files.
CREATE TABLE IF NOT EXISTS data_links (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    url TEXT NOT NULL,
    label TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (case_id, url)
);

CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    name TEXT,
    email TEXT NOT NULL,
    role TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    verified INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    contact_id INTEGER REFERENCES contacts(id),
    direction TEXT NOT NULL CHECK (direction IN ('out', 'in')),
    kind TEXT,
    subject TEXT,
    body TEXT NOT NULL,
    label TEXT,
    status TEXT NOT NULL,
    external_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    message_id INTEGER REFERENCES messages(id),
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    path TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'author',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    case_id INTEGER REFERENCES cases(id),
    review_id INTEGER REFERENCES reviews(id),
    agent TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sandbox_queue (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    reply TEXT NOT NULL,
    due_at TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS gmail_accounts (
    researcher_id INTEGER PRIMARY KEY REFERENCES researchers(id),
    email TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    connected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oauth_states (
    state_hash TEXT PRIMARY KEY,
    researcher_id INTEGER NOT NULL REFERENCES researchers(id),
    created_at TEXT NOT NULL
);

-- Only threads the agents started are ever read.
CREATE TABLE IF NOT EXISTS gmail_threads (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    researcher_id INTEGER NOT NULL REFERENCES researchers(id),
    recipient TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    last_header_id TEXT,
    seen_ids TEXT NOT NULL DEFAULT '[]',
    UNIQUE (case_id, recipient)
);

-- One agent run (a wake-up of a paper or a paper search) and every step inside it, for the agent view.
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    review_id INTEGER REFERENCES reviews(id),
    case_id INTEGER REFERENCES cases(id),
    agent TEXT NOT NULL,
    reason TEXT NOT NULL,
    input TEXT NOT NULL,
    started_at TEXT NOT NULL,
    seconds REAL,
    error TEXT
);

CREATE TABLE IF NOT EXISTS run_steps (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    agent TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_review ON runs (review_id);
CREATE INDEX IF NOT EXISTS idx_steps_run ON run_steps (run_id);
CREATE INDEX IF NOT EXISTS idx_cases_wake ON cases (next_wake_at);
CREATE INDEX IF NOT EXISTS idx_events_review ON events (review_id);
CREATE INDEX IF NOT EXISTS idx_events_case ON events (case_id);
CREATE INDEX IF NOT EXISTS idx_messages_case ON messages (case_id);
"""


# Columns added after the first release. Older database files get them on start.
# Settings stored per row id. Every key is made here, so a typo fails loudly instead of reading an empty
# setting, and a reused id and a deleted account clear the same keys.
REVIEW_SETTINGS = {"approved": "review_{}_approved", "search_seen": "search_seen_{}", "search_count": "search_count_{}"}
CASE_SETTINGS = {name: f"case_{{}}_{name}" for name in ("allowed", "policy", "stalls", "ask_more", "route_wait", "wake_before_reply")}
MESSAGE_SETTINGS = {"pending_to": "pending_to_{}"}
REVIEW_KEYS = tuple(REVIEW_SETTINGS.values())
CASE_KEYS = tuple(CASE_SETTINGS.values())
MESSAGE_KEYS = tuple(MESSAGE_SETTINGS.values())


def review_key(review_id, name):
    return REVIEW_SETTINGS[name].format(review_id)


def case_key(case_id, name):
    return CASE_SETTINGS[name].format(case_id)


def message_key(message_id, name):
    return MESSAGE_SETTINGS[name].format(message_id)

ADDED_COLUMNS = [
    # How the researcher gave the papers: a topic, a list of DOIs, or DOIs already marked "upon request".
    ("reviews", "input_kind", "TEXT NOT NULL DEFAULT 'dois'"),
    ("reviews", "topic", "TEXT"),
    ("reviews", "paper_target", "INTEGER"),
    # none, searching or done; only topic reviews search.
    ("reviews", "search_state", "TEXT NOT NULL DEFAULT 'none'"),
    ("cases", "origin", "TEXT NOT NULL DEFAULT 'dois'"),
    # found (data already public), request (ask the authors) or none (neither); set by the orchestrator.
    ("cases", "data_route", "TEXT"),
    ("cases", "fulltext_url", "TEXT"),
    ("events", "review_id", "INTEGER REFERENCES reviews(id)"),
    # complete, partial or unclear: the data checker's verdict on the files received.
    ("cases", "data_check", "TEXT"),
    # active, bounced or refused. Code never writes to a bounced or refused address again.
    ("contacts", "status", "TEXT NOT NULL DEFAULT 'active'"),
    # author (data received) or researcher (a signed form or protocol the researcher sent).
    ("files", "origin", "TEXT NOT NULL DEFAULT 'author'"),
]


class Database:
    def __init__(self, path):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            added = set()
            for table, column, ddl in ADDED_COLUMNS:
                exists = conn.execute(f"SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = '{table}'").fetchone()
                if exists and column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
                    added.add((table, column))
            conn.executescript(SCHEMA)
            if ("cases", "data_route") in added:
                # Cases from before data routes: anything with an email out was a request, a closed case
                # without one offered no data. The rest is decided when the orchestrator next wakes it.
                conn.execute("UPDATE cases SET data_route = 'request' WHERE id IN "
                             "(SELECT case_id FROM messages WHERE direction = 'out')")
                conn.execute("UPDATE cases SET data_route = 'none' WHERE data_route IS NULL AND state = 'closed'")

    @staticmethod
    def copy_file(source, target):
        """Copy a whole database file safely, even while it is in use."""
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # Time can be moved forward in sandbox mode, so every timestamp goes through here.
    def now(self):
        offset = float(self.get_setting("clock_offset_hours", "0"))
        return datetime.now(timezone.utc) + timedelta(hours=offset)

    def _stamp(self):
        return self.now().isoformat(timespec="seconds")

    def get_setting(self, key, default=None):
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key, value):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def skip_time(self, hours):
        current = float(self.get_setting("clock_offset_hours", "0"))
        self.set_setting("clock_offset_hours", current + hours)

    def add_researcher(self, email, name, orcid=None, institution=None, supervisor=None, password_hash=None):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO researchers (email, name, orcid, institution, supervisor, password_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (email.lower(), name, orcid, institution, supervisor, password_hash, self._stamp()),
            )
            return cur.lastrowid

    def mirror_researcher(self, researcher):
        """Copy an account into another database with the same id (used by the sandbox)."""
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO researchers (id, email, name, orcid, institution, supervisor, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET email = excluded.email, name = excluded.name, "
                "orcid = excluded.orcid, institution = excluded.institution, supervisor = excluded.supervisor",
                (researcher["id"], researcher["email"], researcher["name"], researcher["orcid"],
                 researcher["institution"], researcher["supervisor"], self._stamp()),
            )

    def update_researcher(self, researcher_id, name, orcid, institution, supervisor):
        with self.connect() as conn:
            conn.execute("UPDATE researchers SET name = ?, orcid = ?, institution = ?, supervisor = ? WHERE id = ?",
                         (name, orcid, institution, supervisor, researcher_id))

    def get_researcher_by_email(self, email):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM researchers WHERE email = ?", (email.lower(),)).fetchone()
        return dict(row) if row else None

    def get_researcher(self, researcher_id):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id, email, name, orcid, institution, supervisor FROM researchers WHERE id = ?",
                (researcher_id,),
            ).fetchone()
        return dict(row) if row else None

    # Session times use the real clock, not the sandbox clock.
    def add_session(self, token_hash, researcher_id, expires_at):
        with self.connect() as conn:
            # Expired logins are of no use, so they are cleared whenever someone logs in.
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (datetime.now(timezone.utc).isoformat(),))
            conn.execute("INSERT INTO sessions (token_hash, researcher_id, expires_at) VALUES (?, ?, ?)",
                         (token_hash, researcher_id, expires_at))

    def session_researcher(self, token_hash, now_iso):
        with self.connect() as conn:
            row = conn.execute("SELECT researcher_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
                               (token_hash, now_iso)).fetchone()
        return row["researcher_id"] if row else None

    def delete_session(self, token_hash):
        with self.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def list_reviews(self, researcher_id):
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM reviews WHERE researcher_id = ? ORDER BY id DESC",
                                (researcher_id,)).fetchall()
        return [dict(r) for r in rows]

    def list_review_events(self, review_id, researcher_id, after_id=0):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT e.* FROM events e LEFT JOIN cases c ON c.id = e.case_id "
                "JOIN reviews r ON r.id = COALESCE(c.review_id, e.review_id) "
                "WHERE r.id = ? AND r.researcher_id = ? AND e.id > ? ORDER BY e.id LIMIT 500",
                (review_id, researcher_id, after_id),
            ).fetchall()
        events = []
        for row in rows:
            item = dict(row)
            item["detail"] = json.loads(item["detail"])
            events.append(item)
        return events

    def add_review(self, researcher_id, title, prospero_id=None, input_kind="dois", topic=None, paper_target=None):
        search_state = "searching" if input_kind == "topic" else "none"
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO reviews (researcher_id, title, prospero_id, input_kind, topic, paper_target, search_state, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (researcher_id, title, prospero_id, input_kind, topic, paper_target, search_state, self._stamp()),
            )
            self._clear_stale(conn, cur.lastrowid, REVIEW_KEYS)
            return cur.lastrowid

    @staticmethod
    def _clear_stale(conn, new_id, patterns):
        """SQLite may give a new row the id of a deleted one. Settings kept by id must not carry over to it
        (a new review must never start already approved)."""
        conn.executemany("DELETE FROM settings WHERE key = ?", [(p.format(new_id),) for p in patterns])

    def get_review_by_id(self, review_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM reviews WHERE id = ?", (review_id,)).fetchone()
        return dict(row) if row else None

    def set_search_state(self, review_id, state):
        with self.connect() as conn:
            conn.execute("UPDATE reviews SET search_state = ? WHERE id = ?", (state, review_id))

    def searching_reviews(self):
        with self.connect() as conn:
            rows = conn.execute("SELECT id FROM reviews WHERE search_state = 'searching' ORDER BY id").fetchall()
        return [r["id"] for r in rows]

    def count_cases(self, review_id):
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) AS n FROM cases WHERE review_id = ?", (review_id,)).fetchone()["n"]

    def get_review(self, review_id, researcher_id):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM reviews WHERE id = ? AND researcher_id = ?", (review_id, researcher_id)
            ).fetchone()
        return dict(row) if row else None

    def add_case(self, review_id, doi, title=None, statement=None, origin="dois"):
        stamp = self._stamp()
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO cases (review_id, doi, title, statement, origin, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (review_id, doi.strip().lower(), title, statement, origin, stamp, stamp),
            )
            self._clear_stale(conn, cur.lastrowid, CASE_KEYS)
            return cur.lastrowid

    def get_case(self, case_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
        return dict(row) if row else None

    def get_case_for_researcher(self, case_id, researcher_id):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT c.* FROM cases c JOIN reviews r ON r.id = c.review_id "
                "WHERE c.id = ? AND r.researcher_id = ?",
                (case_id, researcher_id),
            ).fetchone()
        return dict(row) if row else None

    def list_cases(self, review_id, researcher_id):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT c.* FROM cases c JOIN reviews r ON r.id = c.review_id "
                "WHERE c.review_id = ? AND r.researcher_id = ? ORDER BY c.id",
                (review_id, researcher_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_review_papers(self, review_id):
        """DOI and title of every paper in a review."""
        with self.connect() as conn:
            rows = conn.execute("SELECT doi, title FROM cases WHERE review_id = ?", (review_id,)).fetchall()
        return [dict(r) for r in rows]

    def count_cases_in_state(self, review_id, state):
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) AS n FROM cases WHERE review_id = ? AND state = ?",
                                (review_id, state)).fetchone()["n"]

    def next_wake_case(self, review_id, skip_states):
        """The paper of a review that wakes first, leaving out papers in skip_states. None if none waits."""
        with self.connect() as conn:
            row = conn.execute(
                f"SELECT id, next_wake_at, title, doi, step, state FROM cases WHERE review_id = ? "
                f"AND next_wake_at IS NOT NULL AND state NOT IN ({','.join('?' * len(skip_states))}) "
                f"ORDER BY next_wake_at LIMIT 1", (review_id, *skip_states)).fetchone()
        return dict(row) if row else None

    _CASE_FIELDS = {"title", "statement", "state", "step", "next_wake_at", "data_route", "fulltext_url", "data_check"}

    def add_data_link(self, case_id, url, label, source):
        with self.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO data_links (case_id, url, label, source, created_at) VALUES (?, ?, ?, ?, ?)",
                         (case_id, url, label, source, self._stamp()))

    def add_usage(self, agent, tokens_in, tokens_out):
        key = f"usage_{agent}"
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            calls, used_in, used_out = json.loads(row["value"]) if row else [0, 0, 0]
            conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                         (key, json.dumps([calls + 1, used_in + tokens_in, used_out + tokens_out])))

    def usage(self):
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings WHERE key LIKE 'usage!_%' ESCAPE '!'").fetchall()
        return {r["key"][6:]: dict(zip(("calls", "tokens_in", "tokens_out"), json.loads(r["value"]))) for r in rows}

    def add_case_source(self, case_id, name, url, text):
        with self.connect() as conn:
            conn.execute("INSERT INTO case_sources (case_id, name, url, text, created_at) VALUES (?, ?, ?, ?, ?)",
                         (case_id, name, url, text, self._stamp()))

    def list_case_sources(self, case_id):
        with self.connect() as conn:
            rows = conn.execute("SELECT name, url, text FROM case_sources WHERE case_id = ? ORDER BY id", (case_id,)).fetchall()
        return [dict(r) for r in rows]

    def list_data_links(self, case_id):
        with self.connect() as conn:
            rows = conn.execute("SELECT url, label, source, created_at FROM data_links WHERE case_id = ? ORDER BY id",
                                (case_id,)).fetchall()
        return [dict(r) for r in rows]

    def update_case(self, case_id, **fields):
        unknown = set(fields) - self._CASE_FIELDS
        if unknown:
            raise ValueError(f"Unknown case fields: {sorted(unknown)}")
        if not fields:
            return
        # Column names come only from the allow-list above, values are bound.
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = list(fields.values()) + [self._stamp(), case_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE cases SET {assignments}, updated_at = ? WHERE id = ?", values)

    def due_cases(self):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cases WHERE next_wake_at IS NOT NULL AND next_wake_at <= ? "
                "AND state NOT IN ('closed') ORDER BY next_wake_at",
                (self._stamp(),),
            ).fetchall()
        return [dict(r) for r in rows]

    def add_contact(self, case_id, email, role, source_url, source_excerpt, name=None, verified=False):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO contacts (case_id, name, email, role, source_url, source_excerpt, verified, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (case_id, name, email.lower(), role, source_url, source_excerpt, int(verified), self._stamp()),
            )
            return cur.lastrowid

    def set_contact_status(self, contact_id, status):
        with self.connect() as conn:
            conn.execute("UPDATE contacts SET status = ? WHERE id = ?", (status, contact_id))

    def list_contacts(self, case_id):
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM contacts WHERE case_id = ? ORDER BY id", (case_id,)).fetchall()
        return [dict(r) for r in rows]

    def add_message(self, case_id, direction, body, status, subject=None, contact_id=None,
                    label=None, external_id=None, kind=None):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO messages (case_id, contact_id, direction, kind, subject, body, label, status, "
                "external_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (case_id, contact_id, direction, kind, subject, body, label, status, external_id, self._stamp()),
            )
            self._clear_stale(conn, cur.lastrowid, MESSAGE_KEYS)
            return cur.lastrowid

    def set_message_contact(self, message_id, contact_id):
        with self.connect() as conn:
            conn.execute("UPDATE messages SET contact_id = ? WHERE id = ?", (contact_id, message_id))

    def update_message(self, message_id, status=None, label=None, external_id=None):
        # A draft that is sent later takes the send time, so the daily cap and the 14 day reminder
        # count from when it really went out.
        sent_at = self._stamp() if status == "sent" else None
        with self.connect() as conn:
            conn.execute(
                "UPDATE messages SET status = COALESCE(?, status), label = COALESCE(?, label), "
                "external_id = COALESCE(?, external_id), created_at = COALESCE(?, created_at) WHERE id = ?",
                (status, label, external_id, sent_at, message_id),
            )

    def get_message(self, message_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return dict(row) if row else None

    def get_file(self, file_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        return dict(row) if row else None

    def get_researcher_for_case(self, case_id):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT p.*, r.id AS review_id, r.title AS review_title, r.prospero_id FROM cases c "
                "JOIN reviews r ON r.id = c.review_id JOIN researchers p ON p.id = r.researcher_id WHERE c.id = ?",
                (case_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_messages(self, case_id):
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM messages WHERE case_id = ? ORDER BY id", (case_id,)).fetchall()
        return [dict(r) for r in rows]

    def count_sent_since(self, since_iso, researcher_id=None):
        """Emails sent since a time. With a researcher, only that researcher's mailbox counts."""
        sql = ("SELECT COUNT(*) AS n FROM messages m JOIN cases c ON c.id = m.case_id JOIN reviews r ON r.id = c.review_id "
               "WHERE m.direction = 'out' AND m.status = 'sent' AND m.created_at >= ?")
        params = [since_iso]
        if researcher_id is not None:
            sql += " AND r.researcher_id = ?"
            params.append(researcher_id)
        with self.connect() as conn:
            row = conn.execute(sql, params).fetchone()
        return row["n"]

    def list_waiting_emails(self, researcher_id, review_id):
        """Emails of one review that wait for the researcher's approval."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT m.* FROM messages m JOIN cases c ON c.id = m.case_id JOIN reviews r ON r.id = c.review_id "
                "WHERE m.status = 'awaiting_approval' AND r.researcher_id = ? AND r.id = ?",
                (researcher_id, review_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_waiting_emails(self, review_id):
        with self.connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) AS n FROM messages m JOIN cases c ON c.id = m.case_id "
                "WHERE c.review_id = ? AND m.status = 'awaiting_approval'", (review_id,)).fetchone()["n"]

    def last_sent_kind(self, case_id):
        """The kind of the last email that went out on a paper (request, reminder, ...), or None."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT kind FROM messages WHERE case_id = ? AND direction = 'out' AND status = 'sent' "
                "ORDER BY id DESC LIMIT 1", (case_id,)).fetchone()
        return row["kind"] if row else None

    def add_file(self, case_id, filename, sha256, size, path, message_id=None, origin="author"):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO files (case_id, message_id, filename, sha256, size, path, origin, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (case_id, message_id, filename, sha256, size, path, origin, self._stamp()),
            )
            return cur.lastrowid

    def list_files(self, case_id, origin="author"):
        """Files of a case. By default only those the authors sent; origin researcher lists what the researcher sent."""
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM files WHERE case_id = ? AND origin = ? ORDER BY id",
                                (case_id, origin)).fetchall()
        return [dict(r) for r in rows]

    def queue_sandbox_reply(self, case_id, reply, due_at):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO sandbox_queue (case_id, reply, due_at) VALUES (?, ?, ?)",
                (case_id, json.dumps(reply), due_at),
            )

    def next_sandbox_reply(self, review_id):
        """The next sandbox reply still to arrive in a review: due_at, reply (text), title, doi. None if there is none."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT q.due_at, q.reply, c.title, c.doi FROM sandbox_queue q JOIN cases c ON c.id = q.case_id "
                "WHERE c.review_id = ? AND q.delivered = 0 ORDER BY q.due_at LIMIT 1", (review_id,)).fetchone()
        return dict(row) if row else None

    def take_due_sandbox_replies(self):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sandbox_queue WHERE delivered = 0 AND due_at <= ? ORDER BY due_at",
                (self._stamp(),),
            ).fetchall()
            conn.executemany("UPDATE sandbox_queue SET delivered = 1 WHERE id = ?", [(r["id"],) for r in rows])
        return [{"case_id": r["case_id"], "reply": json.loads(r["reply"])} for r in rows]

    def log_event(self, agent, action, detail, case_id=None, review_id=None):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO events (case_id, review_id, agent, action, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (case_id, review_id, agent, action, json.dumps(detail, ensure_ascii=False), self._stamp()),
            )
            return cur.lastrowid

    def list_events(self, case_id=None, after_id=0):
        query = "SELECT * FROM events WHERE id > ?"
        params = [after_id]
        if case_id is not None:
            query += " AND case_id = ?"
            params.append(case_id)
        with self.connect() as conn:
            rows = conn.execute(query + " ORDER BY id", params).fetchall()
        events = []
        for row in rows:
            item = dict(row)
            item["detail"] = json.loads(item["detail"])
            events.append(item)
        return events

    # Gmail connection. The refresh token arrives here already encrypted.
    def save_gmail_account(self, researcher_id, email, refresh_token_encrypted):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO gmail_accounts (researcher_id, email, refresh_token, connected_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(researcher_id) DO UPDATE SET email = excluded.email, "
                "refresh_token = excluded.refresh_token, connected_at = excluded.connected_at",
                (researcher_id, email.lower(), refresh_token_encrypted, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )

    def get_gmail_account(self, researcher_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM gmail_accounts WHERE researcher_id = ?", (researcher_id,)).fetchone()
        return dict(row) if row else None

    def delete_gmail_account(self, researcher_id):
        with self.connect() as conn:
            conn.execute("DELETE FROM gmail_accounts WHERE researcher_id = ?", (researcher_id,))

    def add_oauth_state(self, state_hash, researcher_id):
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat(timespec="seconds")
        with self.connect() as conn:
            conn.execute("DELETE FROM oauth_states WHERE created_at < ?", (cutoff,))
            conn.execute("INSERT INTO oauth_states (state_hash, researcher_id, created_at) VALUES (?, ?, ?)",
                         (state_hash, researcher_id, datetime.now(timezone.utc).isoformat(timespec="seconds")))

    def take_oauth_state(self, state_hash):
        """Use a state once. Returns the researcher id, or None if unknown or older than 15 minutes."""
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat(timespec="seconds")
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM oauth_states WHERE state_hash = ?", (state_hash,)).fetchone()
            conn.execute("DELETE FROM oauth_states WHERE state_hash = ?", (state_hash,))
        if not row or row["created_at"] < cutoff:
            return None
        return row["researcher_id"]

    def get_gmail_thread(self, case_id, recipient):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM gmail_threads WHERE case_id = ? AND recipient = ?",
                               (case_id, recipient.lower())).fetchone()
        return dict(row) if row else None

    def save_gmail_thread(self, case_id, researcher_id, recipient, thread_id, header_id, seen_ids):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO gmail_threads (case_id, researcher_id, recipient, thread_id, last_header_id, seen_ids) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(case_id, recipient) DO UPDATE SET "
                "thread_id = excluded.thread_id, last_header_id = excluded.last_header_id, seen_ids = excluded.seen_ids",
                (case_id, researcher_id, recipient.lower(), thread_id, header_id, json.dumps(seen_ids)),
            )

    def clear_gmail_threads(self, researcher_id):
        with self.connect() as conn:
            conn.execute("DELETE FROM gmail_threads WHERE researcher_id = ?", (researcher_id,))

    def list_gmail_threads(self):
        # Closed papers too: an author often answers weeks later, and that reply or file must not be lost.
        with self.connect() as conn:
            rows = conn.execute("SELECT t.* FROM gmail_threads t JOIN cases c ON c.id = t.case_id").fetchall()
        return [dict(r) for r in rows]

    def mark_gmail_seen(self, thread_row_id, seen_ids):
        with self.connect() as conn:
            conn.execute("UPDATE gmail_threads SET seen_ids = ? WHERE id = ?", (json.dumps(seen_ids), thread_row_id))

    # Agent runs, for the agent view. Times use the workspace clock, the length uses the real clock.
    def start_run(self, agent, reason, input_text, review_id=None, case_id=None):
        with self.connect() as conn:
            cur = conn.execute("INSERT INTO runs (review_id, case_id, agent, reason, input, started_at) VALUES (?, ?, ?, ?, ?, ?)",
                               (review_id, case_id, agent, reason, input_text, self._stamp()))
            return cur.lastrowid

    def add_run_step(self, run_id, agent, kind, name, content):
        with self.connect() as conn:
            conn.execute("INSERT INTO run_steps (run_id, agent, kind, name, content, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                         (run_id, agent, kind, name, content, self._stamp()))

    def finish_run(self, run_id, seconds, error=None):
        with self.connect() as conn:
            conn.execute("UPDATE runs SET seconds = ?, error = ? WHERE id = ?", (round(seconds, 1), error, run_id))

    def list_runs(self, review_id, researcher_id, after_step=0, limit=20):
        """The newest runs of a review, oldest first, each with its steps newer than after_step.
        A page that polls passes the last step id it has, so only new steps travel. A run still going has no seconds yet."""
        with self.connect() as conn:
            runs = [dict(r) for r in conn.execute(
                "SELECT u.*, c.title AS paper_title, c.doi AS paper_doi FROM runs u LEFT JOIN cases c ON c.id = u.case_id "
                "JOIN reviews r ON r.id = COALESCE(c.review_id, u.review_id) "
                "WHERE r.id = ? AND r.researcher_id = ? ORDER BY u.id DESC LIMIT ?",
                (review_id, researcher_id, limit))]
            for run in runs:
                run["steps"] = [dict(s) for s in conn.execute(
                    "SELECT id, agent, kind, name, content, created_at FROM run_steps WHERE run_id = ? AND id > ? ORDER BY id",
                    (run["id"], after_step))]
        return runs[::-1]

    def delete_researcher(self, researcher_id):
        """Remove a researcher and everything that belongs to them from this database.
        Returns the paths of their stored files so the caller can delete them from disk.
        Rows are picked with subqueries, so even a very large account is deleted in one go."""
        reviews = "SELECT id FROM reviews WHERE researcher_id = :r"
        cases = f"SELECT id FROM cases WHERE review_id IN ({reviews})"
        runs = f"SELECT id FROM runs WHERE case_id IN ({cases}) OR review_id IN ({reviews})"
        arg = {"r": researcher_id}
        with self.connect() as conn:
            person = conn.execute("SELECT email FROM researchers WHERE id = ?", (researcher_id,)).fetchone()
            account = conn.execute("SELECT email FROM gmail_accounts WHERE researcher_id = ?", (researcher_id,)).fetchone()
            paths = [row[0] for row in conn.execute(f"SELECT path FROM files WHERE case_id IN ({cases})", arg)]
            keys = [p.format(row[0]) for row in conn.execute(reviews, arg) for p in REVIEW_KEYS]
            keys += [p.format(row[0]) for row in conn.execute(cases, arg) for p in CASE_KEYS]
            keys += [p.format(row[0]) for row in conn.execute(
                f"SELECT id FROM messages WHERE case_id IN ({cases})", arg) for p in MESSAGE_KEYS]
            # Children first, so every foreign key is satisfied.
            conn.execute(f"DELETE FROM run_steps WHERE run_id IN ({runs})", arg)
            conn.execute(f"DELETE FROM runs WHERE id IN ({runs})", arg)
            conn.execute(f"DELETE FROM events WHERE case_id IN ({cases}) OR review_id IN ({reviews})", arg)
            for table in ("sandbox_queue", "files", "messages", "contacts", "data_links", "case_sources", "gmail_threads"):
                conn.execute(f"DELETE FROM {table} WHERE case_id IN ({cases})", arg)
            conn.execute(f"DELETE FROM cases WHERE id IN ({cases})", arg)
            conn.execute(f"DELETE FROM reviews WHERE id IN ({reviews})", arg)
            conn.executemany("DELETE FROM settings WHERE key = ?", [(k,) for k in keys])
            # Account level log lines that name the person's mailbox.
            for email in {row["email"] for row in (person, account) if row}:
                conn.execute("DELETE FROM events WHERE case_id IS NULL AND review_id IS NULL AND agent = 'researcher' "
                             "AND json_extract(detail, '$.email') = ?", (email,))
            for table in ("gmail_threads", "gmail_accounts", "oauth_states", "sessions"):
                conn.execute(f"DELETE FROM {table} WHERE researcher_id = ?", (researcher_id,))
            conn.execute("DELETE FROM researchers WHERE id = ?", (researcher_id,))
        return paths

    def keep_only_researcher(self, researcher_id):
        """Remove every other researcher's records. Used once when the old shared sandbox is split."""
        others = "SELECT c.id FROM cases c JOIN reviews r ON r.id = c.review_id WHERE r.researcher_id != ?"
        with self.connect() as conn:
            keys = [p.format(row[0]) for row in conn.execute("SELECT id FROM reviews WHERE researcher_id != ?",
                                                             (researcher_id,)) for p in REVIEW_KEYS]
            keys += [p.format(row[0]) for row in conn.execute(others, (researcher_id,)) for p in CASE_KEYS]
            keys += [p.format(row[0]) for row in conn.execute(
                f"SELECT id FROM messages WHERE case_id IN ({others})", (researcher_id,)) for p in MESSAGE_KEYS]
            conn.executemany("DELETE FROM settings WHERE key = ?", [(k,) for k in keys])
            conn.execute(f"DELETE FROM run_steps WHERE run_id IN (SELECT id FROM runs WHERE case_id IN ({others}))", (researcher_id,))
            for table in ("events", "sandbox_queue", "files", "messages", "contacts", "data_links", "case_sources", "runs"):
                conn.execute(f"DELETE FROM {table} WHERE case_id IN ({others})", (researcher_id,))
            conn.execute(f"DELETE FROM cases WHERE id IN ({others})", (researcher_id,))
            conn.execute("DELETE FROM events WHERE review_id IN (SELECT id FROM reviews WHERE researcher_id != ?)",
                         (researcher_id,))
            other_reviews = "SELECT id FROM reviews WHERE researcher_id != ?"
            conn.execute(f"DELETE FROM run_steps WHERE run_id IN (SELECT id FROM runs WHERE review_id IN ({other_reviews}))",
                         (researcher_id,))
            conn.execute(f"DELETE FROM runs WHERE review_id IN ({other_reviews})", (researcher_id,))
            conn.execute("DELETE FROM reviews WHERE researcher_id != ?", (researcher_id,))
            conn.execute("DELETE FROM sessions WHERE researcher_id != ?", (researcher_id,))
            conn.execute("DELETE FROM researchers WHERE id != ?", (researcher_id,))

