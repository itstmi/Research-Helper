"""The step by step record of each agent run, for the agent view.

An engine run sets CURRENT before it starts. Every agent's callbacks (the orchestrator and the specialists it
calls) then write their thinking, words, tool calls and tool results here. A context variable follows the run
into tool threads and specialist agents, so parallel runs never mix.
"""
import contextvars
import json
import logging

log = logging.getLogger(__name__)

CURRENT = contextvars.ContextVar("research_helper_run", default=None)  # (db, run_id) while a run is going
LIMITS = {"thinking": 2500, "says": 2500, "tool_call": 2000, "tool_result": 1500}


def _text(value, limit):
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


def step(agent, kind, name, content):
    current = CURRENT.get()
    if current is None or content in (None, "", {}):
        return
    db, run_id = current
    try:
        db.add_run_step(run_id, agent, kind, name, _text(content, LIMITS.get(kind, 2000)))
    except Exception:
        # The trace is for people watching; it must never stop the agents.
        log.warning("Could not save a trace step", exc_info=True)


def record_response(agent, llm_response):
    """Thinking, text and tool calls of one model answer."""
    if getattr(llm_response, "partial", False) or not llm_response.content:
        return
    for part in llm_response.content.parts or []:
        if part.function_call:
            step(agent, "tool_call", part.function_call.name, dict(part.function_call.args or {}))
        elif part.text and part.text.strip():
            step(agent, "thinking" if part.thought else "says", None, part.text.strip())
