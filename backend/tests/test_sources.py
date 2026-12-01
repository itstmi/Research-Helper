from research_helper.sources import (
    email_in_source,
    find_upon_request,
    normalise_doi,
    parse_jats,
    summarise_work,
)

JATS = """<?xml version="1.0"?>
<article>
  <front>
    <article-meta>
      <contrib-group>
        <contrib contrib-type="author" corresp="yes">
          <name><surname>Khan</surname><given-names>Sara</given-names></name>
          <email>S.Khan@aku.edu</email>
        </contrib>
        <contrib contrib-type="author">
          <name><surname>Ali</surname><given-names>Omar</given-names></name>
        </contrib>
      </contrib-group>
      <author-notes>
        <corresp>Correspondence to: <email>s.khan@aku.edu</email></corresp>
      </author-notes>
    </article-meta>
  </front>
  <body><sec><title>Methods</title><p>We enrolled 120 patients.</p></sec></body>
  <back>
    <sec><title>Data Availability Statement</title>
      <p>The datasets analysed during the current study are available from the corresponding author on reasonable request.</p>
    </sec>
  </back>
</article>"""


def test_parse_jats_finds_statement_and_emails():
    parsed = parse_jats(JATS)
    assert parsed["corresponding_emails"] == ["s.khan@aku.edu"]
    assert "reasonable request" in parsed["data_statements"][0]
    assert parsed["authors"][0] == {"name": "Sara Khan", "emails": ["S.Khan@aku.edu"], "corresponding": True}
    assert parsed["authors"][1]["corresponding"] is False


def test_find_upon_request_variants():
    assert find_upon_request("Data are available upon request.")
    assert find_upon_request("Raw data can be obtained from the first author on request")
    assert find_upon_request("Please contact the corresponding author for the data.")
    assert find_upon_request("All data are deposited in Dryad (doi:10.5061/dryad.x).") is None


def test_email_must_be_in_source():
    source = "Correspondence: Dr Sara Khan, s.khan@aku.edu."
    assert email_in_source("S.Khan@aku.edu", source)
    assert not email_in_source("sara.khan@aku.edu", source)
    assert not email_in_source("s.khan@aku.edu", "")


def test_normalise_doi():
    assert normalise_doi(" https://doi.org/10.1000/ABC ") == "10.1000/abc"
    assert normalise_doi("doi:10.1000/abc") == "10.1000/abc"


def test_summarise_work_handles_pmcid_url():
    work = {
        "id": "https://openalex.org/W1",
        "doi": "https://doi.org/10.1000/abc",
        "title": "A trial",
        "ids": {"pmcid": "https://www.ncbi.nlm.nih.gov/pmc/articles/123456"},
        "authorships": [{"author": {"display_name": "Sara Khan"}, "author_position": "first",
                         "is_corresponding": True, "institutions": [{"display_name": "AKU"}]}],
    }
    summary = summarise_work(work)
    assert summary["pmcid"] == "PMC123456"
    assert summary["doi"] == "10.1000/abc"
    assert summary["authors"][0]["is_corresponding"] is True


def test_parse_jats_inside_namespaced_oai_record():
    wrapped = (
        '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record><metadata>'
        + JATS.split("?>", 1)[1].replace("<article>", '<article xmlns="https://jats.nlm.nih.gov/ns/archiving/1.3/">')
        + "</metadata></record></GetRecord></OAI-PMH>"
    )
    parsed = parse_jats(wrapped)
    assert parsed["corresponding_emails"] == ["s.khan@aku.edu"]
    assert parsed["data_statements"]


class FakeOpenAlex:
    def get_work(self, doi):
        return {"title": "Zinc and pneumonia", "journal": "J Econ", "year": 2025, "pmcid": None,
                "is_oa": True, "oa_url": None, "source_url": "https://api.openalex.org/works/doi:" + doi,
                "authors": [{"name": "Bilal Ahmed", "is_corresponding": True, "orcid": None,
                             "openalex_id": "https://openalex.org/A1", "institutions": ["Uni"]}]}


class NoPMC:
    def find_pmcid(self, doi):
        return None


class FakeCore:
    def __init__(self, text):
        self.text = text

    def full_text(self, doi):
        return {"text": self.text, "url": "https://core.ac.uk/works/1"} if self.text else None

    def discover(self, doi):
        return None


class FakeUnpaywall:
    def pdf_links(self, doi):
        return ["https://repo.example.edu/paper.pdf"]


class FakePubMed:
    def affiliations(self, doi):
        return {"text": "Bilal Ahmed: Uni, Karachi. Electronic address: bilal@uni.edu.pk", "url": "https://pubmed.ncbi.nlm.nih.gov/1/"}


