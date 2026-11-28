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
