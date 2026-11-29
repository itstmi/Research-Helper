"""Look up papers the way the agents see them: every source tried, where the text came from,
the data statement and every line with an email.

Usage: python scripts/check_paper.py 10.xxxx/yyyy [10.xxxx/zzzz ...]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research_helper import config
from research_helper.sources import Core, Crossref, LivePapers, OpenAlex, PubMed, Unpaywall
from research_helper.tools import email_snippets


def main(dois):
    email = config.CONTACT_EMAIL or None
    papers = LivePapers(OpenAlex(config.openalex_key()), crossref=Crossref(email), core=Core(config.CORE_API_KEY or None),
                        unpaywall=Unpaywall(email) if email else None, pubmed=PubMed(email))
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
        print("Upon request:", (paper["statement"] or "None")[:300])
        for source in paper["sources"]:
            for snippet in email_snippets(source["text"]):
                print(f"  email [{source['name']}]: {snippet}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
