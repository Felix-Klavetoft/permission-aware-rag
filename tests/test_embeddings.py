import hashlib
import importlib.util
import json
import shutil
import tempfile
from pathlib import Path
from typing import cast
lazy from collections.abc import Sequence

import httpx
import pytest

import embeddings
from embeddings import (
    EMBEDDING_MODEL,
    OPENAI_EMBEDDINGS_URL,
    EmbeddingError,
    cache_key,
    embed_query,
    embed_texts,
    embed_with_cache,
    load_cache,
    save_cache,
)
from tests.conftest import (
    API_KEY,
    FakeOpenAI,
    embedding_response,
    fake_vector,
    key_fragments_in,
)


def error_response(status: int, code: str | None) -> httpx.Response:
    body = {"error": {"code": code, "message": f"Incorrect API key {API_KEY}"}}
    return httpx.Response(status, json=body)


def test_sends_model_texts_and_key(openai: FakeOpenAI) -> None:
    embed_texts(("a", "b"), API_KEY)

    assert openai.requests == [
        {
            "url": OPENAI_EMBEDDINGS_URL,
            "headers": {"Authorization": f"Bearer {API_KEY}"},
            "json": {"model": EMBEDDING_MODEL, "input": ["a", "b"]},
            "timeout": 30.0,
        },
    ]


def test_returns_vectors_in_input_order_and_tokens(openai: FakeOpenAI) -> None:
    openai.responses.append(embedding_response(["a", "b"], reverse=True))

    vectors, tokens = embed_texts(["a", "b"], API_KEY)

    assert vectors == [fake_vector("a"), fake_vector("b")]
    assert tokens == 3


def test_wrong_vector_count_is_an_error(openai: FakeOpenAI) -> None:
    openai.responses.append(embedding_response(["a"]))

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a", "b"], API_KEY)
    assert str(caught.value) == "fick 1 vektorer för 2 texter"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(200, content=b"<html>"), "status 200, svaret var inte JSON"),
        (
            httpx.Response(200, json={"data": "x"}),
            "status 200, svaret hade fel form (2 fel)",
        ),
    ],
)
def test_malformed_success_is_an_error_without_the_body(
    openai: FakeOpenAI,
    response: httpx.Response,
    message: str,
) -> None:
    openai.responses.append(response)

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a"], API_KEY)
    assert str(caught.value) == message
    assert response.text not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__
    assert len(openai.requests) == 1


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "invalid_api_key"),
        (400, None),
        (429, "insufficient_quota"),
        (429, "credit_balance_exhausted"),
        (429, "organization_spend_limit_exceeded"),
        (429, "project_spend_limit_exceeded"),
        (429, "api_key_spend_limit_exceeded"),
        (429, "organization_usage_limit_exceeded"),
    ],
)
def test_permanent_errors_fail_at_once_without_the_key(
    openai: FakeOpenAI,
    status: int,
    code: str | None,
) -> None:
    openai.responses.append(error_response(status, code))

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a"], API_KEY)

    assert str(caught.value) == f"status {status}, kod {code}"
    assert key_fragments_in(str(caught.value)) == []
    assert len(openai.requests) == 1


def test_the_error_message_stays_out_when_the_code_is_missing(
    openai: FakeOpenAI,
) -> None:
    body = {"error": {"message": f"Incorrect API key provided: {API_KEY}"}}
    openai.responses.append(httpx.Response(401, json=body))

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a"], API_KEY)

    assert str(caught.value) == "status 401, kod None"
    assert key_fragments_in(str(caught.value)) == []


@pytest.mark.parametrize(
    "code",
    [
        API_KEY,
        f"Incorrect API key provided: {API_KEY}",
        {"key": API_KEY},
        [API_KEY],
        "x" * 65,
        "Invalid_Api_Key",
    ],
)
def test_a_code_that_is_not_an_identifier_is_hidden(
    openai: FakeOpenAI,
    code: object,
) -> None:
    openai.responses.append(httpx.Response(401, json={"error": {"code": code}}))

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a"], API_KEY)

    assert str(caught.value) == "status 401, kod dold"


