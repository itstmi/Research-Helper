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
from research_helper.llm import build_models
from research_helper.mail import SandboxMail
from research_helper.tools import Context, approve_review, build_tools

DB_PATH = config.SANDBOX_DEMO_DB
FILES = config.SANDBOX_DEMO_FILES
REVIEW = "Interventions in South Asian clinical trials"


# USD per million tokens (input, output), from the official price pages, 29 Nov 2026.
PRICES = {
    "gemini-3.8-flash": (0.75, 3.75), "gemini-3.5-flash-lite": (0.30, 2.50), "gemini-3.1-flash-lite": (0.25, 1.50),
    "gpt-6.1-terra": (1.00, 5.00), "gpt-6-luna": (0.10, 0.50), "gpt-6.2-sol": (2.00, 10.00),
}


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

    models = build_models(config.AGENT_MODELS, config.GEMINI_MODEL, config.gemini_keys(), config.OPENAI_API_KEY)
    engine = Engine(db, mail, build_tools(Context(db, mail, FILES), threaded=True), models)
    seen = 0

    for day in range(0, 40):
        woken = await engine.tick()
        seen = print_new_events(db, seen)
        if approve and day == 0:
            sent = approve_review(db, mail, researcher, review)
            print(f"Researcher approved the first emails: {len(sent['sent'])} sent")
        open_cases = [c for c in db.list_cases(review, researcher) if c["state"] not in ("closed", "data_received")]
        if not open_cases:
            break
        db.skip_time(24)
        print(f"--- day {day + 1} --- woken: {woken}")

    print("\nFinal state:")
    for case in db.list_cases(review, researcher):
        print(f"  case {case['id']} {case['doi']}: route={case['data_route']} step={case['step']} state={case['state']}")
    print("\nTokens and estimated cost per agent:")
    total = 0.0
    for agent, used in sorted(db.usage().items()):
        spec = config.AGENT_MODELS.get(agent) or f"gemini:{config.GEMINI_MODEL}"
        price_in, price_out = PRICES.get(spec.partition(":")[2], (None, None))
        cost = (used["tokens_in"] * price_in + used["tokens_out"] * price_out) / 1e6 if price_in is not None else None
        total += cost or 0
        print(f"  {agent:15} {spec:28} calls={used['calls']:4} in={used['tokens_in']:8} out={used['tokens_out']:7} "
              f"cost={'$%.4f' % cost if cost is not None else 'price unknown'}")
    print(f"  total (known prices) ${total:.4f}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    count = int(next((a for a in sys.argv[1:] if a.isdigit()), "1"))
    asyncio.run(main(count, "--approve" in sys.argv))
