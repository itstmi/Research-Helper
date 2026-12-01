import re
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

OPENALEX_URL = "https://api.openalex.org"
EUROPE_PMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PMC_OAI_URL = "https://www.ncbi.nlm.nih.gov/pmc/oai/oai.cgi"
CROSSREF_URL = "https://api.crossref.org"
UNPAYWALL_URL = "https://api.unpaywall.org/v2"
CORE_URL = "https://api.core.ac.uk/v3"
EUTILS_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
DATACITE_URL = "https://api.datacite.org"

# Where research data is published. A link to one of these in a paper points at the data itself.
DATA_HOSTS = {
    "zenodo.org": "Zenodo", "datadryad.org": "Dryad", "figshare.com": "Figshare", "osf.io": "OSF",
    "dataverse.harvard.edu": "Harvard Dataverse", "data.mendeley.com": "Mendeley Data", "github.com": "GitHub",
    "icpsr.umich.edu": "ICPSR", "openicpsr.org": "openICPSR", "ukdataservice.ac.uk": "UK Data Service",
    "pangaea.de": "PANGAEA", "kaggle.com": "Kaggle", "data.world": "data.world", "physionet.org": "PhysioNet",
    "ncbi.nlm.nih.gov/geo": "GEO", "ebi.ac.uk/ena": "ENA", "openneuro.org": "OpenNeuro", "dataverse.nl": "DataverseNL",
}
DATA_DOI_PREFIXES = {
    "10.5281": "Zenodo", "10.5061": "Dryad", "10.6084": "Figshare", "10.17605": "OSF", "10.7910": "Harvard Dataverse",
    "10.17632": "Mendeley Data", "10.3886": "ICPSR", "10.5255": "UK Data Service", "10.1594": "PANGAEA",
    "10.13026": "PhysioNet", "10.18112": "OpenNeuro",
}
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_DOI_IN_TEXT_RE = re.compile(r"\b(10\.\d{4,9}/[^\s<>\"')\]]+)", re.IGNORECASE)
_IN_PAPER_RE = re.compile(r"\b(?:(?:in|within)\s+(?:this|the)\s+(?:published\s+)?(?:article|paper|manuscript)"
                          r"|(?:supplementary|supporting)\s+(?:information|materials?|files?|data|tables?))", re.IGNORECASE)
TIMEOUT = httpx.Timeout(60.0, connect=15.0)
# A paper read while a source was failing is read again after this long, so a passing outage never decides it.
RETRY_AFTER_SECONDS = 3600

