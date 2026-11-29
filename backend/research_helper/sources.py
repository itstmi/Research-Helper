import re
import xml.etree.ElementTree as ET

import httpx

OPENALEX_URL = "https://api.openalex.org"
EUROPE_PMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PMC_OAI_URL = "https://www.ncbi.nlm.nih.gov/pmc/oai/oai.cgi"
TIMEOUT = httpx.Timeout(60.0, connect=15.0)

UPON_REQUEST_PATTERNS = [
    r"(?:available|provided|obtained|shared|accessible)\s+(?:from\s+[^.]{0,120}?\s+)?(?:up)?on\s+(?:reasonable\s+)?request",
    r"(?:up)?on\s+(?:reasonable\s+)?request\s+(?:from|to)\s+the\s+(?:corresponding\s+)?authors?",
    r"(?:contact|request\s+from)\s+the\s+corresponding\s+author",
    r"available\s+from\s+the\s+(?:corresponding\s+)?authors?",
]
_UPON_REQUEST_RE = re.compile("|".join(UPON_REQUEST_PATTERNS), re.IGNORECASE)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def normalise_doi(doi):
    doi = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
    return doi


class OpenAlex:
    def __init__(self, api_key, client=None):
        if not api_key:
            raise ValueError("OpenAlex needs an API key")
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=TIMEOUT)

    def _get(self, path, params=None):
        params = dict(params or {}, api_key=self.api_key)
        response = self.client.get(f"{OPENALEX_URL}{path}", params=params)
        response.raise_for_status()
        return response.json()

    # Single lookups by DOI are free on OpenAlex.
    def get_work(self, doi):
        path = f"/works/doi:{normalise_doi(doi)}"
        summary = summarise_work(self._get(path))
        # Evidence for the event log; never includes the API key.
        summary["source_url"] = f"{OPENALEX_URL}{path}"
        return summary

    def search_works(self, topic, limit=25, page=1):
        """Articles that match a topic, with abstracts so an agent can judge relevance."""
        path = "/works"
        params = {
            "search": topic,
            "filter": "type:article,has_doi:true",
            "per_page": min(limit, 100),
            "page": page,
            "select": "id,doi,title,publication_year,ids,authorships,primary_location,open_access,abstract_inverted_index",
        }
        data = self._get(path, params)
        works = []
        for raw in data.get("results", []):
            work = summarise_work(raw)
            work["abstract"] = rebuild_abstract(raw.get("abstract_inverted_index"))
            works.append(work)
        return {"count": (data.get("meta") or {}).get("count"), "works": works,
                "source_url": str(httpx.URL(f"{OPENALEX_URL}{path}", params=params))}


def rebuild_abstract(inverted):
    """OpenAlex stores abstracts as word -> positions."""
    if not inverted:
        return ""
    words = sorted((pos, word) for word, positions in inverted.items() for pos in positions)
    return " ".join(word for _, word in words)


def summarise_work(work):
    ids = work.get("ids") or {}
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    pmcid = ids.get("pmcid")
    if pmcid:
        pmcid = pmcid.rstrip("/").rsplit("/", 1)[-1]
        if not pmcid.upper().startswith("PMC"):
            pmcid = f"PMC{pmcid}"
    return {
        "openalex_id": work.get("id"),
        "doi": normalise_doi(work["doi"]) if work.get("doi") else None,
        "title": work.get("title"),
        "year": work.get("publication_year"),
        "pmcid": pmcid,
        "journal": source.get("display_name"),
        "is_oa": (work.get("open_access") or {}).get("is_oa"),
        "oa_url": (work.get("open_access") or {}).get("oa_url"),
        "authors": [
            {
                "name": (a.get("author") or {}).get("display_name"),
                "orcid": (a.get("author") or {}).get("orcid"),
                "position": a.get("author_position"),
                "is_corresponding": a.get("is_corresponding", False),
                "institutions": [i.get("display_name") for i in a.get("institutions") or []],
            }
            for a in work.get("authorships") or []
        ],
    }


class EuropePMC:
    def __init__(self, client=None):
        self.client = client or httpx.Client(timeout=TIMEOUT)

    def find_pmcid(self, doi):
        response = self.client.get(f"{EUROPE_PMC_URL}/search", params={
            "query": f'DOI:"{normalise_doi(doi)}"',
            "format": "json",
            "resultType": "lite",
        })
        response.raise_for_status()
        results = response.json().get("resultList", {}).get("result", [])
        for result in results:
            if result.get("pmcid"):
                return result["pmcid"]
        return None

    def full_text_xml(self, pmcid, attempts=2):
        for attempt in range(attempts):
            try:
                response = self.client.get(f"{EUROPE_PMC_URL}/{pmcid}/fullTextXML")
            except httpx.TimeoutException:
                if attempt == attempts - 1:
                    break
                continue
            if response.status_code == 404:
                break
            response.raise_for_status()
            return response.text
        return pmc_oai_full_text(pmcid, self.client)


