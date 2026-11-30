import asyncio
import logging

from google.adk.runners import InMemoryRunner
from google.genai import types

from research_helper import config
from research_helper.agents import build_agents, build_paper_finder

log = logging.getLogger(__name__)
APP = "research_helper"


class Engine:
    """Wakes the orchestrator for cases that need attention. The database is the memory between wake-ups."""

    # Shared by every engine (live and each sandbox): at most this many papers are worked on at once.
    slots = asyncio.Semaphore(config.AGENT_PARALLEL)

    def __init__(self, db, mail, tools, models):
        self.db = db
        self.mail = mail
        self.runner = InMemoryRunner(agent=build_agents(models, tools, db.add_usage), app_name=APP)
        self.finder = InMemoryRunner(agent=build_paper_finder(models, tools, db.add_usage), app_name=APP)
        self.case_locks = {}  # one agent run per paper at a time
        self.search_locks = {}  # one paper search per review at a time

    async def search(self, review_id):
        """Run the paper finder for a topic review until it calls finish_search."""
        lock = self.search_locks.setdefault(review_id, asyncio.Lock())
        if lock.locked():
            return
        async with lock:
            review = self.db.get_review_by_id(review_id)
            if not review or review["search_state"] != "searching":
                return
            self.db.log_event("scheduler", "search_started", {"topic": review["topic"]}, review_id=review_id)
            session = await self.finder.session_service.create_session(app_name=APP, user_id=f"review-{review_id}")
            message = (f"Review id {review_id}. Topic: '{review['topic']}'. "
                       f"The researcher wants up to {review['paper_target']} papers.")
            content = types.Content(role="user", parts=[types.Part(text=message)])
            try:
                async for event in self.finder.run_async(user_id=f"review-{review_id}", session_id=session.id,
                                                         new_message=content):
                    for call in event.get_function_calls() or []:
                        log.info("review %s: %s called %s", review_id, event.author, call.name)
            except Exception:
                log.exception("Paper search for review %s failed", review_id)
                self.db.log_event("scheduler", "search_failed", {"reason": "the paper finder stopped with an error"},
                                  review_id=review_id)
            if self.db.get_review_by_id(review_id)["search_state"] == "searching":
                # The agent ended without finish_search; keep what it added and do not loop.
                self.db.set_search_state(review_id, "done")
                self.db.log_event("scheduler", "search_finished",
                                  {"summary": "The paper finder stopped without a summary.",
                                   "papers": self.db.count_cases(review_id)}, review_id=review_id)

    async def wake(self, case_id, reason):
        self.db.log_event("scheduler", "wake", {"reason": reason}, case_id=case_id)
        session = await self.runner.session_service.create_session(app_name=APP, user_id=f"case-{case_id}")
        researcher = self.db.get_researcher_for_case(case_id)
        case = self.db.get_case(case_id)
        message = (
            f"Case id {case_id}. Paper origin: {case['origin']}. Reason for waking: {reason}. "
            f"Researcher: {researcher['name']}, "
            f"ORCID {researcher['orcid']}, {researcher['institution']}, supervisor {researcher['supervisor']}. "
            f"Review: '{researcher['review_title']}', PROSPERO {researcher['prospero_id']}."
        )
        content = types.Content(role="user", parts=[types.Part(text=message)])
        async for event in self.runner.run_async(user_id=f"case-{case_id}", session_id=session.id, new_message=content):
            for call in event.get_function_calls() or []:
                log.info("case %s: %s called %s", case_id, event.author, call.name)

    async def tick(self):
        """One scheduler round: deliver mail, then wake every case that is due."""
        # Reading the mailbox talks to Google, so it runs off the event loop.
        for item in await asyncio.to_thread(self.mail.fetch_new):
            # A reply always gets read, whatever the case was waiting for.
            self.db.update_case(item["case_id"], state="working",
                                next_wake_at=self.db.now().isoformat(timespec="seconds"))
            self.db.log_event("mailbox", "reply_received", {"message_id": item["message_id"]}, case_id=item["case_id"])
        searches = [self._search_one(review_id) for review_id in self.db.searching_reviews()]
        due = [c["id"] for c in self.db.due_cases()
               if c["state"] not in ("closed", "data_received", "waiting_researcher")]
        await asyncio.gather(*searches, *(self._wake_one(case_id) for case_id in due))
        if searches:
            # Papers the paper finder just added are read in the same round, not left until the next click.
            new = [c["id"] for c in self.db.due_cases() if c["id"] not in due and c["state"] == "working"]
            await asyncio.gather(*(self._wake_one(case_id) for case_id in new))
            due += new
        return due

    async def _search_one(self, review_id):
        async with Engine.slots:
            await self.search(review_id)

    async def _wake_one(self, case_id):
        lock = self.case_locks.setdefault(case_id, asyncio.Lock())
        if lock.locked():
            return
        async with lock, Engine.slots:
            try:
                await self.wake(case_id, "scheduled check or new reply")
            except Exception:
                # One failing case must not stop the others.
                log.exception("Case %s failed while the orchestrator was working", case_id)