UPON_REQUEST_PATTERNS = [
    r"(?:available|provided|obtained|shared|accessible)\s+(?:from\s+[^.]{0,120}?\s+)?(?:up)?on\s+(?:reasonable\s+)?request",
    r"(?:up)?on\s+(?:reasonable\s+)?request\s+(?:from|to)\s+the\s+(?:corresponding\s+)?authors?",
    r"(?:contact|request\s+from)\s+the\s+corresponding\s+author",
    r"available\s+from\s+the\s+(?:corresponding\s+)?authors?",
]
_UPON_REQUEST_RE = re.compile("|".join(UPON_REQUEST_PATTERNS), re.IGNORECASE)
# Inside a data statement any wording of "on request" is enough ("made available to interested researchers upon request").
_ON_REQUEST_RE = re.compile(r"\b(?:up)?on\s+(?:a\s+)?(?:reasonable\s+|justified\s+|written\s+)?request|\brequests?\s+(?:to|from)\s+the\s+"
                            r"(?:corresponding\s+)?authors?|contact(?:ing)?\s+the\s+(?:corresponding\s+)?authors?", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def failure(error):
    """Short reason for the paper's record: the status code when there is one."""
    response = getattr(error, "response", None)
    if response is not None:
        return f"{type(error).__name__} {response.status_code}"
    return type(error).__name__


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

    def author_works(self, author_id, exclude_doi, limit=5):
        short = author_id.rstrip("/").rsplit("/", 1)[-1]
        data = self._get("/works", {
            "filter": f"authorships.author.id:{short},is_oa:true,has_doi:true",
            "sort": "publication_date:desc", "per_page": limit + 1, "select": "doi,title,publication_year",
        })
        works = [{"doi": normalise_doi(w["doi"]), "title": w.get("title"), "year": w.get("publication_year")}
                 for w in data.get("results", []) if w.get("doi")]
        return [w for w in works if w["doi"] != normalise_doi(exclude_doi)][:limit]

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
                "openalex_id": (a.get("author") or {}).get("id"),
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


_HEADING = (r"(?:data\s+availability(?:\s+statement)?|availability\s+of\s+data(?:\s+and\s+materials?)?"
            r"|data\s+sharing(?:\s+statement)?|data\s+access(?:ibility)?\s+statement)")
# A heading counts when a colon follows it, or when it starts a line (a section title in a PDF).
_STATEMENT_RE = re.compile(rf"(?:({_HEADING})\s*:|^[ \t]*(?:\d+(?:\.\d+)*\.?\s*)?({_HEADING})[ \t]*\.?[ \t]*$|^[ \t]*({_HEADING})[ \t]*\.?[ \t]+(?=[A-Z]))",
                           re.IGNORECASE | re.MULTILINE)
_STATEMENT_END_RE = re.compile(
    r"\n\s*\n|\b(?:acknowledg|funding|conflicts?\s+of|competing\s+interests|author\s+contributions|references\b|"
    r"ethics|institutional\s+review|abbreviations|declarations?\b|consent\s+for|disclosure|keywords|orcid\b|"
    r"supplementary\s+materials?\s*:|appendix)", re.IGNORECASE)
_NEGATION_RE = re.compile(r"\b(?:not|no|never|cannot|can't|won't|unavailable)\b", re.IGNORECASE)
_CODE_ONLY_RE = re.compile(r"\b(?:code|software|scripts?|syntax|programs?|questionnaires?|materials?|protocols?)\b", re.IGNORECASE)
_DATA_WORD_RE = re.compile(r"\b(data|dataset|datasets|data\s*sets|raw\s+files?|materials?)\b", re.IGNORECASE)


def find_data_statement(text):
    """The data availability statement in plain text (PDFs, repository text), if the paper has one."""
    text = text or ""
    for match in _STATEMENT_RE.finditer(text):
        heading = next(g for g in match.groups() if g)
        rest = text[match.end():match.end() + 700]
        stop = _STATEMENT_END_RE.search(rest)
        body = " ".join((rest[:stop.start()] if stop and stop.start() >= 3 else rest[:500]).split())
        if len(body) >= 3:
            return f"{' '.join(heading.split())}: {body}"
    return None


def parse_tei(xml_text):
    """Plain text of a TEI XML file (OpenAlex's parsed copy of a PDF)."""
    root = ET.fromstring(xml_text)
    return "\n".join(" ".join("".join(node.itertext()).split()) for node in root.iter()
                     if isinstance(node.tag, str) and node.tag.split("}")[-1] in ("titleStmt", "author", "p", "head", "note", "email"))


def _clauses(text):
    """Sentences and clauses. A full stop inside a number, DOI or web address does not split."""
    return [c for c in re.split(r"(?<![0-9/])[.;](?=\s|[A-Z]|$)|\n", text or "") if c.strip()]


def data_host(url):
    """The repository a URL belongs to, matched on the real host name (zenodo.org.evil.example is not Zenodo)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        return None
    for entry, name in DATA_HOSTS.items():
        domain, _, path = entry.partition("/")
        if (host == domain or host.endswith("." + domain)) and parts.path.lower().startswith("/" + path if path else ""):
            return name
    return None


def safe_link(url):
    """Only http(s) links ever reach the researcher's page."""
    return url if isinstance(url, str) and url.lower().startswith(("https://", "http://")) else None


def data_links_in(statement, article_doi):
    """Links to published data written in a data availability statement: repository addresses and
    dataset DOIs, plus the article itself when the statement says the data are in it or its supplement."""
    links, seen = [], set()

    def add(url, label, source):
        key = url.rstrip("./").lower()
        if key not in seen:
            seen.add(key)
            links.append({"url": url.rstrip(".,;"), "label": label, "source": source})

    text = statement or ""
    for raw in _URL_RE.findall(text):
        url = raw.rstrip(".,;")
        name = data_host(url)
        if name:
            add(url, name, "data statement")
    for raw in _DOI_IN_TEXT_RE.findall(text):
        doi = raw.rstrip(".,;").lower()
        name = DATA_DOI_PREFIXES.get(doi.split("/", 1)[0])
        if name and doi != normalise_doi(article_doi):
            add(f"https://doi.org/{doi}", name, "data statement")
    if any(_IN_PAPER_RE.search(c) and _DATA_WORD_RE.search(c) and not _NEGATION_RE.search(c) for c in _clauses(text)):
        add(f"https://doi.org/{normalise_doi(article_doi)}", "In the paper or its supplementary files", "data statement")
    return links


class DataCite:
    """Datasets registered with a DOI that name the article as related (Zenodo, Dryad, Figshare and more)."""

    def __init__(self, client=None):
        self.client = client or httpx.Client(timeout=TIMEOUT)

    def datasets_for(self, doi):
        doi = normalise_doi(doi)
        response = self.client.get(f"{DATACITE_URL}/dois", params={
            "query": f'relatedIdentifiers.relatedIdentifier:"{doi}"', "resource-type-id": "dataset", "page[size]": 10})
        response.raise_for_status()
        found = []
        for item in response.json().get("data") or []:
            attrs = item.get("attributes") or {}
            related = {normalise_doi(r.get("relatedIdentifier") or "") for r in attrs.get("relatedIdentifiers") or []}
            if doi not in related:
                continue
            title = ((attrs.get("titles") or [{}])[0]).get("title") or "Dataset"
            found.append({"url": f"https://doi.org/{attrs.get('doi') or item.get('id')}",
                          "label": f"{attrs.get('publisher') or 'Dataset'}: {title}"[:160], "source": "DataCite"})
        return found


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href.lower().startswith("mailto:"):
                self.parts.append(" " + href[7:].split("?")[0] + " ")
        if tag in ("p", "br", "li", "div", "tr", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_text(data):
    """Visible text of a web page, with mailto addresses kept."""
    parser = _TextOnly()
    parser.feed(data.decode("utf-8", "replace"))
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


class WebSearch:
    """Google Search through Gemini (grounding). Returns only the pages Google found; the agents never
    trust an address from the model's answer, they must read it on the page itself."""

    def __init__(self, api_key, model):
        self.api_key, self.model = api_key, model

    async def search(self, query):
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key)
        response = await client.aio.models.generate_content(
            model=self.model,
            contents=f"Find web pages for: {query}. List the pages that answer it.",
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]),
        )
        pages = []
        for candidate in response.candidates or []:
            meta = candidate.grounding_metadata
            for chunk in (meta.grounding_chunks if meta and meta.grounding_chunks else []):
                if chunk.web and chunk.web.uri:
                    pages.append({"url": chunk.web.uri, "title": chunk.web.title or ""})
        return pages


