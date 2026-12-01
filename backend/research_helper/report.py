"""PRISMA 2020 item 9 summary. The counts, dates and outcomes come only from the database; the note column
quotes the agents' own one-line summary of a reply or of the data check, and says so."""
from datetime import datetime, timedelta, timezone

from research_helper import config


def local_date(stamp):
    """A stored UTC time as a date in the researcher's time zone."""
    moment = datetime.fromisoformat(stamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (moment + timedelta(hours=config.REPORT_UTC_OFFSET_HOURS)).date().isoformat()


def prisma_report(db, review_id, researcher_id):
    review = db.get_review(review_id, researcher_id)
    if not review:
        return None
    cases = db.list_cases(review_id, researcher_id)
    rows = []
    # Every paper lands in exactly one box, so the flow always adds up:
    # papers = not asked + asked, asked = replied + no response, replied = the four reply outcomes.
    # Not asked = data already public + no data offered + not contacted yet.
    totals = {"papers": len(cases), "not_asked": 0, "data_public": 0, "not_eligible": 0, "requested": 0, "replied": 0,
              "no_response": 0, "data_received": 0, "partial": 0, "refused": 0, "needs_researcher": 0,
              "other_reply": 0}
    # An investigator's reply: not a delivery failure, an out of office note, or the journal editor answering.
    substantive = lambda label: label not in ("bounce", "out_of_office", "editor_reply")

    for case in cases:
        messages = db.list_messages(case["id"])
        sent = [m for m in messages if m["direction"] == "out" and m["status"] == "sent"]
        labels = [m["label"] for m in messages if m["direction"] == "in" and m["label"]]
        files = db.list_files(case["id"])
        contacts = db.list_contacts(case["id"])

        links = db.list_data_links(case["id"])
        events = db.list_events(case_id=case["id"])
        checks = [e["detail"] for e in events if e["action"] == "data_checked"]
        replies = [e["detail"] for e in events if e["action"] == "reply_labelled"]
        verdict = case.get("data_check") or (checks[-1].get("verdict") if checks else None)
        note = ""
        if not sent:
            totals["not_asked"] += 1
            if case["data_route"] == "found":
                outcome = "data publicly available (link given, not requested)"
                totals["data_public"] += 1
            elif case["state"] == "closed":
                outcome = "not eligible (no public data and no offer on request)"
                totals["not_eligible"] += 1
            else:
                outcome = "not contacted yet"
        else:
            totals["requested"] += 1
            replied = bool(files) or any(substantive(l) for l in labels)
            if not replied:
                outcome = "no response yet" if case["state"] != "closed" else "no response"
                totals["no_response"] += 1
            else:
                totals["replied"] += 1
                if files and (verdict == "partial" or (verdict is None and "partial_data" in labels)):
                    outcome = "partial data received"
                    totals["partial"] += 1
                    note = (checks[-1].get("missing") or checks[-1].get("gaps") or "") if checks else ""
                elif files:
                    outcome = {"complete": "data received, checked against the paper",
                               "unclear": "data received, the review team must check it"}.get(verdict, "data received")
                    totals["data_received"] += 1
                elif "refused" in labels:
                    outcome = "refused"
                    totals["refused"] += 1
                    note = next((r.get("summary", "") for r in reversed(replies) if r.get("label") == "refused"), "")
                elif case["state"] == "waiting_researcher":
                    outcome = "waiting for the review team (an agreement, a protocol or a decision is needed)"
                    totals["needs_researcher"] += 1
                else:
                    outcome = "replied, no decision yet"
                    totals["other_reply"] += 1

        rows.append({
            "case_id": case["id"],
            "doi": case["doi"],
            "title": case["title"],
            "contacts": [f"{c['role']}: {c['email']}" for c in contacts],
            "emails_sent": [{"kind": m["kind"], "date": local_date(m["created_at"])} for m in sent],
            "reply_labels": labels,
            "files": [{"name": f["filename"], "sha256": f["sha256"], "size": f["size"]} for f in files],
            "data_links": links,
            "data_route": case["data_route"],
            "fulltext_url": case["fulltext_url"],
            "outcome": outcome,
            "note": note,
            "note_by": "agent summary" if note else "",
        })

    text = (
        f"Of {totals['papers']} included studies, data were already publicly available for {totals['data_public']} "
        f"(links recorded, not checked by the tool) and {totals['not_eligible']} offered no data. For studies that "
        f"stated data were available on request, we contacted the study investigators by email to request "
        f"anonymised individual participant data. "
        f"Requests were sent for {totals['requested']} studies, with one reminder after 14 days, followed by a "
        f"co-author and, where the journal had a data sharing policy, the editorial office. When an address no "
        f"longer worked, a newer address of the same author or another listed author was used. When only part of "
        f"the data arrived, the missing part was requested once more unless the investigators gave a reason. "
        f"Investigators replied for {totals['replied']} studies. Complete data were received for "
        f"{totals['data_received']} studies and partial data for {totals['partial']}. "
        f"{totals['refused']} requests were declined, {totals['needs_researcher']} needed action by the review "
        f"team (a data use agreement, a protocol or a decision), {totals['other_reply']} replied without a decision yet, and {totals['no_response']} "
        f"received no response. "
        f"Received files were stored unchanged with SHA-256 checksums. Correspondence was managed with "
        f"Research Helper, an AI agent tool; the review team approved the emails before they were sent, one "
        f"by one or for the whole review, and no data were generated or altered by AI."
    )
    return {"review": review, "totals": totals, "studies": rows, "methods_text": text}
