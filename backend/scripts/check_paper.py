"""Look up one paper end to end: OpenAlex, Europe PMC full text, data statement, emails.

Usage: python scripts/check_paper.py 10.xxxx/yyyy
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research_helper import config
from research_helper.sources import EuropePMC, OpenAlex, find_upon_request, parse_jats


def main(doi):
    work = OpenAlex(config.openalex_key()).get_work(doi)
    print("Source:", work["source_url"])
    print("Title:", work["title"])
    print("Journal:", work["journal"], work["year"])
    print("Corresponding (OpenAlex):", [a["name"] for a in work["authors"] if a["is_corresponding"]])

    epmc = EuropePMC()
    pmcid = work["pmcid"] or epmc.find_pmcid(doi)
    print("PMCID:", pmcid)
    if not pmcid:
        print("No PMC full text. Open access URL:", work["oa_url"])
        return

    xml = epmc.full_text_xml(pmcid)
    if not xml:
        print("Europe PMC has no full text XML for this paper.")
        return

    parsed = parse_jats(xml)
    print("Corresponding emails:", parsed["corresponding_emails"])
    for statement in parsed["data_statements"]:
        print("Data statement:", statement[:300])
    print("Upon request:", find_upon_request(" ".join(parsed["data_statements"]) or parsed["full_text"]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
