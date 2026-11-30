import csv
import hashlib
import io
import secrets
from pathlib import Path

ALLOWED_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".sav", ".dta", ".json", ".zip"}
MAX_BYTES = 25 * 1024 * 1024
# What a researcher may attach to their own reply: a signed agreement or their protocol.
RESEARCHER_EXTENSIONS = {".pdf", ".docx", ".doc", ".odt", ".txt", ".png", ".jpg", ".jpeg"}
RESEARCHER_MAX_BYTES = 10 * 1024 * 1024
TEXT_EXTENSIONS = {".txt", ".md"}


def store_file(db, base_dir, case_id, filename, content, message_id=None, origin="author"):
    """Save a file under a random name and record its checksum. Content is never changed.
    origin author: data an author sent. origin researcher: a form or protocol the researcher sent."""
    if isinstance(content, str):
        content = content.encode("utf-8")
    extension = Path(filename).suffix.lower()
    allowed, limit = ((RESEARCHER_EXTENSIONS, RESEARCHER_MAX_BYTES) if origin == "researcher"
                      else (ALLOWED_EXTENSIONS, MAX_BYTES))
    if extension not in allowed:
        raise ValueError(f"File type {extension or '(none)'} is not accepted")
    if len(content) > limit:
        raise ValueError(f"File is larger than {limit // (1024 * 1024)} MB")

    folder = Path(base_dir) / f"case_{case_id}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(8)}{extension}"
    path.write_bytes(content)

    digest = hashlib.sha256(content).hexdigest()
    file_id = db.add_file(case_id, Path(filename).name, digest, len(content), str(path), message_id=message_id,
                          origin=origin)
    return {"file_id": file_id, "sha256": digest, "size": len(content)}


def verify_checksum(path, expected):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected


def describe_table(path, max_rows=5):
    """Read-only summary of a delimited file for the data-checker. A plain text file, such as a column
    description sent with the data, is returned as text."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if Path(path).suffix.lower() in TEXT_EXTENSIONS and not _looks_like_table(text):
        return {"text": text[:4000]}
    dialect = csv.Sniffer().sniff(text[:2048], delimiters=",\t;")
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return {"columns": [], "row_count": 0, "sample": []}
    header, body = rows[0], rows[1:]
    empty = {col: sum(1 for r in body if i >= len(r) or not r[i].strip()) for i, col in enumerate(header)}
    distinct = {col: sorted({r[i] for r in body if i < len(r)})[:10] for i, col in enumerate(header)}
    return {
        "columns": header,
        "row_count": len(body),
        "empty_cells": empty,
        "distinct_values": distinct,
        "sample": body[:max_rows],
    }


def _looks_like_table(text):
    """A .txt file can hold a tab or comma separated table; anything else is read as text."""
    lines = [line for line in text.splitlines()[:20] if line.strip()]
    for sep in ("\t", ",", ";"):
        counts = {line.count(sep) for line in lines}
        if len(lines) > 1 and len(counts) == 1 and counts.pop() > 0:
            return True
    return False