def pmc_oai_full_text(pmcid, client):
    """Fallback to NCBI's PMC OAI-PMH service. The old base URL redirects to the current one."""
    digits = pmcid.upper().removeprefix("PMC")
    response = client.get(PMC_OAI_URL, follow_redirects=True, params={
        "verb": "GetRecord",
        "metadataPrefix": "pmc",
        "identifier": f"oai:pubmedcentral.nih.gov:{digits}",
    })
    if response.status_code != 200 or "<article" not in response.text:
        return None
    return response.text


def _text(element):
    return " ".join("".join(element.itertext()).split())


def parse_jats(xml_text):
    root = ET.fromstring(xml_text)
    # OAI responses wrap JATS in namespaces; drop them so tag lookups work the same way.
    for node in root.iter():
        if isinstance(node.tag, str) and "}" in node.tag:
            node.tag = node.tag.split("}", 1)[1]
        for key in list(node.attrib):
            if "}" in key:
                node.attrib[key.split("}", 1)[1]] = node.attrib.pop(key)

    statements = []
    for node in root.iter():
        tag = node.tag
        title = node.find("title")
        heading = _text(title).lower() if title is not None else ""
        if tag == "sec" and ("availability" in heading or "data sharing" in heading):
            statements.append(_text(node))
        elif tag == "notes" and node.get("notes-type", "").startswith("data"):
            statements.append(_text(node))
        elif tag == "custom-meta" and "availability" in _text(node).lower():
            statements.append(_text(node))

    corresponding = []
    for corresp in root.iter("corresp"):
        for email in corresp.iter("email"):
            corresponding.append(_text(email))
    for contrib in root.iter("contrib"):
        if contrib.get("corresp") == "yes":
            for email in contrib.iter("email"):
                corresponding.append(_text(email))

    authors = []
    for contrib in root.iter("contrib"):
        if contrib.get("contrib-type") != "author":
            continue
        surname = contrib.find(".//surname")
        given = contrib.find(".//given-names")
        name = " ".join(_text(p) for p in (given, surname) if p is not None)
        emails = [_text(e) for e in contrib.iter("email")]
        authors.append({"name": name, "emails": emails, "corresponding": contrib.get("corresp") == "yes"})

    return {
        "data_statements": statements,
        "corresponding_emails": sorted({e.lower() for e in corresponding}),
        "authors": authors,
        "full_text": _text(root),
    }


def find_upon_request(text):
    match = _UPON_REQUEST_RE.search(text or "")
    if not match:
        return None
    start = max(0, match.start() - 200)
    end = min(len(text), match.end() + 100)
    return text[start:end].strip()


def email_in_source(email, source_text):
    """True only if the exact address is written in the source text."""
    if not email or not source_text:
        return False
    found = {e.lower().rstrip(".") for e in _EMAIL_RE.findall(source_text)}
    return email.lower() in found


class LivePapers:
    """Paper text and metadata for live reviews, cached so the agents can read a paper many times."""

    def __init__(self, openalex, europe_pmc=None):
        self.openalex = openalex
        self.europe_pmc = europe_pmc or EuropePMC()
        self.cache = {}

    def __call__(self, doi):
        doi = normalise_doi(doi)
        if doi not in self.cache:
            paper = self._load(doi)
            if paper is None:
                return None  # Not cached, so a passing network error is retried next time.
            self.cache[doi] = paper
        return self.cache[doi]

    def _load(self, doi):
        try:
            work = self.openalex.get_work(doi)
        except httpx.HTTPError:
            return None
        paper = {
            "title": work["title"], "journal": work["journal"], "year": work["year"],
            "authors": [{"name": a["name"], "corresponding": a["is_corresponding"]} for a in work["authors"]],
            "reported": {}, "source_url": work["source_url"], "text": work["title"] or "", "statement": None,
            "full_text_found": False,
        }
        try:
            pmcid = work["pmcid"] or self.europe_pmc.find_pmcid(doi)
            xml = self.europe_pmc.full_text_xml(pmcid) if pmcid else None
        except httpx.HTTPError:
            xml = None
        try:
            parsed = parse_jats(xml) if xml else None
        except ET.ParseError:
            parsed = None
        if parsed:
            paper["text"] = parsed["full_text"]
            paper["statement"] = " ".join(parsed["data_statements"]) or find_upon_request(parsed["full_text"])
            paper["source_url"] = f"https://europepmc.org/article/PMC/{pmcid.removeprefix('PMC')}"
            paper["full_text_found"] = True
        return paper
