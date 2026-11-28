import asyncio
import logging

from google.adk.runners import InMemoryRunner
from google.genai import types

from research_helper import config
from research_helper.agents import build_agents

log = logging.getLogger(__name__)
APP = "research_helper"


class Engine:
    """Wakes the orchestrator for cases that need attention. The database is the memory between wake-ups."""

    # Shared by every engine (live and each sandbox): at most this many papers are worked on at once.
    slots = asyncio.Semaphore(config.AGENT_PARALLEL)

    def __init__(self, db, mail, tools, model):
        self.db = db
        self.mail = mail
        self.runner = InMemoryRunner(agent=build_agents(model, tools), app_name=APP)
        self.case_locks = {}  # one agent run per paper at a time

    async def wake(self, case_id, reason):
        self.db.log_event("scheduler", "wake", {"reason": reason}, case_id=case_id)
        session = await self.runner.session_service.create_session(app_name=APP, user_id=f"case-{case_id}")
        researcher = self.db.get_researcher_for_case(case_id)
        message = (
            f"Case id {case_id}. Reason for waking: {reason}. Researcher: {researcher['name']}, "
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
            self.db.update_case(item["case_id"], next_wake_at=self.db.now().isoformat(timespec="seconds"))
            self.db.log_event("mailbox", "reply_received", {"message_id": item["message_id"]}, case_id=item["case_id"])
        due = [c["id"] for c in self.db.due_cases()
               if c["state"] not in ("closed", "data_received", "waiting_researcher")]
        await asyncio.gather(*(self._wake_one(case_id) for case_id in due))
        return due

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