def test_live_papers_uses_core_then_pdf_and_keeps_every_source():
    from research_helper.sources import LivePapers
    body = "Correspondence: bilal@uni.edu.pk " + "x " * 300 + "Data are available from the corresponding author on reasonable request."
    papers = LivePapers(FakeOpenAlex(), europe_pmc=NoPMC(), core=FakeCore(body), pubmed=FakePubMed(),
                        download=lambda url: None, pdf_text=lambda data: "")
    paper = papers("10.1/econ")
    assert paper["full_text_source"] == "CORE"
    assert paper["statement"] and "reasonable request" in paper["statement"]
    assert [s["name"] for s in paper["sources"]] == ["CORE", "PubMed"]

    pdf_text = "Corresponding author bilal@uni.edu.pk " + "y " * 400
    papers = LivePapers(FakeOpenAlex(), europe_pmc=NoPMC(), core=FakeCore(None), unpaywall=FakeUnpaywall(),
                        download=lambda url: (url, "application/pdf", b"%PDF-1.7"), pdf_text=lambda data: pdf_text)
    paper = papers("10.1/econ2")
    assert paper["full_text_source"] == "Open access PDF"
    assert paper["source_url"] == "https://repo.example.edu/paper.pdf"
    assert {"source": "CORE", "result": "no full text"} in paper["tried"]

    class CoreLink(FakeCore):
        def discover(self, doi):
            return "https://core.ac.uk/download/1.pdf"

    seen = []
    papers = LivePapers(FakeOpenAlex(), europe_pmc=NoPMC(), core=CoreLink(None),
                        download=lambda url: (seen.append(url), (url, "application/pdf", b"%PDF"))[1],
                        pdf_text=lambda data: pdf_text)
    assert papers("10.1/econ3")["source_url"] == "https://core.ac.uk/download/1.pdf"
    assert seen == ["https://core.ac.uk/download/1.pdf"]


def test_private_addresses_are_never_fetched():
    from research_helper.fetch import public_host
    assert not public_host("http://127.0.0.1/admin")
    assert not public_host("http://169.254.169.254/latest")
    assert not public_host("file:///etc/passwd")
    assert not public_host("ftp://example.org/x.pdf")


def test_pdf_text_refuses_non_pdf():
    import pytest as _pytest
    from research_helper.fetch import FetchError, pdf_text
    with _pytest.raises(FetchError):
        pdf_text(b"<html>not a pdf</html>")


def test_pdf_text_keeps_pages_that_can_be_read(monkeypatch):
    import sys
    import types

    from research_helper.fetch import pdf_text

    class Page:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            if self.text is None:
                raise RuntimeError("Reached maximum number of tokens per stream.")
            return self.text

    fake = types.ModuleType("pypdf")
    fake.PdfReader = lambda stream: types.SimpleNamespace(pages=[Page("first"), Page(None), Page("third")])
    monkeypatch.setitem(sys.modules, "pypdf", fake)
    assert pdf_text(b"%PDF-1.7") == "first\nthird"


def test_data_statement_from_plain_text():
    from research_helper.sources import find_data_statement
    text = ("Results were robust.\n\nData Availability Statement: The data presented in this study are available on "
            "request from the corresponding author due to privacy.\n\nAcknowledgments We thank the farmers.")
    statement = find_data_statement(text)
    assert statement.startswith("Data Availability Statement:")
    assert "available on request" in statement and "farmers" not in statement
    assert find_data_statement("No statement here at all.") is None


def test_openalex_copy_url_never_keeps_the_key():
    from research_helper.sources import LivePapers

    class Key(FakeOpenAlex):
        api_key = "SECRET"

        def get_work(self, doi):
            return super().get_work(doi) | {"openalex_id": "https://openalex.org/W123"}

    tei = ("<TEI><teiHeader><titleStmt>Zinc</titleStmt></teiHeader><text><p>" + "word " * 200 +
           "</p><p>Corresponding author: b@uni.edu.pk</p></text></TEI>").encode()
    asked = []
    papers = LivePapers(Key(), europe_pmc=NoPMC(), download=lambda url: (asked.append(url), (url, "", tei))[1],
                        pdf_text=lambda data: "")
    paper = papers("10.1/copy")
    assert paper["full_text_source"] == "OpenAlex copy"
    assert paper["source_url"] == "https://content.openalex.org/works/W123.grobid-xml"
    assert "SECRET" not in str(paper)
    assert asked == ["https://content.openalex.org/works/W123.grobid-xml?api_key=SECRET"]


