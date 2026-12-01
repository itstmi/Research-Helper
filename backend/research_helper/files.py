import csv
import hashlib
import io
import json
import secrets
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ALLOWED_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".sav", ".dta", ".json", ".zip"}
MAX_BYTES = 25 * 1024 * 1024
# What a researcher may attach to their own reply: a signed agreement or their protocol.
RESEARCHER_EXTENSIONS = {".pdf", ".docx", ".doc", ".odt", ".txt", ".png", ".jpg", ".jpeg"}
RESEARCHER_MAX_BYTES = 10 * 1024 * 1024
TEXT_EXTENSIONS = {".txt", ".md"}
# Accepted from authors, but there is no reader for them here without adding a package.
UNREADABLE = {".xls": "Old Excel (.xls)", ".sav": "SPSS (.sav)", ".dta": "Stata (.dta)"}
MAX_UNPACKED = 50 * 1024 * 1024
MAX_SHEETS = 10
MAX_ZIP_FILES = 10
MAX_TABLE_ROWS = 200_000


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
    """Read-only summary of a data file for the data-checker: CSV, TSV, a table in a .txt, Excel .xlsx, JSON, and
    the files inside a .zip. A plain text file, such as a column description sent with the data, comes back as
    text. Formats that cannot be read here (.xls, .sav, .dta) say so, so the researcher opens them."""
    path = Path(path)
    extension = path.suffix.lower()
    if extension == ".zip":
        return _describe_zip(path.read_bytes(), max_rows)
    return _describe_bytes(path.name, path.read_bytes(), max_rows)


def _describe_bytes(name, content, max_rows):
    extension = Path(name).suffix.lower()
    if extension in UNREADABLE:
        return {"unreadable": f"{UNREADABLE[extension]} files cannot be opened here. The researcher must open this "
                              "file and check it; report the check as unclear."}
    if extension == ".xlsx":
        return _describe_xlsx(content, max_rows)
    text = content.decode("utf-8", errors="replace")
    if extension == ".json":
        return _describe_json(text, max_rows)
    if extension in TEXT_EXTENSIONS and not _looks_like_table(text):
        return {"text": text[:4000]}
    dialect = csv.Sniffer().sniff(text[:2048], delimiters=",\t;")
    rows = list(csv.reader(io.StringIO(text), dialect))
    return _summarise(rows, max_rows)


def _summarise(rows, max_rows):
    if not rows:
        return {"columns": [], "row_count": 0, "sample": []}
    header, body = [str(c) for c in rows[0]], rows[1:]
    empty = {col: sum(1 for r in body if i >= len(r) or not str(r[i]).strip()) for i, col in enumerate(header)}
    distinct = {col: sorted({str(r[i]) for r in body if i < len(r)})[:10] for i, col in enumerate(header)}
    return {
        "columns": header,
        "row_count": len(body),
        "empty_cells": empty,
        "distinct_values": distinct,
        "sample": body[:max_rows],
    }


def _describe_json(text, max_rows):
    try:
        data = json.loads(text)
    except ValueError:
        return {"text": text[:4000], "note": "Not valid JSON"}
    if isinstance(data, dict):
        # A common shape: {"data": [...]} or {"records": [...]}.
        data = next((v for v in data.values() if isinstance(v, list)), data)
    if isinstance(data, list) and data and all(isinstance(r, dict) for r in data):
        columns = list(dict.fromkeys(k for r in data for k in r))
        return _summarise([columns] + [[r.get(c, "") for c in columns] for r in data], max_rows)
    return {"text": json.dumps(data)[:4000]}


XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _describe_xlsx(content, max_rows):
    """Each sheet of an .xlsx read with the standard library: an .xlsx is a zip of XML files."""
    try:
        book = zipfile.ZipFile(io.BytesIO(content))
        shared = []
        if "xl/sharedStrings.xml" in book.namelist():
            root = ET.fromstring(_read_member(book, "xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(f"{{{XLSX_NS['m']}}}t")) for si in root.findall("m:si", XLSX_NS)]
        workbook = ET.fromstring(_read_member(book, "xl/workbook.xml"))
        rels = ET.fromstring(_read_member(book, "xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels}
        sheets = {}
        for sheet in workbook.findall("m:sheets/m:sheet", XLSX_NS)[:MAX_SHEETS]:
            target = targets.get(sheet.get(REL_NS), "").lstrip("/")
            member = target if target.startswith("xl/") else f"xl/{target}"
            sheets[sheet.get("name")] = _summarise(_xlsx_rows(_read_member(book, member), shared), max_rows)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError) as error:
        return {"unreadable": f"The Excel file could not be read ({error}). The researcher must open it."}
    if len(sheets) == 1:
        return next(iter(sheets.values())) | {"sheet": next(iter(sheets))}
    return {"sheets": sheets}


def _xlsx_rows(xml, shared):
    rows = []
    for row in ET.fromstring(xml).iter(f"{{{XLSX_NS['m']}}}row"):
        values = {}
        for cell in row.findall("m:c", XLSX_NS):
            letters = "".join(ch for ch in cell.get("r", "") if ch.isalpha())
            index = 0
            for ch in letters:
                index = index * 26 + ord(ch.upper()) - 64
            kind, value = cell.get("t"), cell.find("m:v", XLSX_NS)
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in cell.iter(f"{{{XLSX_NS['m']}}}t"))
            elif value is None:
                text = ""
            elif kind == "s":
                text = shared[int(value.text)]
            else:
                text = value.text or ""
            values[(index or len(values) + 1) - 1] = text
        if values:
            rows.append([values.get(i, "") for i in range(max(values) + 1)])
        if len(rows) > MAX_TABLE_ROWS:
            break
    return rows


def _read_member(archive, name):
    """One file from a zip, refusing anything that unpacks to more than the size limit."""
    info = archive.getinfo(name)
    if info.file_size > MAX_UNPACKED:
        raise ValueError(f"{name} is too large to read")
    return archive.read(info)


def _describe_zip(content, max_rows):
    """What a zip holds, and a summary of each data file inside it. Nothing is unpacked to disk."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        return {"unreadable": "The zip file is damaged. The researcher must ask the author for it again."}
    members = [i for i in archive.infolist() if not i.is_dir()]
    listing = [{"name": i.filename, "size": i.file_size} for i in members[:100]]
    inside = {}
    for info in members:
        extension = Path(info.filename).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS or extension == ".zip" or len(inside) >= MAX_ZIP_FILES:
            continue
        try:
            inside[info.filename] = _describe_bytes(info.filename, _read_member(archive, info.filename), max_rows)
        except (ValueError, csv.Error) as error:
            inside[info.filename] = {"unreadable": str(error)}
    return {"files_in_zip": listing, "file_count": len(members), "read": inside}


def _looks_like_table(text):
    """A .txt file can hold a tab or comma separated table; anything else is read as text."""
    lines = [line for line in text.splitlines()[:20] if line.strip()]
    for sep in ("\t", ",", ";"):
        counts = {line.count(sep) for line in lines}
        if len(lines) > 1 and len(counts) == 1 and counts.pop() > 0:
            return True
    return False
