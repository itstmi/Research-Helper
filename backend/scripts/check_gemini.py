"""Check every Gemini key on its own, then run one ADK agent through the fallback model.

Usage: python scripts/check_gemini.py [--agent]
Keys are never printed, only their position in GEMINI_API_KEYS.
"""
import asyncio
import logging
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google import genai
from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.genai import types

from research_helper import config
from research_helper.llm import FallbackGemini

MODEL = config.GEMINI_MODEL


async def check_keys(keys):
    for number, key in enumerate(keys, start=1):
        started = time.monotonic()
        try:
            client = genai.Client(api_key=key)
            reply = await asyncio.wait_for(
                client.aio.models.generate_content(model=MODEL, contents="Reply with OK only."), timeout=30
            )
            print(f"Key {number}: ok in {time.monotonic() - started:.1f}s ({reply.text.strip()[:20]})")
        except Exception as error:
            message = str(error).replace(key, "***")[:300]
            print(f"Key {number}: failed ({type(error).__name__}: {getattr(error, 'code', '')}) {message}")
            if number == 1:
                traceback.print_exc(limit=4)


async def check_agent(keys):
    agent = LlmAgent(
        name="ping",
        model=FallbackGemini(model=MODEL, keys=keys),
        instruction="Answer in one short sentence.",
    )
    runner = InMemoryRunner(agent=agent, app_name="research_helper_check")
    session = await runner.session_service.create_session(app_name="research_helper_check", user_id="check")
    message = types.Content(role="user", parts=[types.Part(text="What does a systematic review do?")])
    async for event in runner.run_async(user_id="check", session_id=session.id, new_message=message):
        if event.content and event.content.parts and event.content.parts[0].text:
            print("Agent:", event.content.parts[0].text.strip())


if __name__ == "__main__":
    # httpx logs each request line and status; the key travels in a header, not the URL.
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.INFO)
    keys = config.gemini_keys()
    print("Model:", MODEL, "| keys:", len(keys))
    asyncio.run(check_keys(keys))
    if "--agent" in sys.argv:
        started = time.monotonic()
        asyncio.run(asyncio.wait_for(check_agent(keys), timeout=90))
        print(f"Agent took {time.monotonic() - started:.1f}s")
