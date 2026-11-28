import csv
import hashlib
import io
import secrets
from pathlib import Path

ALLOWED_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".sav", ".dta", ".json", ".zip"}
MAX_BYTES = 25 * 1024 * 1024


def store_file(db, base_dir, case_id, filename, content, message_id=None):
    """Save a received file under a random name and record its checksum. Content is never changed."""
    if isinstance(content, str):
        content = content.encode("utf-8")
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(f"File type {extension or '(none)'} is not accepted")
    if len(content) > MAX_BYTES:
        raise ValueError("File is larger than 25 MB")

    folder = Path(base_dir) / f"case_{case_id}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(8)}{extension}"
    path.write_bytes(content)

    digest = hashlib.sha256(content).hexdigest()
    file_id = db.add_file(case_id, Path(filename).name, digest, len(content), str(path), message_id=message_id)
    return {"file_id": file_id, "sha256": digest, "size": len(content)}


def verify_checksum(path, expected):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected


def describe_table(path, max_rows=5):
    """Read-only summary of a delimited file for the data-checker."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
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
