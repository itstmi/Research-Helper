from research_helper import sandbox_data as s


def test_addresses_are_unique_and_reserved():
    emails = [a["email"] for p in s.PAPERS for a in p["authors"]]
    assert len(emails) == len(set(emails))
    assert all(e.endswith("@example.org") for e in emails)
    assert len({p["doi"] for p in s.PAPERS}) == len(s.PAPERS)


def test_every_field_shows_every_group():
    for field in s.FIELDS:
        papers = [p for p in s.PAPERS if p["field"] == field]
        assert any(p.get("datasets") for p in papers), field
        assert any("request" in p["statement"] and not p.get("datasets") for p in papers), field
        assert any("request" not in p["statement"] and not p.get("datasets") for p in papers), field


def test_search_finds_the_field():
    found, note = s.search("climate change and floods")
    assert note is None and found[0]["field"] == "environment"
    found, _ = s.search("machine learning")
    assert found[0]["field"] == "ai"
    found, _ = s.search("vitamin D and tuberculosis")
    assert found[0]["doi"] == "10.5555/sandbox.001"


def test_search_never_comes_back_empty():
    found, note = s.search("nonexistenttermxyz")
    assert note and {p["field"] for p in found} == set(s.FIELDS)


def test_files_match_what_the_paper_reports():
    for paper in s.PAPERS:
        if paper["reported"]["rows"] == 0:
            continue
        lines = s._csv(paper).strip().split("\n")
        assert len(lines) - 1 == paper["reported"]["rows"]
        assert len(lines[0].split(",")) == len(paper["columns"])
        groups = {line.split(",")[1] for line in lines[1:]}
        assert len(groups) == paper["reported"]["groups"], paper["doi"]


def test_showcase_papers_cover_every_scenario():
    scenarios = {a["scenario"] for p in s.PAPERS[: s.SHOWCASE] for a in p["authors"]}
    assert {"yes", "partial", "dua", "bounce", "silent", "coauthor_has_it", "protocol", "refuse", "ooo_then_yes"} <= scenarios
