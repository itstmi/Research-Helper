import asyncio
import json

import pytest

pytest.importorskip("google.adk")

import httpx
from google.adk.models.llm_request import LlmRequest
from google.genai import types

from research_helper import openai_llm
from research_helper.llm import build_models
from research_helper.openai_llm import OpenAIError, OpenAIResponses, from_output, schema_to_json, to_input


def test_conversation_and_tool_results_become_responses_input():
    contents = [
        types.Content(role="user", parts=[types.Part.from_text(text="Check case 4")]),
        types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(id="call_1", name="read_case", args={"case_id": 4}))]),
        types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(id="call_1", name="read_case", response={"ok": True}))]),
    ]
    items = to_input(contents)
    assert items[0] == {"role": "user", "content": "Check case 4"}
    assert items[1] == {"type": "function_call", "call_id": "call_1", "name": "read_case", "arguments": '{"case_id": 4}'}
    assert items[2]["type"] == "function_call_output" and items[2]["call_id"] == "call_1"


def test_output_with_text_tool_call_and_usage():
    response = from_output({"output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "content": [{"type": "output_text", "text": "Saving the contact"}]},
        {"type": "function_call", "call_id": "call_9", "name": "record_contact", "arguments": '{"case_id": 2}'},
    ], "usage": {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150}})
    parts = response.content.parts
    assert parts[0].text == "Saving the contact"
    assert parts[1].function_call.name == "record_contact" and parts[1].function_call.args == {"case_id": 2}
    assert parts[1].function_call.id == "call_9"
    assert response.usage_metadata.prompt_token_count == 120


def test_schema_becomes_json_schema():
    schema = types.Schema(type=types.Type.OBJECT, properties={
        "case_id": types.Schema(type=types.Type.INTEGER),
        "links": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
    }, required=["case_id"])
    assert schema_to_json(schema) == {"type": "object", "required": ["case_id"], "properties": {
        "case_id": {"type": "integer"}, "links": {"type": "array", "items": {"type": "string"}}}}


def test_request_never_stores_and_errors_hide_the_key(monkeypatch):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(401, json={"error": {"message": "Incorrect API key provided"}})

    real = httpx.AsyncClient
    monkeypatch.setattr(openai_llm.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    model = OpenAIResponses(model="gpt-6.1-terra", api_key="sk-secret")
    request = LlmRequest(contents=[types.Content(role="user", parts=[types.Part.from_text(text="hi")])],
                         config=types.GenerateContentConfig(system_instruction="Be brief"))

    async def run():
        return [r async for r in model.generate_content_async(request)]

    with pytest.raises(OpenAIError) as error:
        asyncio.run(run())
    assert "sk-secret" not in str(error.value) and "401" in str(error.value)
    assert seen["body"]["store"] is False and seen["body"]["instructions"] == "Be brief"
    assert seen["auth"] == "Bearer sk-secret"
    assert "sk-secret" not in repr(model)


def test_models_per_agent_share_objects_and_need_a_key():
    specs = {"orchestrator": "", "contact_finder": "gemini:gemini-3.8-flash", "correspondence": "openai:gpt-6.1-terra",
             "data_checker": "openai:gpt-6.1-terra", "paper_finder": ""}
    models = build_models(specs, "gemini-3.8-flash", ["k"], "sk-x")
    assert models["correspondence"] is models["data_checker"]
    assert models["orchestrator"].model == "gemini-3.8-flash"
    with pytest.raises(ValueError):
        build_models(specs, "gemini-3.8-flash", ["k"], "")


def test_thinking_summary_is_kept_and_a_model_without_reasoning_is_asked_again(monkeypatch):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if "reasoning" in body:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'reasoning'"}})
        return httpx.Response(200, json={"output": [
            {"type": "reasoning", "summary": [{"type": "summary_text", "text": "Read the paper first."}]},
            {"type": "message", "content": [{"type": "output_text", "text": "Done"}]}]})

    real = httpx.AsyncClient
    monkeypatch.setattr(openai_llm.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    model = OpenAIResponses(model="gpt-6-luna", api_key="sk-x")
    request = LlmRequest(contents=[types.Content(role="user", parts=[types.Part.from_text(text="hi")])])

    async def run():
        return [r async for r in model.generate_content_async(request)]

    response = asyncio.run(run())[0]
    assert [b.get("reasoning") for b in bodies] == [{"summary": "auto"}, None]
    assert model.reasoning_summary is False
    thought, text = response.content.parts
    assert thought.thought and thought.text == "Read the paper first." and text.text == "Done"
