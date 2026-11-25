from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
import time
from typing import Protocol, runtime_checkable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

EMBEDDING_MODEL_NAME = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
MAX_EMBEDDING_INPUTS = 2048
MAX_EMBEDDING_INPUT_BYTES = 8192
MAX_EMBEDDING_REQUEST_BYTES = 300_000


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Contract for a real embedding provider."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one real 1536-dimensional embedding per input text."""
        ...


def validate_embedding(vector: Sequence[float], dimensions: int = EMBEDDING_DIMENSIONS) -> list[float]:
    """Validate provider output without manufacturing placeholder vectors."""
    if len(vector) != dimensions:
        raise ValueError(f"Expected {dimensions} dimensions, received {len(vector)}")
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in vector):
        raise TypeError("Embedding values must be numeric")
    result = [float(value) for value in vector]
    if any(not math.isfinite(value) for value in result):
        raise ValueError("Embedding values must be finite")
    return result


class EmbeddingProviderError(RuntimeError):
    """A provider request failed or returned an invalid response."""


class OpenAIEmbeddingProvider:
    """OpenAI embeddings client; network access happens only when ``embed`` is called."""

    endpoint = "https://api.openai.com/v1/embeddings"

    def __init__(
        self,
        api_key: str,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        retry_delay_seconds: float = 1.0,
        max_retry_delay_seconds: float = 30.0,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("An OpenAI API key is required")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive and finite")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer")
        if not math.isfinite(retry_delay_seconds) or retry_delay_seconds < 0:
            raise ValueError("retry_delay_seconds must be non-negative and finite")
        if not math.isfinite(max_retry_delay_seconds) or max_retry_delay_seconds < 0:
            raise ValueError("max_retry_delay_seconds must be non-negative and finite")
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._retry_delay_seconds = retry_delay_seconds
        self._max_retry_delay_seconds = max_retry_delay_seconds
        self._sleep = sleep_fn or time.sleep

    def _retry_after_seconds(self, error: HTTPError, attempt: int) -> float:
        delay = self._retry_delay_seconds * (2 ** attempt)
        raw = error.headers.get("Retry-After") if error.headers else None
        if raw:
            try:
                delay = max(0.0, float(raw))
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(raw)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    delay = max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    pass
        return min(delay, self._max_retry_delay_seconds)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        inputs = list(texts)
        if not inputs:
            return []
        if any(not isinstance(value, str) or not value.strip() for value in inputs):
            raise ValueError("Embedding inputs must be non-empty strings")
        if len(inputs) > MAX_EMBEDDING_INPUTS:
            raise ValueError(f"At most {MAX_EMBEDDING_INPUTS} embedding inputs are allowed per request")
        try:
            input_bytes = [len(value.encode("utf-8")) for value in inputs]
        except UnicodeEncodeError as exc:
            raise ValueError("Embedding inputs must be valid UTF-8 text") from exc
        if any(size > MAX_EMBEDDING_INPUT_BYTES for size in input_bytes):
            raise ValueError("An embedding input exceeds the conservative 8192-byte safety limit")
        if sum(input_bytes) > MAX_EMBEDDING_REQUEST_BYTES:
            raise ValueError("Embedding request exceeds the conservative 300000-byte safety limit")

        body = json.dumps(
            {"input": inputs, "model": EMBEDDING_MODEL_NAME, "dimensions": EMBEDDING_DIMENSIONS}
        ).encode("utf-8")
        request = Request(
            self.endpoint,
            data=body,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        for attempt in range(self._max_retries + 1):
            try:
                with urlopen(request, timeout=self._timeout_seconds) as response:
                    response_body = response.read()
                break
            except HTTPError as exc:
                retryable_status = exc.code in {408, 409, 425, 429, 500, 502, 503, 504, 529}
                if retryable_status and attempt < self._max_retries:
                    self._sleep(self._retry_after_seconds(exc, attempt))
                    continue
                raise EmbeddingProviderError(
                    f"OpenAI embeddings request failed (HTTP {exc.code})"
                ) from None
            except (URLError, TimeoutError, OSError):
                if attempt < self._max_retries:
                    delay = min(
                        self._retry_delay_seconds * (2 ** attempt), self._max_retry_delay_seconds
                    )
                    self._sleep(delay)
                    continue
                raise EmbeddingProviderError(
                    "OpenAI embeddings request could not be completed"
                ) from None
        try:
            payload = json.loads(response_body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise EmbeddingProviderError("OpenAI embeddings response was not valid JSON") from exc

        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or len(data) != len(inputs):
            raise EmbeddingProviderError("OpenAI embeddings response had an unexpected item count")
        try:
            indexed = {item["index"]: item["embedding"] for item in data}
            if set(indexed) != set(range(len(inputs))):
                raise ValueError("Embedding response indices are missing or duplicated")
            return [validate_embedding(indexed[index]) for index in range(len(inputs))]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingProviderError("OpenAI embeddings response contained invalid vectors") from exc