def test_offers_that_are_not_data_do_not_count():
    from research_helper.sources import find_data_statement, find_upon_request
    footnote = "[5] The coefficients are not reported owing to space constraint but can be provided upon request.\nHighlights"
    assert find_upon_request(footnote) is None
    assert find_upon_request("Data can be obtained from authors on request.") is not None
    assert find_data_statement("Data Availability Statement: Not applicable.\n\nAcknowledgments: thanks") == \
        "Data Availability Statement: Not applicable."
    assert find_data_statement("Poor data availability is a problem in rural areas") is None


def test_any_offer_counts_inside_the_data_statement():
    from research_helper.sources import find_upon_request
    statement = ("Data Availability Statement: The data are not publicly available due to ethical restrictions."
                 "De-identified excerpts may be provided upon reasonable request.")
    assert find_upon_request(statement, in_data_statement=True) is not None


def test_any_wording_of_on_request_inside_the_statement():
    from research_helper.sources import find_upon_request
    mdpi = "Data Availability Statement: Data supporting reported results will be made available to the inter- ested researchers upon request."
    assert find_upon_request(mdpi, in_data_statement=True)
    assert find_upon_request("Data Availability Statement: All data are in the paper.", in_data_statement=True) is None


def test_review_findings_on_detection():
    from research_helper.sources import data_host, data_links_in, find_data_statement, find_upon_request, safe_link
    assert find_upon_request("Data will not be made available on request.", in_data_statement=True) is None
    assert find_upon_request("The code is available on request; the data are not shared.", in_data_statement=True) is None
    assert find_upon_request("Data are not publicly available.De-identified excerpts may be provided upon request.",
                             in_data_statement=True)
    assert data_host("https://zenodo.org.evil.example/x") is None
    assert data_host("https://github.com.attacker.io/x") is None
    assert data_host("https://plos.figshare.com/articles/1") == "Figshare"
    assert data_host("https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE1") == "GEO"
    assert data_host("https://www.ncbi.nlm.nih.gov/pubmed/1") is None
    assert data_host("https://ncbi.nlm.nih.gov/geo/query") == "GEO"
    assert safe_link("javascript:alert(1)") is None and safe_link("https://a.org/x") == "https://a.org/x"
    assert data_links_in("Supplementary analyses are available on request.", "10.1/a") == []
    body = "Barriers to data sharing. Many trials never share.\n\nData Availability Statement: Data on request.\nDeclarations: none"
    assert find_data_statement(body) == "Data Availability Statement: Data on request."
    pdf = "Results\nData availability\nThe data are held by the ministry.\nAbbreviations\nRCT randomised trial"
    assert find_data_statement(pdf) == "Data availability: The data are held by the ministry."


def test_unsafe_addresses_never_crash_or_fetch():
    from research_helper.fetch import public_host
    for url in ("http://[::1", "http://example.org:99999/x", "http://" + "a" * 70 + ".org/x", "http://example.org:8080/x"):
        assert public_host(url) is False


def test_not_public_but_on_request_is_an_offer():
    offers = [
        "The data are not publicly available due to privacy restrictions but are available from the corresponding "
        "author upon reasonable request.",
        "The datasets generated during the current study are not publicly available but are available from the "
        "corresponding author on reasonable request.",
        "Data are available upon reasonable request, but cannot be shared publicly.",
    ]
    refusals = [
        "The data are not available on request.",
        "Data will not be shared, but the code is available on request.",
        "No data are available, even on request.",
        "Data are not available, however the analysis code can be obtained on request.",
    ]
    for text in offers:
        assert find_upon_request(text, in_data_statement=True) and find_upon_request(text), text
    for text in refusals:
        assert not find_upon_request(text, in_data_statement=True) and not find_upon_request(text), text


def test_a_paper_read_while_a_source_failed_is_read_again_later(monkeypatch):
    import httpx

    from research_helper import sources
    from research_helper.sources import LivePapers

    class DownPMC(NoPMC):
        calls = 0

        def find_pmcid(self, doi):
            DownPMC.calls += 1
            raise httpx.ConnectTimeout("down")

    papers = LivePapers(FakeOpenAlex(), europe_pmc=DownPMC(), download=lambda url: None, pdf_text=lambda data: "")
    first = papers("10.1/down")
    assert first["source_errors"] and not first["full_text_found"]
    papers("10.1/down")
    assert DownPMC.calls == 1  # kept for a while
    clock = [sources.time.monotonic() + sources.RETRY_AFTER_SECONDS + 1]
    monkeypatch.setattr(sources.time, "monotonic", lambda: clock[0])
    papers("10.1/down")
    assert DownPMC.calls == 2  # read again after the wait

    fine = LivePapers(FakeOpenAlex(), europe_pmc=NoPMC(), download=lambda url: None, pdf_text=lambda data: "")
    assert fine("10.1/fine")["source_errors"] is False
