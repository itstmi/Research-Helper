import csv
import hashlib
import io
import json
import secrets
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ALLOWED_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".sav", ".dta", ".json", ".zip", ".pdf", ".docx",
                      ".sas7bdat", ".xpt"}
MAX_BYTES = 25 * 1024 * 1024
# What a researcher may attach to their own reply: a signed agreement or their protocol.
RESEARCHER_EXTENSIONS = {".pdf", ".docx", ".doc", ".odt", ".txt", ".png", ".jpg", ".jpeg"}
RESEARCHER_MAX_BYTES = 10 * 1024 * 1024
TEXT_EXTENSIONS = {".txt", ".md"}
# Accepted from authors, but there is no reader for them here without adding a package.
UNREADABLE = {".xls": "Old Excel (.xls)", ".sav": "SPSS (.sav)", ".dta": "Stata (.dta)", ".pdf": "PDF",
              ".sas7bdat": "SAS (.sas7bdat)", ".xpt": "SAS transport (.xpt)"}
# The first bytes a file of each type starts with. A file whose content does not match its name is refused,
# so a program cannot come in named data.csv. Office files with a password are stored as OLE, not as a zip.
ZIP = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
OLE = (b"\xd0\xcf\x11\xe0",)
STARTS = {
    ".xlsx": ZIP + OLE, ".docx": ZIP + OLE, ".zip": ZIP, ".odt": ZIP, ".doc": OLE,
    ".sav": (b"$FL2", b"$FL3"), ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".xpt": (b"HEADER RECORD", b"**COMPRESSED**"),
}
PLAIN_TEXT = {".csv", ".tsv", ".txt", ".json", ".md"}
# Programs for Windows, Linux and Mac. Never accepted, whatever the file is called. Real programs have zero bytes
# near the start, which a text table never has, so a CSV whose first column is called "MZ..." is not caught.
PROGRAMS = (b"MZ", b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
# Text saved by Excel as "Unicode text" is UTF-16 and full of zero bytes, but it is still text.
UTF16_MARKS = (b"\xff\xfe", b"\xfe\xff")
# Inside a zip (and inside Office files, which are zips): programs, scripts and Office files with macros are
# refused. Analysis code researchers share (.R, .do, .sas, .py) is allowed: it never runs by opening it.
RISKY_IN_ZIP = {".exe", ".dll", ".com", ".scr", ".pif", ".cpl", ".msi", ".msp", ".mst", ".bat", ".cmd", ".ps1",
                ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".jar", ".lnk", ".url", ".scf",
                ".reg", ".iqy", ".gadget", ".appx", ".msix", ".apk", ".sh", ".app", ".xlsm", ".xltm", ".xlam",
                ".docm", ".dotm", ".pptm", ".potm", ".ppsm", ".sldm"}
# Other archives cannot be looked inside here, so they are not accepted inside a zip.
ARCHIVES_IN_ZIP = {".7z", ".rar", ".iso", ".cab", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".dmg", ".img", ".vhd"}
MAX_ZIP_MEMBERS = 1000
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
    problem = content_problem(extension, content)
    if problem:
        raise ValueError(problem)

    folder = Path(base_dir) / f"case_{case_id}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(8)}{extension}"
    path.write_bytes(content)

    digest = hashlib.sha256(content).hexdigest()
    file_id = db.add_file(case_id, Path(filename).name, digest, len(content), str(path), message_id=message_id,
                          origin=origin)
    return {"file_id": file_id, "sha256": digest, "size": len(content)}


def content_problem(extension, content):
    """Why a file's content does not fit its name, or None. Checked before anything is saved."""
    head = content[:16]
    if _is_program(content):
        return "Program files are not accepted"
    if extension in STARTS and not content.startswith(STARTS[extension]):
        return f"The file's content is not a {extension} file"
    if extension == ".pdf" and b"%PDF" not in content[:1024]:
        return "The file's content is not a .pdf file"
    # An .xls may be real old Excel, a newer Excel file renamed, or a web page or table that Excel saved as .xls.
    if extension == ".xls" and not (content.startswith(OLE + ZIP) or _is_text(content)):
        return "The file's content is not a .xls file"
    if extension == ".dta" and not (content.startswith(b"<stata_dta>") or (head and 102 <= head[0] <= 119)):
        return "The file's content is not a .dta file"
    if extension in PLAIN_TEXT and not _is_text(content):
        return f"The file's content is not a {extension} text file"
    if content.startswith(ZIP) and extension in {".zip", ".xlsx", ".docx", ".odt", ".xls"}:
        return _zip_problem(content)
    return None


def _is_program(content):
    return content.startswith(PROGRAMS) and b"\x00" in content[:64]


def _is_text(content):
    return content.startswith(UTF16_MARKS) or b"\x00" not in content[:65536]


def _zip_problem(content, depth=0):
    """A zip may only carry data: no programs, scripts or macro files inside, no archives that cannot be checked,
    and not thousands of files. A zip inside it is checked the same way, one level deep."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        members = [i for i in archive.infolist() if not i.is_dir()]
        if len(members) > MAX_ZIP_MEMBERS:
            return "The zip holds too many files"
        for info in members:
            # "run.bat." and "run.bat " open as run.bat on Windows.
            name = Path(info.filename.rstrip(" .")).name
            suffix = Path(name).suffix.lower()
            if suffix in RISKY_IN_ZIP:
                return f"The zip holds a file that is not data ({name})"
            if suffix in ARCHIVES_IN_ZIP:
                return f"The zip holds another archive that cannot be checked ({name})"
            if info.flag_bits & 0x1:
                continue  # password protected: only its name can be checked
            if suffix == ".zip":
                if depth >= 1:
                    return f"The zip holds zips inside zips ({name})"
                problem = _zip_problem(_read_member(archive, info.filename), depth + 1)
                if problem:
                    return problem
                continue
            with archive.open(info) as member:
                if _is_program(member.read(64)):
                    return f"The zip holds a program ({name})"
    except Exception as error:
        # A damaged or unusual zip is refused, never left to break the mailbox.
        return f"The zip file cannot be opened ({type(error).__name__})"
    return None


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
    if extension == ".xls" and content.startswith(ZIP):
        extension = ".xlsx"  # a newer Excel file saved with the old name
    elif extension == ".xls" and _is_text(content) and not content.lstrip()[:1] == b"<":
        extension = ".txt"  # a table Excel saved as text
    if extension in UNREADABLE:
        return {"unreadable": f"{UNREADABLE[extension]} files cannot be opened here. The researcher must open this "
                              "file and check it; report the check as unclear."}
    if extension == ".xlsx":
        return _describe_xlsx(content, max_rows)
    if extension == ".docx":
        return _describe_docx(content, max_rows)
    text = content.decode("utf-16" if content.startswith(UTF16_MARKS) else "utf-8-sig", errors="replace")
    if extension == ".json":
        return _describe_json(text, max_rows)
    if extension in TEXT_EXTENSIONS and not _looks_like_table(text):
        return {"text": text[:4000]}
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",\t;")
    except csv.Error:
        # A table with one column has no delimiter to find.
        dialect = csv.excel_tab if extension == ".tsv" else csv.excel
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


WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _describe_docx(content, max_rows):
    """A Word file: its tables as tables (the first row as column names), and its text when there is no table."""
    try:
        document = ET.fromstring(_read_member(zipfile.ZipFile(io.BytesIO(content)), "word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError) as error:
        return {"unreadable": f"The Word file could not be read ({error}). The researcher must open it."}
    cell_text = lambda cell: " ".join("".join(t.text or "" for t in p.iter(f"{WORD_NS}t")) for p in cell.iter(f"{WORD_NS}p")).strip()
    tables = []
    for table in document.iter(f"{WORD_NS}tbl"):
        rows = [[cell_text(c) for c in row.findall(f"{WORD_NS}tc")] for row in table.findall(f"{WORD_NS}tr")]
        if rows:
            tables.append(_summarise(rows[:MAX_TABLE_ROWS], max_rows))
    text = "\n".join("".join(t.text or "" for t in p.iter(f"{WORD_NS}t")) for p in document.iter(f"{WORD_NS}p"))
    if not tables:
        return {"text": text[:4000]}
    return tables[0] if len(tables) == 1 else {"tables": tables[:MAX_SHEETS]}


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
