"""OpenAI models for ADK agents, through the OpenAI Responses API.

Written against the REST API with httpx (already a dependency) instead of LiteLLM, whose PyPI
package was taken over twice in 2026. Tool calling on the GPT-6 family needs the Responses API.
Nothing is stored at OpenAI (store false).
"""
import json
import logging
from typing import AsyncGenerator

import httpx
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field

from research_helper import web

log = logging.getLogger(__name__)
RESPONSES_URL = "https://api.openai.com/v1/responses"


class OpenAIError(RuntimeError):
    pass


def schema_to_json(schema):
    """A google.genai Schema as plain JSON Schema."""
    if schema is None:
        return {"type": "object", "properties": {}}
    out = {}
    kind = getattr(schema, "type", None)
    if kind is not None:
        out["type"] = (kind.value if hasattr(kind, "value") else str(kind)).lower()
    if schema.description:
        out["description"] = schema.description
    if schema.enum:
        out["enum"] = list(schema.enum)
    if schema.properties:
        out["properties"] = {name: schema_to_json(sub) for name, sub in schema.properties.items()}
    if schema.required:
        out["required"] = list(schema.required)
    if schema.items is not None:
        out["items"] = schema_to_json(schema.items)
    if schema.any_of:
        out["anyOf"] = [schema_to_json(sub) for sub in schema.any_of]
    if out.get("type") == "object" and "properties" not in out:
        out["properties"] = {}
    return out


def _tools(config):
    tools = []
    for tool in (config.tools if config and config.tools else []):
        for decl in getattr(tool, "function_declarations", None) or []:
            params = decl.parameters_json_schema if getattr(decl, "parameters_json_schema", None) else schema_to_json(decl.parameters)
            tools.append({"type": "function", "name": decl.name, "description": decl.description or "",
                          "parameters": params, "strict": False})
    return tools


def _text_of(instruction):
    if instruction is None:
        return None
    if isinstance(instruction, str):
        return instruction
    parts = getattr(instruction, "parts", None) or []
    return "\n".join(p.text for p in parts if getattr(p, "text", None))


def to_input(contents):
    """ADK conversation (google.genai Content) as Responses API input items."""
    items = []
    for content in contents or []:
        role = "assistant" if content.role == "model" else "user"
        for part in content.parts or []:
            if part.function_call:
                call = part.function_call
                items.append({"type": "function_call", "call_id": call.id or call.name, "name": call.name,
                              "arguments": json.dumps(call.args or {})})
            elif part.function_response:
                reply = part.function_response
                items.append({"type": "function_call_output", "call_id": reply.id or reply.name,
                              "output": json.dumps(reply.response, default=str)})
            elif part.text and not part.thought:
                items.append({"role": role, "content": part.text})
    return items


def from_output(data):
    """Responses API output as one ADK response."""
    parts = []
    for item in data.get("output") or []:
        if item.get("type") == "reasoning":
            # A short summary of the model's thinking, shown in the agent view. Never sent back to the model.
            summary = " ".join(piece.get("text", "") for piece in item.get("summary") or [] if piece.get("text"))
            if summary.strip():
                parts.append(types.Part(text=summary.strip(), thought=True))
        elif item.get("type") == "message":
            for piece in item.get("content") or []:
                if piece.get("type") == "output_text" and piece.get("text"):
                    parts.append(types.Part.from_text(text=piece["text"]))
        elif item.get("type") == "function_call":
            try:
                args = json.loads(item.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            parts.append(types.Part(function_call=types.FunctionCall(id=item.get("call_id"), name=item["name"], args=args)))
    usage = data.get("usage") or {}
    return LlmResponse(
        content=types.Content(role="model", parts=parts or [types.Part.from_text(text="")]),
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=usage.get("input_tokens"), candidates_token_count=usage.get("output_tokens"),
            total_token_count=usage.get("total_tokens")),
    )


class OpenAIResponses(BaseLlm):
    """An OpenAI model as an ADK model. Set model to the OpenAI model id, such as gpt-6.1-terra."""

    api_key: str = Field(default="", exclude=True, repr=False)
    timeout: float = 120.0
    # Ask for a thinking summary; turned off by itself for a model that does not reason.
    reasoning_summary: bool = True

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        if not self.api_key:
            raise OpenAIError("OPENAI_API_KEY is not set")
        body = {"model": self.model, "input": to_input(llm_request.contents), "store": False}
        instructions = _text_of(llm_request.config.system_instruction if llm_request.config else None)
        if instructions:
            body["instructions"] = instructions
        tools = _tools(llm_request.config)
        if tools:
            body["tools"] = tools
        if self.reasoning_summary:
            body["reasoning"] = {"summary": "auto"}
        async with web.async_client(timeout=httpx.Timeout(self.timeout, connect=15.0), trust_env=False) as client:
            response = await client.post(RESPONSES_URL, json=body, headers={"Authorization": f"Bearer {self.api_key}"})
            if response.status_code == 400 and "reasoning" in response.text.lower() and "reasoning" in body:
                # This model does not take a reasoning setting; ask again without it and remember.
                self.reasoning_summary = False
                body.pop("reasoning")
                response = await client.post(RESPONSES_URL, json=body, headers={"Authorization": f"Bearer {self.api_key}"})
        if response.status_code != 200:
            try:
                message = (response.json().get("error") or {}).get("message", "")
            except ValueError:
                message = ""
            # The key is only in the request header, never in this message.
            raise OpenAIError(f"OpenAI returned {response.status_code}: {message[:300]}")
        yield from_output(response.json())
