"""Explicit, server-side few-shot classification. No technical values are parsed here."""

from __future__ import annotations

import json
from dataclasses import dataclass
from http.client import HTTPException as HTTPProtocolError
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import ValidationError

from app.schemas.classification import ClassificationLabel
from app.schemas.specifications import EQUIPMENT_TYPES_BY_CATEGORY, EquipmentCategory
from app.services.classification_prompt import PROMPT_VERSION, PROMPTS_BY_VERSION, build_messages


class LLMClassifierError(RuntimeError):
    """Sanitized provider/response error; never contains credentials or body data."""

    def __init__(self, message: str, token_usage: dict[str, int] | None = None):
        super().__init__(message)
        self.token_usage = token_usage


@dataclass(frozen=True)
class CompletionResult:
    content: str
    token_usage: dict[str, int] | None = None


class CompletionClient(Protocol):
    def complete(self, messages: list[dict[str, object]]) -> str | CompletionResult: ...


class OpenAIChatCompletionClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 20.0,
        max_output_tokens: int = 128,
    ):
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_output_tokens = max_output_tokens

    def complete(self, messages: list[dict[str, object]]) -> CompletionResult:
        request_body = json.dumps(
            {
                "model": self._model,
                "messages": messages,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "equipment_classification_v2",
                        "strict": True,
                        "schema": _CLASSIFICATION_JSON_SCHEMA,
                    },
                },
                "max_completion_tokens": self._max_output_tokens,
                **({"reasoning_effort": "none"} if self._model.startswith("gpt-6") else {}),
            }
        ).encode("utf-8")
        request = Request(
            "https://api.openai.com/v1/chat/completions",
            data=request_body,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            # Deliberately omit upstream error bodies and headers, which may contain data.
            raise LLMClassifierError(f"LLM provider returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError, HTTPProtocolError):
            raise LLMClassifierError("LLM provider is unavailable or timed out") from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise LLMClassifierError("LLM provider returned an invalid response") from None
        usage = _token_usage(payload.get("usage")) if isinstance(payload, dict) else None
        try:
            choice = payload["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMClassifierError("LLM provider returned an incomplete response", usage) from None
        if not isinstance(choice, dict) or not isinstance(message, dict):
            raise LLMClassifierError("LLM provider returned an incomplete response", usage)
        if message.get("refusal"):
            raise LLMClassifierError("LLM provider refused the classification request", usage)
        if choice.get("finish_reason") in {"length", "content_filter"}:
            raise LLMClassifierError("LLM provider output was incomplete or filtered", usage)
        content = message.get("content")
        if not isinstance(content, str):
            raise LLMClassifierError("LLM provider returned an invalid content type", usage)
        return CompletionResult(content=content, token_usage=usage)


class LLMClassifier:
    def __init__(
        self,
        client: CompletionClient,
        model: str,
        prompt_version: str = PROMPT_VERSION,
    ):
        if prompt_version not in PROMPTS_BY_VERSION:
            raise ValueError(f"Unsupported classification prompt version: {prompt_version}")
        self._client = client
        self.model = model
        self._prompt_version = prompt_version
        self.output_warning: str | None = None
        self.last_token_usage: dict[str, int] | None = None

    @property
    def prompt_version(self) -> str:
        return self._prompt_version

    def classify(self, request_text: str) -> ClassificationLabel:
        self.last_token_usage = None
        try:
            completion = self._client.complete(
                build_messages(request_text, version=self.prompt_version)
            )
            if isinstance(completion, CompletionResult):
                raw = completion.content
                self.last_token_usage = completion.token_usage
            elif isinstance(completion, str):
                raw = completion
                self.last_token_usage = None
            else:
                raise LLMClassifierError("LLM provider returned an invalid response")
            decoded: Any = json.loads(raw)
            if not isinstance(decoded, dict):
                raise LLMClassifierError("LLM classifier returned a JSON value, not an object")
            self.output_warning = None
            raw_category = decoded.get("category")
            try:
                category = EquipmentCategory(raw_category) if raw_category is not None else None
            except (ValueError, TypeError):
                self.output_warning = "LLM вернула неподдерживаемую категорию; требуется ручная проверка."
                return ClassificationLabel(
                    category=None,
                    equipment_type=None,
                    ambiguous=True,
                    needs_review=True,
                )

            raw_type = decoded.get("equipment_type")
            if category is None and raw_type is not None:
                self.output_warning = "LLM вернула тип без категории; тип не применён."
                raw_type = None
                decoded["ambiguous"] = True
                decoded["needs_review"] = True
            elif category is not None and raw_type is not None and raw_type not in EQUIPMENT_TYPES_BY_CATEGORY[category]:
                self.output_warning = "LLM вернула неподдерживаемый тип для категории; тип не применён."
                raw_type = None
                decoded["ambiguous"] = True
                decoded["needs_review"] = True
            decoded["category"] = category.value if category is not None else None
            decoded["equipment_type"] = raw_type
            if category is not None and raw_type is None:
                decoded["ambiguous"] = True
            if category is None and not decoded.get("out_of_scope"):
                decoded["ambiguous"] = True
            if category is None or raw_type is None or decoded.get("ambiguous"):
                decoded["needs_review"] = True
            return ClassificationLabel.model_validate(decoded)
        except LLMClassifierError as exc:
            if exc.token_usage:
                self.last_token_usage = exc.token_usage
            raise
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
            raise LLMClassifierError("LLM classifier returned invalid structured data") from None


def prompt_instructions(version: str = PROMPT_VERSION) -> str:
    """Expose the selected immutable prompt version for tests and diagnostics."""
    try:
        return PROMPTS_BY_VERSION[version][0]
    except KeyError:
        raise ValueError(f"Unsupported classification prompt version: {version}") from None


def _token_usage(value: object) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    usage = {
        name: value[name]
        for name in ("prompt_tokens", "completion_tokens", "total_tokens")
        if isinstance(value.get(name), int) and not isinstance(value.get(name), bool) and value[name] >= 0
    }
    return usage or None


_CLASSIFICATION_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {
            "anyOf": [
                {"type": "string", "enum": ["pump", "valve", "flow_meter", "sensor", "control_cabinet"]},
                {"type": "null"},
            ]
        },
        "equipment_type": {
            "anyOf": [
                {
                    "type": "string",
                    "enum": [
                        "centrifugal", "submersible", "drainage", "booster",
                        "gate", "ball", "butterfly", "check",
                        "electromagnetic", "ultrasonic", "vortex", "turbine",
                        "pressure", "level", "temperature", "moisture",
                        "pump_control", "booster_control", "lift_station", "telemetry",
                    ],
                },
                {"type": "null"},
            ]
        },
        "ambiguous": {"type": "boolean"},
        "needs_review": {"type": "boolean"},
        "out_of_scope": {"type": "boolean"},
    },
    "required": ["category", "equipment_type", "ambiguous", "needs_review", "out_of_scope"],
    "additionalProperties": False,
}
