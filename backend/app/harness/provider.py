"""Thin async OpenAI Responses API provider (zero LangChain dependencies)."""

from __future__ import annotations

import json
import logging
import os
from typing import Any, AsyncIterator, Protocol, TypeVar

from dotenv import load_dotenv
from openai import AsyncOpenAI
from pydantic import BaseModel

from app.harness.types import ProviderTurnResult, ToolCall, UsageStats

load_dotenv()

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = os.getenv("LLM_MODEL", "gpt-6-luna")

# Approximate per-1M-token USD pricing for telemetry estimates
_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.25, 2.00),
    "gpt-5.6-luna": (0.25, 2.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(model, (0.25, 2.00))
    return (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000.0


def _extract_usage(response: Any, model: str) -> UsageStats:
    usage = getattr(response, "usage", None)
    if usage is None:
        return UsageStats()
    in_tok = int(getattr(usage, "input_tokens", 0) or 0)
    out_tok = int(getattr(usage, "output_tokens", 0) or 0)
    return UsageStats(
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_usd=estimate_cost_usd(model, in_tok, out_tok),
    )


class LLMProvider(Protocol):
    model: str

    async def parse_structured(
        self,
        *,
        instructions: str,
        user_input: str | list[dict[str, Any]],
        response_model: type[T],
    ) -> tuple[T, UsageStats]: ...

    def stream_text(
        self,
        *,
        instructions: str,
        messages: list[dict[str, Any]],
        usage_out: UsageStats | None = None,
    ) -> AsyncIterator[str]: ...

    async def create_tool_turn(
        self,
        *,
        instructions: str,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ProviderTurnResult: ...

    async def generate_text(
        self,
        *,
        instructions: str,
        user_input: str | list[dict[str, Any]],
    ) -> tuple[str, UsageStats]: ...

    async def summarize_for_compaction(
        self,
        messages: list[dict[str, str]],
        prior_summary: str | None = None,
    ) -> tuple[str, UsageStats]: ...

    async def close(self) -> None: ...


class OpenAIResponsesProvider:
    """Direct AsyncOpenAI Responses API wrapper supporting strict schemas, streaming, and tool loops."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        reasoning_effort: str = "low",
        api_key: str | None = None,
    ) -> None:
        self.model = model
        self.reasoning_effort = reasoning_effort
        self._api_key = api_key
        self._client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(api_key=self._api_key or os.getenv("OPENAI_API_KEY"))
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def parse_structured(
        self,
        *,
        instructions: str,
        user_input: str | list[dict[str, Any]],
        response_model: type[T],
    ) -> tuple[T, UsageStats]:
        response = await self._get_client().responses.parse(
            model=self.model,
            instructions=instructions,
            input=user_input,
            text_format=response_model,
            reasoning={"effort": self.reasoning_effort},
        )
        parsed = response.output_parsed
        if parsed is None:
            raw_text = (response.output_text or "").strip()
            parsed = response_model.model_validate_json(raw_text)
        return parsed, _extract_usage(response, self.model)

    async def stream_text(
        self,
        *,
        instructions: str,
        messages: list[dict[str, Any]],
        usage_out: UsageStats | None = None,
    ) -> AsyncIterator[str]:
        async with self._get_client().responses.stream(
            model=self.model,
            instructions=instructions,
            input=messages,
            reasoning={"effort": self.reasoning_effort},
        ) as stream:
            async for event in stream:
                if getattr(event, "type", None) == "response.output_text.delta":
                    delta = getattr(event, "delta", "")
                    if delta:
                        yield delta
            final_response = await stream.get_final_response()
            if usage_out is not None:
                usage_out.add(_extract_usage(final_response, self.model))

    async def create_tool_turn(
        self,
        *,
        instructions: str,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ProviderTurnResult:
        response = await self._get_client().responses.create(
            model=self.model,
            instructions=instructions,
            input=input_items,
            tools=tools,
            reasoning={"effort": self.reasoning_effort},
        )
        tool_calls: list[ToolCall] = []
        raw_output_items: list[dict[str, Any]] = []

        for item in getattr(response, "output", None) or []:
            item_type = getattr(item, "type", None)
            if item_type == "function_call":
                raw_args = getattr(item, "arguments", "{}") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except json.JSONDecodeError:
                    parsed_args = {}
                call_id = getattr(item, "call_id", "")
                name = getattr(item, "name", "")
                tool_calls.append(ToolCall(call_id=call_id, name=name, arguments=parsed_args))
                raw_output_items.append(
                    {
                        "type": "function_call",
                        "call_id": call_id,
                        "name": name,
                        "arguments": raw_args if isinstance(raw_args, str) else json.dumps(parsed_args),
                    }
                )

        return ProviderTurnResult(
            text=(getattr(response, "output_text", None) or "").strip(),
            tool_calls=tool_calls,
            usage=_extract_usage(response, self.model),
            raw_output_items=raw_output_items,
        )

    async def generate_text(
        self,
        *,
        instructions: str,
        user_input: str | list[dict[str, Any]],
    ) -> tuple[str, UsageStats]:
        response = await self._get_client().responses.create(
            model=self.model,
            instructions=instructions,
            input=user_input,
            reasoning={"effort": self.reasoning_effort},
        )
        return (response.output_text or "").strip(), _extract_usage(response, self.model)

    async def summarize_for_compaction(
        self,
        messages: list[dict[str, str]],
        prior_summary: str | None = None,
    ) -> tuple[str, UsageStats]:
        transcript = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
        prior_block = f"Previous summary:\n{prior_summary}\n\n" if prior_summary else ""
        instructions = (
            "You compact long conversation histories into a dense, accurate running summary "
            "for a personal AI assistant. Preserve concrete user facts, decisions, open questions, "
            "and commitments. Omit pleasantries. Write concise bullet points under 300 words."
        )
        user_input = f"{prior_block}New turns to fold into the summary:\n{transcript}"
        return await self.generate_text(instructions=instructions, user_input=user_input)


_default_provider: OpenAIResponsesProvider | None = None


def get_default_provider() -> OpenAIResponsesProvider:
    global _default_provider
    if _default_provider is None:
        _default_provider = OpenAIResponsesProvider()
    return _default_provider


async def close_default_provider() -> None:
    global _default_provider
    if _default_provider is not None:
        await _default_provider.close()
        _default_provider = None
