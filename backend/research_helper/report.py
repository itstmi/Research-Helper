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
    # Not asked = data already public + no data offered + full text not read + offered but no request could go out
    # + not contacted yet.
    # data_received counts every complete-looking delivery; data_matched is the part the data checker found complete.
    # The step counts (reminders, co-authors, editors, bounced, follow-ups) are studies where that really happened.
    totals = {"papers": len(cases), "not_asked": 0, "data_public": 0, "not_eligible": 0, "not_read": 0, "no_request": 0,
              "requested": 0, "replied": 0, "no_response": 0, "data_received": 0, "data_matched": 0, "partial": 0,
              "refused": 0, "needs_researcher": 0, "other_reply": 0,
              "reminders": 0, "coauthors": 0, "editors": 0, "bounced": 0, "follow_ups": 0}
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
        kinds = {m["kind"] for m in sent}
        for kind, key in (("reminder", "reminders"), ("coauthor", "coauthors"), ("editor", "editors"),
                          ("reply", "follow_ups")):
            totals[key] += kind in kinds
        totals["bounced"] += "bounce" in labels
        if not sent:
            totals["not_asked"] += 1
            if case["data_route"] == "found":
                outcome = "data publicly available (link given, not requested)"
                totals["data_public"] += 1
            elif case["state"] == "closed" and case["data_route"] == "request":
                # The paper offered data on request, but no email ever left: no working address, or closed.
                by_team = any(e["action"] == "closed_by_researcher" for e in events)
                outcome = ("data offered on request, closed by the review team before a request was sent" if by_team
                           else "data offered on request, but no request could be sent (no working author address)")
                totals["no_request"] += 1
                decisions = [e["detail"].get("reason", "") for e in events if e["action"] == "decision"]
                note = "" if by_team or not decisions else decisions[-1]
            elif case["state"] == "closed" and any(e["action"] == "data_route" and e["detail"].get("route") == "none"
                                                   and e["detail"].get("full_text_read") is False for e in events):
                # Closed without the data statement ever being read: the paper did not say "no data".
                outcome = "data statement not checked (the full text could not be read)"
                totals["not_read"] += 1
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
                    totals["data_matched"] += verdict == "complete"
                elif "refused" in labels or ("cannot_share" in labels and case["state"] == "closed"):
                    outcome = "refused"
                    totals["refused"] += 1
                    note = next((r.get("summary", "") for r in reversed(replies)
                                 if r.get("label") in ("refused", "cannot_share")), "")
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

    text = methods_text(totals)
    return {"review": review, "totals": totals, "studies": rows, "methods_text": text}


def _n(count, one, many):
    return f"{count} {one if count == 1 else many}"


def methods_text(t):
    """The methods paragraph. Every sentence states only what the record shows: a step that never happened is
    not described, and only data the checker found complete are called complete."""
    studies = lambda count: _n(count, "study", "studies")
    parts = [f"Of {studies(t['papers'])} included, data were already publicly available for {t['data_public']} "
             f"(links recorded, not checked by the tool) and {t['not_eligible']} offered no data."]
    if t["not_read"]:
        parts.append(f"For {studies(t['not_read'])} the full text could not be obtained, so the data availability "
                     f"statement was not checked.")
    if t["no_request"]:
        parts.append(f"{studies(t['no_request']).capitalize()} offered data on request but could not be asked "
                     f"(no working author address was found, or the review team closed the paper first).")
    if t["requested"]:
        parts.append(f"For studies that stated data were available on request, we contacted the study investigators "
                     f"by email to request anonymised individual participant data. Requests were sent for "
                     f"{studies(t['requested'])}.")
        steps = []
        if t["reminders"]:
            steps.append(f"one reminder after 14 days was sent for {t['reminders']}")
        if t["coauthors"]:
            steps.append(f"a co-author was contacted for {t['coauthors']}")
        if t["editors"]:
            steps.append(f"the editorial office of a journal with a data sharing policy was contacted for {t['editors']}")
        if steps:
            joined = steps[0] if len(steps) == 1 else ", ".join(steps[:-1]) + " and " + steps[-1]
            # Neutral on purpose: a co-author is also written to at once when an address bounced.
            parts.append(f"As follow-up steps, {joined}.")
        if t["bounced"]:
            parts.append(f"For {t['bounced']}, an address no longer worked and a newer address of the same author or "
                         f"another listed author was looked for.")
        if t["follow_ups"]:
            parts.append(f"Follow-up emails answering the investigators or asking for a missing part were sent for "
                         f"{t['follow_ups']}.")
        received = t["data_received"] + t["partial"]
        parts.append(f"Investigators replied for {studies(t['replied'])}. Data were received for {studies(received)}"
                     + (f": for {t['data_matched']} the tool's check found the units, rows and groups the paper "
                        f"reports, {_n(t['data_received'] - t['data_matched'], 'still needs', 'still need')} checking "
                        f"by the review team, and {_n(t['partial'], 'was', 'were')} partial." if received else "."))
        parts.append(f"{_n(t['refused'], 'request was', 'requests were')} declined, "
                     f"{t['needs_researcher']} needed action by the review team "
                     f"(a data use agreement, a protocol or a decision), {t['other_reply']} replied without a decision "
                     f"yet, and {t['no_response']} received no response.")
        if received:
            parts.append("Received files were stored unchanged with SHA-256 checksums.")
        parts.append("Correspondence was managed with Research Helper, an AI agent tool; the review team approved "
                     "the emails before they were sent, one by one or for the whole review, and no data were "
                     "generated or altered by AI.")
    return " ".join(parts)
