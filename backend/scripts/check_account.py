"""Count what the databases and disk hold for one researcher, to check that deleting an account removes it all.

    python scripts/check_account.py --list     ids and names of every account (no emails)
    python scripts/check_account.py 3          what is kept for researcher 3

Run it before and after a delete. Only ids, names and counts are printed, never emails, tokens or content.
The first run also notes the paths of the researcher's stored files, so the second run can check they are gone.
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research_helper import config  # noqa: E402

REVIEWS = "SELECT id FROM reviews WHERE researcher_id = :r"
CASES = f"SELECT id FROM cases WHERE review_id IN ({REVIEWS})"
COUNTS = {
    "account": "SELECT COUNT(*) FROM researchers WHERE id = :r",
    "sessions": "SELECT COUNT(*) FROM sessions WHERE researcher_id = :r",
    "gmail connection": "SELECT COUNT(*) FROM gmail_accounts WHERE researcher_id = :r",
    "gmail sign-in links": "SELECT COUNT(*) FROM oauth_states WHERE researcher_id = :r",
    "reviews": f"SELECT COUNT(*) FROM ({REVIEWS})",
    "papers": f"SELECT COUNT(*) FROM ({CASES})",
    "emails": f"SELECT COUNT(*) FROM messages WHERE case_id IN ({CASES})",
    "contacts": f"SELECT COUNT(*) FROM contacts WHERE case_id IN ({CASES})",
    "files": f"SELECT COUNT(*) FROM files WHERE case_id IN ({CASES})",
    "texts read": f"SELECT COUNT(*) FROM case_sources WHERE case_id IN ({CASES})",
    "data links": f"SELECT COUNT(*) FROM data_links WHERE case_id IN ({CASES})",
    "gmail threads": "SELECT COUNT(*) FROM gmail_threads WHERE researcher_id = :r",
    "events": f"SELECT COUNT(*) FROM events WHERE case_id IN ({CASES}) OR review_id IN ({REVIEWS})",
    "agent runs": f"SELECT COUNT(*) FROM runs WHERE case_id IN ({CASES}) OR review_id IN ({REVIEWS})",
}


def counts(path, researcher_id):
    if not path.exists():
        return None
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
        result = {}
        for name, sql in COUNTS.items():
            try:
                result[name] = conn.execute(sql, {"r": researcher_id}).fetchone()[0]
            except sqlite3.OperationalError:
                result[name] = "-"
        paths = [row[0] for row in conn.execute(f"SELECT path FROM files WHERE case_id IN ({CASES})", {"r": researcher_id})]
    return result, paths


def show(title, found):
    if found is None:
        print(f"{title}: no database file")
        return []
    result, paths = found
    total = sum(v for v in result.values() if isinstance(v, int))
    print(f"{title}: {total} rows" + ("" if total else " (nothing left)"))
    for name, value in result.items():
        if value:
            print(f"  {name}: {value}")
    return paths


def main():
    if sys.argv[1:] == ["--list"]:
        with sqlite3.connect(f"file:{config.DATABASE_PATH}?mode=ro", uri=True) as conn:
            for row in conn.execute("SELECT id, name FROM researchers ORDER BY id"):
                print(f"{row[0]}  {row[1]}")
        return
    researcher_id = int(sys.argv[1])
    sandbox = config.SANDBOX_DIR / f"researcher_{researcher_id}.db"
    paths = show("Live database", counts(config.DATABASE_PATH, researcher_id))
    paths += show("Own sandbox database", counts(sandbox, researcher_id))
    show("Old shared sandbox", counts(config.LEGACY_SANDBOX_DB, researcher_id))
    leftovers = [p for p in (sandbox.with_name(sandbox.name + "-wal"), sandbox.with_name(sandbox.name + "-shm"),
                             config.SANDBOX_DIR / f"researcher_{researcher_id}_files") if p.exists()]
    print(f"Sandbox files and folder on disk: {len(leftovers) + sandbox.exists()}")

    noted = Path(f"/tmp/rh_account_{researcher_id}_files.txt")
    if paths:
        noted.write_text("\n".join(paths))
    if noted.exists():
        kept = [p for p in noted.read_text().splitlines() if p and Path(p).exists()]
        print(f"Stored data files still on disk: {len(kept)} of {len(noted.read_text().splitlines())}")


if __name__ == "__main__":
    main()