def test_an_identifier_of_64_characters_is_shown(openai: FakeOpenAI) -> None:
    openai.responses.append(error_response(401, "x" * 64))

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a"], API_KEY)

    assert str(caught.value) == f"status 401, kod {'x' * 64}"


def test_error_code_is_none_when_the_body_has_none(openai: FakeOpenAI) -> None:
    openai.responses.append(httpx.Response(403, content=b"forbidden"))

    with pytest.raises(EmbeddingError, match=r"^status 403, kod None$"):
        embed_texts(["a"], API_KEY)


@pytest.mark.parametrize(
    "failure",
    [
        error_response(429, "rate_limit_exceeded"),
        error_response(500, None),
        httpx.Response(503, content=b""),
        httpx.ConnectError("refused"),
    ],
)
def test_transient_failures_are_retried(
    openai: FakeOpenAI,
    failure: httpx.Response | Exception,
) -> None:
    openai.responses.append(failure)

    vectors, _tokens = embed_texts(["a"], API_KEY)

    assert vectors == [fake_vector("a")]
    assert len(openai.requests) == 2


def test_gives_up_after_max_attempts_with_backoff(
    openai: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    openai.responses.extend(
        [
            error_response(500, None),
            httpx.ReadTimeout("slow"),
            error_response(429, None),
        ],
    )

    with pytest.raises(
        EmbeddingError, match=r"^gav upp efter 3 försök: status 429, kod None$",
    ):
        embed_texts(["a"], API_KEY)

    assert sleeps == [1, 2]
    assert capsys.readouterr().err.splitlines() == [
        "försök 1/3 misslyckades: status 500, kod None",
        "försök 2/3 misslyckades: ReadTimeout",
        "försök 3/3 misslyckades: status 429, kod None",
    ]
    assert [
        (request["url"], request["headers"]) for request in openai.requests
    ] == [
        (
            "https://api.openai.com/v1/embeddings",
            {"Authorization": f"Bearer {API_KEY}"},
        ),
    ] * 3


def test_max_attempts_and_model_are_passed_on(openai: FakeOpenAI) -> None:
    openai.responses.append(error_response(500, None))

    with pytest.raises(EmbeddingError, match="gav upp efter 1 försök"):
        embed_texts(["a"], API_KEY, model="m", max_attempts=1, timeout=2.0)
    assert openai.requests[0]["json"]["model"] == "m"
    assert openai.requests[0]["timeout"] == 2.0


def test_embed_query_returns_one_vector(openai: FakeOpenAI) -> None:
    assert embed_query("fråga", API_KEY) == fake_vector("fråga")
    assert openai.requests[0]["json"]["input"] == ["fråga"]


def test_cache_key_is_model_and_text() -> None:
    expected = hashlib.sha256(f"{EMBEDDING_MODEL}\ntext".encode()).hexdigest()

    assert cache_key("text") == expected
    assert cache_key("text", model="other") != expected


def test_cache_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "cache.json"

    assert load_cache(path) == {}
    save_cache(path, {"k": [1.0]})
    assert load_cache(str(path)) == {"k": [1.0]}
    assert json.loads(path.read_text(encoding="utf-8")) == {"k": [1.0]}
    assert [item.name for item in path.parent.iterdir()] == ["cache.json"]


def test_embed_with_cache_sends_each_new_text_once(
    openai: FakeOpenAI,
    tmp_path: Path,
) -> None:
    path = tmp_path / "cache.json"

    vectors, stats = embed_with_cache(["a", "b", "a"], API_KEY, cache_path=path)

    assert vectors == [fake_vector("a"), fake_vector("b"), fake_vector("a")]
    assert stats == {"hits": 1, "misses": 2, "tokens": 3}
    assert [request["json"]["input"] for request in openai.requests] == [["a", "b"]]

    vectors, stats = embed_with_cache(["b", "c"], API_KEY, cache_path=path)

    assert vectors == [fake_vector("b"), fake_vector("c")]
    assert stats == {"hits": 1, "misses": 1, "tokens": 3}
    assert openai.requests[-1]["json"]["input"] == ["c"]


def test_embed_with_cache_keeps_paid_batches_when_a_later_batch_fails(
    openai: FakeOpenAI,
    tmp_path: Path,
) -> None:
    path = tmp_path / "cache.json"
    openai.responses.extend(
        [embedding_response(["a", "b"]), *[error_response(500, None)] * 3],
    )

    with pytest.raises(EmbeddingError):
        embed_with_cache(["a", "b", "c"], API_KEY, cache_path=path, batch_size=2)

    assert set(load_cache(path)) == {cache_key("a"), cache_key("b")}


def test_embed_with_cache_needs_a_sequence(
    openai: FakeOpenAI, tmp_path: Path,
) -> None:
    texts = cast("Sequence[str]", iter(["a"]))

    with pytest.raises(TypeError, match="has no len"):
        embed_with_cache(texts, API_KEY, cache_path=tmp_path / "cache.json")
    assert openai.requests == []


def test_embed_with_cache_keeps_models_apart(
    openai: FakeOpenAI, tmp_path: Path,
) -> None:
    path = tmp_path / "cache.json"
    embed_with_cache(["a"], API_KEY, cache_path=path)

    _vectors, stats = embed_with_cache(["a"], API_KEY, cache_path=path, model="other")

    assert stats["misses"] == 1
    assert openai.requests[-1]["json"]["model"] == "other"


def test_cache_lives_next_to_the_code_not_in_the_working_directory(
    openai: FakeOpenAI,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code = tmp_path / "code"
    work = tmp_path / "work"
    code.mkdir()
    work.mkdir()
    shutil.copy(Path(embeddings.__file__), code / "embeddings.py")
    spec = importlib.util.spec_from_file_location(
        "copied_embeddings", code / "embeddings.py",
    )
    assert spec is not None
    assert spec.loader is not None
    copied = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copied)
    monkeypatch.chdir(work)

    copied.embed_with_cache(["a"], API_KEY)

    assert set(load_cache(code / ".cache" / "embeddings.json")) == {cache_key("a")}
    assert list(work.iterdir()) == []
    assert len(openai.requests) == 1


def test_texts_are_sent_in_batches_of_32(openai: FakeOpenAI, tmp_path: Path) -> None:
    texts = [f"text {n}" for n in range(33)]

    embed_with_cache(texts, API_KEY, cache_path=tmp_path / "cache.json")

    assert [len(request["json"]["input"]) for request in openai.requests] == [32, 1]


def test_an_interrupted_save_keeps_the_old_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    save_cache(path, {"old": [1.0]})
    write_text = Path.write_text

    def interrupted(self: Path, data: str, *_args: object, **_kwargs: object) -> int:
        write_text(self, data[:5], encoding="utf-8")
        raise InterruptedError

    monkeypatch.setattr(Path, "write_text", interrupted)

    with pytest.raises(InterruptedError):
        save_cache(path, {"new": [2.0]})

    monkeypatch.undo()
    assert load_cache(path) == {"old": [1.0]}


@pytest.mark.parametrize("step", ["write_text", "replace"])
def test_an_interrupted_save_leaves_its_file_only_next_to_the_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    for folder in ("work", "home", "temp"):
        (tmp_path / folder).mkdir()
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    cache_dir = tmp_path / "repo" / ".cache"
    real = getattr(Path, step)

    def interrupted(self: Path, *_args: object, **_kwargs: object) -> object:
        if step == "write_text":
            real(self, "{", encoding="utf-8")
        raise InterruptedError

    monkeypatch.setattr(Path, step, interrupted)

    with pytest.raises(InterruptedError):
        save_cache(cache_dir / "embeddings.json", {"a": [1.0]})

    monkeypatch.undo()
    written = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert written
    assert {path.parent for path in written} == {cache_dir}
