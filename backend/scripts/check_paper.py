"""Look up papers the way the agents see them: every source tried, where the text came from,
the data statement and every line with an email.

Usage: python scripts/check_paper.py 10.xxxx/yyyy [10.xxxx/zzzz ...]
       python scripts/check_paper.py --topic "words" [how many]   (open access papers outside PMC)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research_helper import config
from research_helper.sources import Core, Crossref, DataCite, LivePapers, OpenAlex, PubMed, Unpaywall, find_upon_request
from research_helper.tools import email_snippets


def main(dois):
    email = config.CONTACT_EMAIL or None
    papers = LivePapers(OpenAlex(config.openalex_key()), crossref=Crossref(email), core=Core(config.CORE_API_KEY or None),
                        unpaywall=Unpaywall(email) if email else None, pubmed=PubMed(email),
                        datacite=DataCite())
    if not email:
        print("CONTACT_EMAIL is not set, so open access PDFs are skipped.")
    for doi in dois:
        print("=" * 70)
        print("DOI:", doi)
        paper = papers(doi)
        if paper is None:
            print("Not found in OpenAlex or Crossref.")
            continue
        print("Title:", paper["title"])
        print("Journal:", paper["journal"], paper["year"])
        print("Corresponding (metadata):", [a["name"] for a in paper["authors"] if a["corresponding"]])
        for step in paper["tried"]:
            print(f"  tried {step['source']}: {step['result']}")
        print("Full text from:", paper["full_text_source"], paper["source_url"] if paper["full_text_found"] else "")
        print("Data statement:", (paper["statement"] or "None")[:400])
        print("Upon request sentence:", find_upon_request(paper["statement"], in_data_statement=True) if paper["statement"]
              else find_upon_request(paper["text"]))
        print("Free full text for the researcher:", paper["fulltext_url"], "(free)" if paper["fulltext_is_free"] else "(publisher page)")
        for link in paper["data_links"]:
            print(f"  data link [{link['source']}]: {link['label']} {link['url']}")
        for source in paper["sources"]:
            for snippet in email_snippets(source["text"]):
                print(f"  email [{source['name']}]: {snippet}")


def topic_dois(topic, count):
    found = OpenAlex(config.openalex_key()).search_works(topic, limit=50)
    return [w["doi"] for w in found["works"] if w["doi"] and w["is_oa"] and not w["pmcid"]][:count]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if sys.argv[1] == "--topic":
        dois = topic_dois(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3)
        print("Papers outside PMC:", dois)
        main(dois)
    else:
        main(sys.argv[1:])