# "Not publicly available, but available on request" is the most common offer of all, so a "not" only counts
# in its own part of the sentence: the parts are split at these words.
_CONTRAST_RE = re.compile(r"\b(?:but|however|although|though|whereas)\b", re.IGNORECASE)


def _part_around(sentence, start, end):
    """The part of a sentence, between contrast words, that holds the span start:end."""
    before = [m.end() for m in _CONTRAST_RE.finditer(sentence, 0, start)]
    after = _CONTRAST_RE.search(sentence, end)
    return sentence[before[-1] if before else 0:after.start() if after else len(sentence)]


def _only_code(part):
    """The offer is about code, software or a questionnaire, not about data."""
    return bool(_CODE_ONLY_RE.search(part)) and not _DATA_WORD_RE.search(part)


def find_upon_request(text, in_data_statement=False):
    """A sentence offering data on request. Offers of other things (code, coefficients) do not count,
    unless the text is the paper's data availability statement, where every offer is about data."""
    if in_data_statement:
        # Each clause on its own: "The code is available on request; the data are not shared" is not an offer of data.
        for clause in _clauses(text):
            for match in _ON_REQUEST_RE.finditer(clause):
                part = _part_around(clause, match.start(), match.end())
                if not _NEGATION_RE.search(part) and not _only_code(part):
                    return " ".join(text.split())
        return None
    for match in _UPON_REQUEST_RE.finditer(text or ""):
        start = max(0, match.start() - 200)
        end = min(len(text), match.end() + 100)
        # The sentence that holds the match must talk about data.
        sentence_start = max(text.rfind(".", start, match.start()), text.rfind("\n", start, match.start())) + 1
        sentence_end = min([i for i in (text.find(".", match.end()), text.find("\n", match.end())) if i != -1] or [end])
        sentence = text[sentence_start:sentence_end]
        part = _part_around(sentence, match.start() - sentence_start, match.end() - sentence_start)
        if _DATA_WORD_RE.search(sentence) and not _NEGATION_RE.search(part) and not _only_code(part):
            return " ".join(text[start:end].split())
    return None


