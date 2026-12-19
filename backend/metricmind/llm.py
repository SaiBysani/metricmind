"""Provider-agnostic OpenAI-compatible LLM client for structured SQL generation."""

from __future__ import annotations

import json
import time
from openai import OpenAI

from metricmind.config import get_settings
from metricmind.prompts import SHARED_SYSTEM_PROMPT
from metricmind.schemas import GeneratedSQLOutput


class LLMNotConfiguredError(RuntimeError):
    pass


class LLMCallMetadata:
    def __init__(
        self,
        output: GeneratedSQLOutput,
        latency_ms: float,
        input_tokens: int | None,
        output_tokens: int | None,
        model: str,
    ) -> None:
        self.output = output
        self.latency_ms = latency_ms
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.model = model


def generate_sql_structured(user_prompt: str, model_override: str | None = None) -> LLMCallMetadata:
    """Call configured OpenAI-compatible endpoint with low temperature and structured JSON output."""
    settings = get_settings()
    api_key = settings.llm_api_key
    if not api_key:
        raise LLMNotConfiguredError(
            "No LLM API key configured. Set OPENAI_API_KEY or LLM_API_KEY to enable live SQL generation."
        )

    model = model_override or settings.llm_model
    client = OpenAI(
        api_key=api_key,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
    )

    t0 = time.perf_counter()
    resp = client.chat.completions.create(
        model=model,
        temperature=0.0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SHARED_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    )
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    raw_text = (resp.choices[0].message.content or "{}").strip()
    data = json.loads(raw_text)
    parsed = GeneratedSQLOutput(
        sql=str(data.get("sql") or "").strip(),
        explanation=str(data.get("explanation") or "").strip(),
        assumptions=[str(a) for a in (data.get("assumptions") or [])],
        referenced_tables=[str(t) for t in (data.get("referenced_tables") or [])],
        cited_document_ids=[str(d) for d in (data.get("cited_document_ids") or [])],
        needs_clarification=bool(data.get("needs_clarification", False)),
        clarification_question=data.get("clarification_question"),
    )

    usage = getattr(resp, "usage", None)
    return LLMCallMetadata(
        output=parsed,
        latency_ms=latency_ms,
        input_tokens=getattr(usage, "prompt_tokens", None),
        output_tokens=getattr(usage, "completion_tokens", None),
        model=model,
    )
