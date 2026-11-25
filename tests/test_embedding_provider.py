import json
from urllib.error import HTTPError, URLError

import pytest

from app.services.embedding_provider import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL_NAME,
    EmbeddingProvider,
    EmbeddingProviderError,
    OpenAIEmbeddingProvider,
    validate_embedding,
)


def test_embedding_provider_is_an_interface_with_no_stage_one_fake() -> None:
    assert EMBEDDING_MODEL_NAME == "text-embedding-3-small"
    assert EmbeddingProvider._is_protocol


def test_embedding_validation_accepts_only_real_shaped_numeric_vectors() -> None:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    assert validate_embedding(vector) == vector
    with pytest.raises(ValueError, match="Expected 1536"):
        validate_embedding([0.0])
    with pytest.raises(TypeError, match="numeric"):
        validate_embedding([True] * EMBEDDING_DIMENSIONS)
    with pytest.raises(ValueError, match="finite"):
        validate_embedding([float("nan")] * EMBEDDING_DIMENSIONS)


def test_openai_provider_uses_only_the_injected_test_transport(monkeypatch) -> None:
    calls = []

    class FakeResponse:
        def __init__(self, body: bytes) -> None:
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return self.body

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        payload = json.loads(request.data)
        assert payload["model"] == "text-embedding-3-small"
        assert payload["dimensions"] == 1536
        return FakeResponse(
            json.dumps(
                {
                    "data": [
                        {"index": index, "embedding": [0.0] * EMBEDDING_DIMENSIONS}
                        for index, _ in enumerate(payload["input"])
                    ]
                }
            ).encode("utf-8")
        )

    monkeypatch.setattr("app.services.embedding_provider.urlopen", fake_urlopen)
    provider = OpenAIEmbeddingProvider("test-only-key")
    result = provider.embed(["test input"])

    assert calls and calls[0][0].full_url == OpenAIEmbeddingProvider.endpoint
    assert calls[0][1] == 30.0
    assert result == [[0.0] * EMBEDDING_DIMENSIONS]


def test_provider_retries_rate_limit_and_honors_retry_after(monkeypatch) -> None:
    calls = []
    delays = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({
                "data": [{"index": 0, "embedding": [0.0] * EMBEDDING_DIMENSIONS}]
            }).encode()

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        if len(calls) == 1:
            raise HTTPError(request.full_url, 429, "rate limited", {"Retry-After": "2"}, None)
        return FakeResponse()

    monkeypatch.setattr("app.services.embedding_provider.urlopen", fake_urlopen)
    provider = OpenAIEmbeddingProvider(
        "test-only-key", max_retries=2, sleep_fn=delays.append
    )

    assert provider.embed(["test input"]) == [[0.0] * EMBEDDING_DIMENSIONS]
    assert len(calls) == 2
    assert delays == [2.0]


def test_provider_does_not_retry_permanent_errors_or_leak_the_key(monkeypatch) -> None:
    calls = []
    api_key = "test-secret-never-log"

    def fake_urlopen(request, timeout):
        calls.append(request)
        raise HTTPError(request.full_url, 401, "unauthorized", {}, None)

    monkeypatch.setattr("app.services.embedding_provider.urlopen", fake_urlopen)
    provider = OpenAIEmbeddingProvider(api_key, sleep_fn=lambda _delay: pytest.fail("unexpected retry"))

    with pytest.raises(EmbeddingProviderError, match="HTTP 401") as error:
        provider.embed(["test input"])

    assert len(calls) == 1
    assert api_key not in str(error.value)


def test_provider_retries_transient_transport_failure(monkeypatch) -> None:
    calls = []
    delays = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({
                "data": [{"index": 0, "embedding": [0.0] * EMBEDDING_DIMENSIONS}]
            }).encode()

    def fake_urlopen(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise URLError("temporary network issue")
        return FakeResponse()

    monkeypatch.setattr("app.services.embedding_provider.urlopen", fake_urlopen)
    provider = OpenAIEmbeddingProvider("test-only-key", max_retries=1, sleep_fn=delays.append)

    assert len(provider.embed(["test input"])) == 1
    assert len(calls) == 2
    assert delays == [1.0]


def test_provider_rejects_inputs_over_conservative_request_limits_without_network(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        "app.services.embedding_provider.urlopen",
        lambda *_args, **_kwargs: calls.append(True),
    )
    provider = OpenAIEmbeddingProvider("test-only-key")

    with pytest.raises(ValueError, match="8192-byte"):
        provider.embed(["я" * 4097])
    with pytest.raises(ValueError, match="300000-byte"):
        provider.embed(["x" * 8192] * 37)
    with pytest.raises(ValueError, match="2048"):
        provider.embed(["x"] * 2049)

    assert calls == []