def email_in_source(email, source_text):
    """True only if the exact address is written in the source text."""
    if not email or not source_text:
        return False
    found = {e.lower().rstrip(".") for e in _EMAIL_RE.findall(source_text)}
    return email.lower() in found


class Crossref:
    """Backup for paper details when OpenAlex has no record. Never gives emails or full text."""

    def __init__(self, mailto, client=None):
        self.mailto = mailto
        self.client = client or httpx.Client(timeout=TIMEOUT)

    def get_work(self, doi):
        path = f"/works/{normalise_doi(doi)}"
        params = {"mailto": self.mailto} if self.mailto else {}
        response = self.client.get(f"{CROSSREF_URL}{path}", params=params)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        item = response.json().get("message") or {}
        year = ((item.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        authors = []
        for a in item.get("author") or []:
            name = " ".join(p for p in (a.get("given"), a.get("family")) if p) or a.get("name")
            authors.append({"openalex_id": None, "name": name, "orcid": a.get("ORCID"), "position": a.get("sequence"),
                            "is_corresponding": False,
                            "institutions": [x.get("name") for x in a.get("affiliation") or [] if x.get("name")]})
        return {"openalex_id": None, "doi": normalise_doi(doi), "title": (item.get("title") or [None])[0],
                "year": year, "pmcid": None, "journal": (item.get("container-title") or [None])[0],
                "is_oa": None, "oa_url": None, "authors": authors, "source_url": f"{CROSSREF_URL}{path}"}


class Unpaywall:
    """Legal free copies of a paper, from publishers and repositories, in every field."""

    def __init__(self, email, client=None):
        self.email = email
        self.client = client or httpx.Client(timeout=TIMEOUT)

    def pdf_links(self, doi):
        response = self.client.get(f"{UNPAYWALL_URL}/{normalise_doi(doi)}", params={"email": self.email})
        if response.status_code == 404:
            return []
        response.raise_for_status()
        data = response.json()
        locations = [data.get("best_oa_location")] + list(data.get("oa_locations") or [])
        links = []
        for loc in locations:
            if loc and loc.get("url_for_pdf") and loc["url_for_pdf"] not in links:
                links.append(loc["url_for_pdf"])
        return links


class Core:
    """Full text harvested from university and subject repositories, in every field."""

    def __init__(self, api_key=None, client=None):
        self.client = client or httpx.Client(timeout=TIMEOUT)
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def full_text(self, doi):
        doi = normalise_doi(doi)
        # CORE answers /search/works with a redirect to the address with a trailing slash.
        response = self.client.get(f"{CORE_URL}/search/works/", headers=self.headers,
                                   params={"q": f'doi:"{doi}"', "limit": 5}, follow_redirects=True)
        if response.status_code in (404, 429):
            return None
        response.raise_for_status()
        for work in response.json().get("results") or []:
            if normalise_doi(work.get("doi") or "") == doi and (work.get("fullText") or "").strip():
                url = (work.get("links") or [{}])[0].get("url") if work.get("links") else None
                return {"text": work["fullText"], "url": url or f"https://core.ac.uk/works/{work.get('id')}"}
        return None


    def discover(self, doi):
        """CORE's own lookup of a full text link for a DOI, searching CORE and outside sources."""
        response = self.client.post(f"{CORE_URL}/discover", headers=self.headers, json={"doi": normalise_doi(doi)},
                                    follow_redirects=True)
        if response.status_code in (404, 429):
            return None
        response.raise_for_status()
        return (response.json() or {}).get("fullTextLink") or None


class PubMed:
    """PubMed records often keep author emails in the affiliation, even for paywalled papers."""

    def __init__(self, email, client=None):
        self.client = client or httpx.Client(timeout=TIMEOUT)
        self.params = {"tool": "research_helper", "email": email} if email else {}

    def affiliations(self, doi):
        found = self.client.get(f"{EUTILS_URL}/esearch.fcgi", params=self.params | {
            "db": "pubmed", "term": f"{normalise_doi(doi)}[doi]", "retmode": "json"})
        found.raise_for_status()
        ids = (found.json().get("esearchresult") or {}).get("idlist") or []
        if len(ids) != 1:
            return None
        record = self.client.get(f"{EUTILS_URL}/efetch.fcgi", params=self.params | {
            "db": "pubmed", "id": ids[0], "retmode": "xml"})
        record.raise_for_status()
        root = ET.fromstring(record.text)
        lines = []
        for author in root.iter("Author"):
            name = " ".join(_text(n) for n in (author.find("ForeName"), author.find("LastName")) if n is not None)
            for aff in author.iter("Affiliation"):
                lines.append(f"{name}: {_text(aff)}")
        return {"text": "\n".join(lines), "url": f"https://pubmed.ncbi.nlm.nih.gov/{ids[0]}/"}


class LivePapers:
    """Builds one common paper record from every source we have, so the agents see the same shape
    whatever the field. Each text keeps the address it came from, so a saved email can be traced."""

    def __init__(self, openalex, europe_pmc=None, crossref=None, unpaywall=None, core=None, pubmed=None,
                 datacite=None, download=None, pdf_text=None):
        self.openalex = openalex
        self.europe_pmc = europe_pmc or EuropePMC()
        self.crossref = crossref
        self.unpaywall = unpaywall
        self.core = core
        self.pubmed = pubmed
        self.datacite = datacite
        if download is None or pdf_text is None:
            from research_helper import fetch
            download, pdf_text = download or fetch.download, pdf_text or fetch.pdf_text
        self.download, self.pdf_text = download, pdf_text
        self.cache = {}

    def __call__(self, doi):
        doi = normalise_doi(doi)
        paper, expires = self.cache.get(doi, (None, 0))
        if paper is None or (expires is not None and expires < time.monotonic()):
            paper = self._load(doi)
            if paper is None:
                return None  # Not cached, so a passing network error is retried next time.
            # Kept for good when every source answered; read again later when one of them failed.
            self.cache[doi] = (paper, time.monotonic() + RETRY_AFTER_SECONDS if paper["source_errors"] else None)
        return paper

    def _metadata(self, doi, tried):
        try:
            return self.openalex.get_work(doi)
        except httpx.HTTPError as error:
            tried.append({"source": "OpenAlex", "result": failure(error)})
        if self.crossref:
            try:
                work = self.crossref.get_work(doi)
                if work:
                    return work
                tried.append({"source": "Crossref", "result": "no record"})
            except httpx.HTTPError as error:
                tried.append({"source": "Crossref", "result": failure(error)})
        return None

    def _load(self, doi):
        tried = []
        work = self._metadata(doi, tried)
        if work is None:
            return None
        paper = {
            "title": work["title"], "journal": work["journal"], "year": work["year"],
            "authors": [{"name": a["name"], "corresponding": a["is_corresponding"], "orcid": a.get("orcid"),
                         "openalex_id": a.get("openalex_id"), "institutions": a.get("institutions") or []}
                        for a in work["authors"]],
            "reported": {}, "source_url": work["source_url"], "text": work["title"] or "", "statement": None,
            "full_text_found": False, "full_text_source": None, "is_oa": work.get("is_oa"),
            "sources": [], "tried": tried,
            # A source that failed (not one that simply had nothing), so the record may be missing a part.
            "source_errors": any(t["source"] == "OpenAlex" for t in tried),
        }
        self._from_pmc(doi, work, paper)
        if not paper["full_text_found"] and self.core:
            self._from_core(doi, paper)
        if not paper["full_text_found"] and (self.unpaywall or self.core):
            self._from_pdf(doi, work, paper)
        if not paper["full_text_found"] and work.get("openalex_id"):
            self._from_openalex_copy(work, paper)
        if self.pubmed:
            try:
                found = self.pubmed.affiliations(doi)
            except (httpx.HTTPError, ET.ParseError, ValueError) as error:
                found = None
                tried.append({"source": "PubMed", "result": failure(error)})
            if found and found["text"]:
                paper["sources"].append({"name": "PubMed", "url": found["url"], "text": found["text"]})
                tried.append({"source": "PubMed", "result": "author affiliations"})
        if paper["full_text_found"]:
            paper["statement"] = paper["statement"] or find_data_statement(paper["text"]) or find_upon_request(paper["text"])
        paper["data_links"] = data_links_in(paper["statement"], doi)
        if self.datacite:
            try:
                paper["data_links"] += [d for d in self.datacite.datasets_for(doi)
                                        if d["url"].lower() not in {x["url"].lower() for x in paper["data_links"]}]
            except (httpx.HTTPError, ValueError) as error:
                tried.append({"source": "DataCite", "result": failure(error)})
                paper["source_errors"] = True
        # A link the researcher can open: the free copy we read, or the paper's own page.
        readable = paper["full_text_found"] and paper["full_text_source"] != "OpenAlex copy"
        paper["fulltext_url"] = safe_link(paper["source_url"] if readable else work.get("oa_url")) or f"https://doi.org/{doi}"
        paper["fulltext_is_free"] = bool(readable or work.get("oa_url"))
        return paper

    def author_works(self, author_id, exclude_doi):
        """The author's newest open access papers, where a newer email may be printed."""
        return self.openalex.author_works(author_id, exclude_doi)

    def _use(self, paper, name, url, text, statement=None):
        paper["sources"].insert(0, {"name": name, "url": url, "text": text})
        paper.update(text=text, source_url=url, full_text_found=True, full_text_source=name, statement=statement)
        paper["tried"].append({"source": name, "result": "full text"})

    def _from_pmc(self, doi, work, paper):
        try:
            pmcid = work["pmcid"] or self.europe_pmc.find_pmcid(doi)
            xml = self.europe_pmc.full_text_xml(pmcid) if pmcid else None
        except httpx.HTTPError as error:
            paper["tried"].append({"source": "Europe PMC", "result": failure(error)})
            paper["source_errors"] = True
            return
        if not xml:
            paper["tried"].append({"source": "Europe PMC", "result": "no full text"})
            return
        try:
            parsed = parse_jats(xml)
        except ET.ParseError:
            paper["tried"].append({"source": "Europe PMC", "result": "unreadable XML"})
            return
        url = f"https://europepmc.org/article/PMC/{pmcid.upper().removeprefix('PMC')}"
        self._use(paper, "Europe PMC", url, parsed["full_text"], " ".join(parsed["data_statements"]) or None)

    def _from_openalex_copy(self, work, paper):
        """OpenAlex keeps its own copy of many open access papers, also when the publisher blocks downloads.
        Each download is paid from the daily OpenAlex budget, so it is the last place we look."""
        from research_helper.fetch import FetchError
        work_id = work["openalex_id"].rstrip("/").rsplit("/", 1)[-1]
        url = f"https://content.openalex.org/works/{work_id}.grobid-xml"
        try:
            _, _, data = self.download(f"{url}?api_key={self.openalex.api_key}")
            text = parse_tei(data.decode("utf-8", "replace"))
        except (FetchError, ET.ParseError) as error:
            # The address with the key is never written anywhere; only the reason is kept.
            paper["tried"].append({"source": "OpenAlex copy", "result": str(error) or type(error).__name__})
            return
        if len(text.strip()) > 500:
            self._use(paper, "OpenAlex copy", url, text)
        else:
            paper["tried"].append({"source": "OpenAlex copy", "result": "no readable text"})

    def _from_core(self, doi, paper):
        try:
            found = self.core.full_text(doi)
        except (httpx.HTTPError, ValueError) as error:
            paper["tried"].append({"source": "CORE", "result": failure(error)})
            paper["source_errors"] = True
            return
        if not found:
            paper["tried"].append({"source": "CORE", "result": "no full text"})
            return
        self._use(paper, "CORE", found["url"], found["text"])

    def _from_pdf(self, doi, work, paper):
        from research_helper.fetch import FetchError
        links = []
        if self.unpaywall:
            try:
                links = self.unpaywall.pdf_links(doi)
            except (httpx.HTTPError, ValueError) as error:
                paper["tried"].append({"source": "Unpaywall", "result": failure(error)})
                paper["source_errors"] = True
        if work.get("oa_url") and work["oa_url"].lower().endswith(".pdf") and work["oa_url"] not in links:
            links.append(work["oa_url"])
        if self.core:
            try:
                found = self.core.discover(doi)
            except (httpx.HTTPError, ValueError):
                found = None
            if found and found not in links:
                links.append(found)
        if not links:
            paper["tried"].append({"source": "Free PDF", "result": "no free copy found"})
            return
        for link in links[:3]:
            try:
                final_url, _, data = self.download(link)
                text = self.pdf_text(data)
            except FetchError as error:
                paper["tried"].append({"source": "Free PDF", "result": str(error)})
                continue
            if len(text.strip()) > 500:
                self._use(paper, "Open access PDF", final_url, text)
                return
            paper["tried"].append({"source": "Free PDF", "result": "PDF had no readable text"})
