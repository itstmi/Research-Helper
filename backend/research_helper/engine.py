import asyncio
import logging
import time
from datetime import timedelta

from google.adk.runners import InMemoryRunner
from google.genai import types

from research_helper import config, trace
from research_helper.agents import build_agents, build_paper_finder
from research_helper.db import case_key

log = logging.getLogger(__name__)
APP = "research_helper"
# A reply that arrives while the agents work (a bounce, an out of office) is read in the same round, up to this
# many times, so one click or one scheduler pass finishes what can be finished.
MAX_ROUNDS = 3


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

    async def _run(self, runner, user_id, message, agent, reason, review_id=None, case_id=None):
        """One agent run with its trace: the input, every step inside it and how long it took."""
        run_id = self.db.start_run(agent, reason, message, review_id=review_id, case_id=case_id)
        token = trace.CURRENT.set((self.db, run_id))
        started, error, session = time.monotonic(), None, None
        try:
            session = await runner.session_service.create_session(app_name=APP, user_id=user_id)
            content = types.Content(role="user", parts=[types.Part(text=message)])
            async for event in runner.run_async(user_id=user_id, session_id=session.id, new_message=content):
                for call in event.get_function_calls() or []:
                    log.info("%s: %s called %s", user_id, event.author, call.name)
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:300]}"
            raise
        finally:
            trace.CURRENT.reset(token)
            self.db.finish_run(run_id, time.monotonic() - started, error)
            if session is not None:
                # The database is the memory between runs; the in-memory session would only grow the server's RAM.
                await runner.session_service.delete_session(app_name=APP, user_id=user_id, session_id=session.id)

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
            message = (f"Review id {review_id}. Topic: '{review['topic']}'. "
                       f"The researcher wants up to {review['paper_target']} papers.")
            try:
                await self._run(self.finder, f"review-{review_id}", message, "paper_finder",
                                "a new topic review needs papers", review_id=review_id)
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
        researcher = self.db.get_researcher_for_case(case_id)
        case = self.db.get_case(case_id)
        message = (
            f"Case id {case_id}. Paper origin: {case['origin']}. Reason for waking: {reason}. "
            f"Researcher: {researcher['name']}, ORCID {researcher['orcid']}, {researcher['institution']}"
            + (f", supervisor {researcher['supervisor']}. " if researcher["supervisor"] else ". ")
            + f"Review: '{researcher['review_title']}'"
            # No ID means nothing is said: the review itself is not the agents' business, only the data request.
            + (f", PROSPERO {researcher['prospero_id']}." if researcher["prospero_id"] else ".")
        )
        asked = self.db.get_setting(case_key(case_id, "ask_more"))
        if asked:
            # Given whatever else woke the paper, so a reply arriving at the same moment never hides it.
            message += f" The researcher says part of the data is still missing: {asked}"
        await self._run(self.runner, f"case-{case_id}", message, "orchestrator", reason,
                        review_id=case["review_id"], case_id=case_id)

    def _reason(self, case):
        """Why a due case is woken, in plain words for the researcher and for the orchestrator."""
        asked = self.db.get_setting(case_key(case['id'], "ask_more"))
        if asked:
            return f"the researcher says part of the data is still missing: {asked}"
        if case["state"] in ("new", "working") and not any(m["direction"] == "out" for m in self.db.list_messages(case["id"])):
            return "a new paper to read"
        out = [m for m in self.db.list_messages(case["id"]) if m["direction"] == "out"]
        if out and out[-1]["status"] == "blocked":
            # The researcher approved it, but a rule no longer allowed it (for example their profile changed).
            stopped = [e["detail"] for e in self.db.list_events(case_id=case["id"]) if e["action"] == "email_blocked"]
            problems = "; ".join(stopped[-1].get("problems") or []) if stopped else ""
            return ("an email was stopped at approval because a rule no longer allows it"
                    + (f" ({problems})" if problems else "") + ", so decide again what to send")
        last = [m for m in out if m["status"] == "sent"]
        kind = last[-1]["kind"] if last else None
        return {
            "request": "the wait after the request is over with no reply, so the reminder is due",
            "reminder": "the wait after the reminder is over with no reply",
            "coauthor": "the wait after writing to the co-author is over with no reply",
            "editor": "the wait after writing to the journal editor is over with no reply",
            "reply": "the wait after the follow-up email is over with no reply",
        }.get(kind, "the time set for this paper has come")

    def _due(self, skip=()):
        return {c["id"]: self._reason(c) for c in self.db.due_cases()
                if c["id"] not in skip and c["state"] not in ("closed", "data_received", "waiting_researcher")}

    def _deliver(self):
        """Mail that has arrived. A reply always gets read, whatever the case was waiting for."""
        arrived = {}
        for item in self.mail.fetch_new():
            case = self.db.get_case(item["case_id"])
            was_closed = case["state"] == "closed"
            now = self.db.now().isoformat(timespec="seconds")
            saved = case_key(item["case_id"], "wake_before_reply")
            if case["next_wake_at"] and case["next_wake_at"] > now and not self.db.get_setting(saved):
                # The reply moves the next look to now; keep the time it replaces (often the reminder), so the agents
                # can keep it after an out of office note without counting days themselves.
                self.db.set_setting(saved, case["next_wake_at"])
            self.db.update_case(item["case_id"], state="working", next_wake_at=self.db.now().isoformat(timespec="seconds"))
            self.db.log_event("mailbox", "reply_received", {"message_id": item["message_id"]}, case_id=item["case_id"])
            if arrived.get(item["case_id"]) != "a reply arrived on a paper that was already closed":
                arrived[item["case_id"]] = ("a reply arrived on a paper that was already closed" if was_closed
                                            else "a reply arrived")
        return arrived

    async def tick(self):
        """One scheduler round: deliver mail, run searches, wake every case that is due. Mail or papers that
        appear while the agents work are handled in a few more rounds right away, not left for the next click."""
        woken = []
        searches = [self._search_one(review_id) for review_id in self.db.searching_reviews()]
        # Reading the mailbox talks to Google, so it runs off the event loop.
        arrived = await asyncio.to_thread(self._deliver)
        due = self._due() | arrived
        await asyncio.gather(*searches, *(self._wake_one(case_id, reason) for case_id, reason in due.items()))
        woken += list(due)
        for _ in range(MAX_ROUNDS - 1):
            arrived = await asyncio.to_thread(self._deliver)
            # Only what is new since the last round: a reply, or a paper the paper finder just added.
            fresh = arrived | {cid: why for cid, why in self._due(skip=woken).items() if why == "a new paper to read"}
            if not fresh:
                break
            await asyncio.gather(*(self._wake_one(case_id, reason) for case_id, reason in fresh.items()))
            woken += [cid for cid in fresh if cid not in woken]
        return woken

    async def _search_one(self, review_id):
        async with Engine.slots:
            await self.search(review_id)

    async def _wake_one(self, case_id, reason):
        lock = self.case_locks.setdefault(case_id, asyncio.Lock())
        if lock.locked():
            return
        async with lock, Engine.slots:
            before = self.db.get_case(case_id)
            try:
                await self.wake(case_id, reason)
            except Exception:
                # One failing case must not stop the others.
                log.exception("Case %s failed while the orchestrator was working", case_id)
            self._stalled(case_id, before)

    def _stalled(self, case_id, before):
        """A run that ended without a decision (an error, or no set_next_step) leaves the case due, and every
        scheduler pass would run it again. Look once more in an hour; the second time, hand it to the researcher."""
        case = self.db.get_case(case_id)
        now = self.db.now().isoformat(timespec="seconds")
        if case["state"] in ("closed", "data_received", "waiting_researcher") or not case["next_wake_at"] \
                or case["next_wake_at"] > now or case["next_wake_at"] != before["next_wake_at"]:
            self.db.set_setting(case_key(case_id, "stalls"), "0")
            # The researcher's request for the missing part has been acted on.
            self.db.set_setting(case_key(case_id, "ask_more"), "")
            return
        stalls = int(self.db.get_setting(case_key(case_id, "stalls"), "0") or 0) + 1
        self.db.set_setting(case_key(case_id, "stalls"), str(stalls))
        if stalls >= 2:
            from research_helper.tools import hand_to_researcher
            # The researcher takes over; an old request for a missing part must not come back later.
            self.db.set_setting(case_key(case_id, "ask_more"), "")
            hand_to_researcher(self.db, self.mail, case_id,
                               "The agents stopped twice without deciding what to do next on this paper. "
                               "Look at it and answer the author, or close the request.")
            return
        later = (self.db.now() + timedelta(hours=1)).isoformat(timespec="seconds")
        self.db.update_case(case_id, next_wake_at=later)
        self.db.log_event("scheduler", "retry_later", {"reason": "The agents stopped without a decision. "
                                                                 "They look at this paper again in an hour."},
                          case_id=case_id)
