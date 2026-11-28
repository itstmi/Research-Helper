"""Run the sandbox demo: fake review, fake papers, fake authors, a clock that moves forward.

Usage: python scripts/run_sandbox.py [number_of_papers] [--approve]
"""
import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research_helper import config, sandbox_data
from research_helper.db import Database
from research_helper.engine import Engine
from research_helper.llm import FallbackGemini
from research_helper.mail import SandboxMail
from research_helper.tools import Context, approve_review, build_tools

DB_PATH = config.SANDBOX_DEMO_DB
FILES = config.SANDBOX_DEMO_FILES
REVIEW = "Interventions in South Asian clinical trials"


def print_new_events(db, after_id):
    for event in db.list_events(after_id=after_id):
        print(f"  [{event['created_at']}] case {event['case_id']} {event['agent']}: {event['action']} {event['detail']}")
        after_id = event["id"]
    return after_id


async def main(count, approve):
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    db = Database(DB_PATH)
    mail = SandboxMail(db, FILES)
    researcher = db.add_researcher("demo.researcher@example.org", "Ayesha Khan", orcid="0000-0002-1825-0097",
                                   institution="Aga Khan University", supervisor="Dr Saima Iqbal")
    review = db.add_review(researcher, REVIEW, prospero_id="CRD420260001234")
    for paper in sandbox_data.PAPERS[:count]:
        case = db.add_case(review, paper["doi"])
        db.update_case(case, state="working", next_wake_at=db.now().isoformat(timespec="seconds"))

    model = FallbackGemini(model=config.GEMINI_MODEL, keys=config.gemini_keys())
    engine = Engine(db, mail, build_tools(Context(db, mail, FILES)), model)
    seen = 0

    for day in range(0, 40):
        woken = await engine.tick()
        seen = print_new_events(db, seen)
        if approve and day == 0:
            sent = approve_review(db, mail, researcher, review)
            print(f"Researcher approved the first emails: {len(sent)} sent")
        open_cases = [c for c in db.list_cases(review, researcher) if c["state"] not in ("closed", "data_received")]
        if not open_cases:
            break
        db.skip_time(24)
        print(f"--- day {day + 1} --- woken: {woken}")

    print("\nFinal state:")
    for case in db.list_cases(review, researcher):
        print(f"  case {case['id']} {case['doi']}: step={case['step']} state={case['state']}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    count = int(next((a for a in sys.argv[1:] if a.isdigit()), "1"))
    asyncio.run(main(count, "--approve" in sys.argv))
