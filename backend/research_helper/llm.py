import asyncio
import logging
from typing import AsyncGenerator

from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai.errors import APIError
from pydantic import Field, PrivateAttr

log = logging.getLogger(__name__)


def should_try_next_key(error):
    # 503 is "model overloaded"; paid keys usually still get through.
    if error.code in (401, 403, 429, 500, 503):
        return True
    return error.code == 400 and "API_KEY_INVALID" in str(error)


class FallbackGemini(BaseLlm):
    """Gemini with several API keys, tried in order. Keep the paid key last."""

    keys: list[str] = Field(default_factory=list, exclude=True, repr=False)
    # Free keys sometimes hang under load; give up on them sooner than on the last key.
    key_timeout: float = 25.0
    _models: list[Gemini] = PrivateAttr(default_factory=list)

    def model_post_init(self, context):
        if not self.keys:
            raise ValueError("FallbackGemini needs at least one API key")
        self._models = [Gemini(model=self.model, client_kwargs={"api_key": key}) for key in self.keys]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        last_error = None
        for index, model in enumerate(self._models):
            is_last = index == len(self._models) - 1
            responses = model.generate_content_async(llm_request, stream)
            try:
                first = await asyncio.wait_for(anext(responses), None if is_last else self.key_timeout)
            except StopAsyncIteration:
                return
            except asyncio.TimeoutError as error:
                log.warning("Gemini key %d timed out, trying the next key", index + 1)
                await responses.aclose()
                last_error = error
                continue
            except APIError as error:
                if is_last or not should_try_next_key(error):
                    raise
                log.warning("Gemini key %d failed with %s, trying the next key", index + 1, error.code)
                last_error = error
                continue
            # From here on output has started, so errors are not retried on another key.
            yield first
            async for response in responses:
                yield response
            return
        raise last_error


def build_models(specs, gemini_model, gemini_keys, openai_key):
    """One model per agent from settings like "openai:gpt-6.1-terra". Agents sharing a spec share the object."""
    made = {}
    models = {}
    for agent, spec in specs.items():
        provider, _, name = (spec or f"gemini:{gemini_model}").partition(":")
        key = (provider, name)
        if key not in made:
            if provider == "openai":
                from research_helper.openai_llm import OpenAIResponses
                if not openai_key:
                    raise ValueError(f"{agent} is set to OpenAI but OPENAI_API_KEY is empty")
                made[key] = OpenAIResponses(model=name, api_key=openai_key)
            elif provider == "gemini":
                made[key] = FallbackGemini(model=name or gemini_model, keys=gemini_keys)
            else:
                raise ValueError(f"Unknown model provider for {agent}: {provider}")
        models[agent] = made[key]
    return models
