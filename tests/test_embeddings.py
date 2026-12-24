import hashlib
import json
import math
import tempfile
from pathlib import Path
lazy from collections.abc import Iterator, Sequence

import httpx
import pytest

from permission_aware_rag.embeddings import (
    EMBEDDING_MODEL,
    OPENAI_EMBEDDINGS_URL,
    PERMANENT_429_CODES,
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
    FAKE_DIMENSIONS,
    NESTED_LISTS,
    FakeOpenAI,
    embedding_response,
    fake_vector,
    key_fragments_in,
)

VECTOR = [1.0] * 1536
FAKE_ONES = [1.0] * FAKE_DIMENSIONS


class FakeNetwork:
    def __init__(self) -> None:
        self.answers: list[httpx.Response] = []
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> FakeNetwork:
    fake = FakeNetwork()

    def answer(
        _transport: httpx.HTTPTransport, request: httpx.Request,
    ) -> httpx.Response:
        fake.requests.append(request)
        return fake.answers.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", answer)
    monkeypatch.setattr("time.sleep", fake.sleeps.append)
    return fake


def error_response(status: int, code: object) -> httpx.Response:
    body = {"error": {"code": code, "message": f"Incorrect API key {API_KEY}"}}
    return httpx.Response(status, json=body)


def answer_with(*vectors: Sequence[object]) -> dict[str, object]:
    data = [
        {"index": index, "embedding": vector} for index, vector in enumerate(vectors)
    ]
    return {"data": data, "usage": {"prompt_tokens": 3, "total_tokens": 3}}


def answer_with_indexes(*indexes: object) -> httpx.Response:
    data = [{"index": index, "embedding": FAKE_ONES} for index in indexes]
    usage = {"prompt_tokens": 3, "total_tokens": 3}
    return httpx.Response(200, json={"data": data, "usage": usage})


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


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (embedding_response(["a"]), "fick 1 vektorer för 2 texter"),
        *[
            (
                answer_with_indexes(*indexes),
                "status 200, svaret hade dubbla eller saknade index",
            )
            for indexes in [(0, 0), (1, 1), (1, 2), (0, 2), (-1, 0)]
        ],
        *[
            (answer_with_indexes(*indexes), "status 200, svaret hade fel form (2 fel)")
            for indexes in [(True, False), ("1", "0"), (1.0, 0.0)]
        ],
        (httpx.Response(200, content=b"<html>"), "status 200, svaret var inte JSON"),
        (
            httpx.Response(200, json={"data": API_KEY}),
            "status 200, svaret hade fel form (2 fel)",
        ),
        (
            httpx.Response(200, json=answer_with(FAKE_ONES, FAKE_ONES[1:])),
            "status 200, svaret hade fel form (1 fel)",
        ),
        *[
            (error_response(429, code), f"status 429, kod {code}")
            for code in sorted(PERMANENT_429_CODES)
        ],
        (error_response(401, "invalid_api_key"), "status 401, kod invalid_api_key"),
        (error_response(401, "a" * 64), f"status 401, kod {'a' * 64}"),
        (error_response(400, None), "status 400, kod None"),
        (httpx.Response(400, text=NESTED_LISTS), "status 400, kod None"),
        (httpx.Response(200, text=NESTED_LISTS), "status 200, svaret var inte JSON"),
        (
            httpx.Response(401, json={"error": {"message": API_KEY}}),
            "status 401, kod None",
        ),
        (httpx.Response(403, content=b"forbidden"), "status 403, kod None"),
        *[
            (error_response(401, code), "status 401, kod dold")
            for code in [
                API_KEY,
                f"Incorrect API key provided: {API_KEY}",
                {"key": API_KEY},
                [API_KEY],
                "x" * 65,
                "Invalid_Api_Key",
                "",
                0,
                7,
                False,
                True,
                {},
                [],
            ]
        ],
    ],
)
def test_a_permanent_failure_fails_at_once_without_the_key_or_the_body(
    openai: FakeOpenAI,
    response: httpx.Response,
    message: str,
) -> None:
    openai.responses.append(response)

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a", "b"], API_KEY)

    assert str(caught.value) == message
    assert key_fragments_in(str(caught.value)) == []
    assert len(openai.requests) == 1


@pytest.mark.parametrize(
    "failure",
    [
        error_response(429, "rate_limit_exceeded"),
        httpx.Response(429, json={"error": {"code": [API_KEY]}}),
        httpx.Response(429, json={"error": {"code": {"key": API_KEY}}}),
        error_response(500, None),
        httpx.Response(503, content=b""),
        httpx.Response(503, text=NESTED_LISTS),
        httpx.ConnectError("refused"),
        httpx.DecodingError("incorrect header check"),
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


def damaged_answer(status: int, headers: dict[str, str]) -> httpx.Response:
    sent = [(name.encode(), value.encode()) for name, value in headers.items()]
    return httpx.Response(status, headers=sent, stream=httpx.ByteStream(b"not gzip"))


@pytest.mark.parametrize(
    ("status", "headers", "error"),
    [
        (200, {"Content-Encoding": "gzip"}, "DecodingError"),
        (302, {"Location": "http://x:abc/"}, "RemoteProtocolError"),
    ],
)
def test_a_damaged_answer_is_retried_and_then_gives_a_short_error(
    network: FakeNetwork,
    capsys: pytest.CaptureFixture[str],
    status: int,
    headers: dict[str, str],
    error: str,
) -> None:
    network.answers.extend(damaged_answer(status, headers) for _ in range(3))

    with pytest.raises(EmbeddingError, match=rf"^gav upp efter 3 försök: {error}$"):
        embed_texts(["a"], API_KEY)

    assert capsys.readouterr().err.splitlines() == [
        f"försök {attempt}/3 misslyckades: {error}" for attempt in (1, 2, 3)
    ]
    assert [str(request.url) for request in network.requests] == [
        OPENAI_EMBEDDINGS_URL,
    ] * 3


def assert_stops_at_once(
    network: FakeNetwork, capsys: pytest.CaptureFixture[str], error: str,
) -> None:
    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a"], API_KEY)

    assert str(caught.value) == (
        f"anropet avbröts med {error}, "
        "kontrollera inställningarna för proxy och certifikat"
    )
    assert capsys.readouterr().err == ""
    assert network.sleeps == []


@pytest.mark.parametrize(
    ("headers", "error"),
    [
        ({"Location": "https://xn--/"}, "IDNAError"),
        ({"Location": "xn--::1"}, "InvalidURL"),
        ({"Location": ":https://["}, "ValueError"),
        ({"Location": "/", "Set-Cookie": "a=ö; Path=/"}, "UnicodeEncodeError"),
    ],
)
def test_a_redirect_that_httpx_cannot_prepare_fails_at_once(
    network: FakeNetwork,
    capsys: pytest.CaptureFixture[str],
    headers: dict[str, str],
    error: str,
) -> None:
    network.answers.append(damaged_answer(302, headers))

    assert_stops_at_once(network, capsys, error)

    assert len(network.requests) == 1


@pytest.fixture(scope="class")
def settings_of_the_caller() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as caller:
        caller.setenv("NO_PROXY", "*")
        caller.setenv("https_proxy", "http://proxy.example:8080")
        caller.setenv("SSL_CERT_FILE", "missing-for-the-caller.pem")
        yield


@pytest.mark.usefixtures("settings_of_the_caller")
@pytest.mark.parametrize(
    ("setting", "error"),
    [
        (("HTTPS_PROXY", "http://user:password@127.0.0.1:bad"), "InvalidURL"),
        (("HTTPS_PROXY", "ftp://user:password@127.0.0.1:1"), "ValueError"),
        (("HTTPS_PROXY", "socks5://user:password@127.0.0.1:1"), "ImportError"),
        (("SSL_CERT_FILE", "missing.pem"), "FileNotFoundError"),
    ],
)
def test_a_setting_that_httpx_cannot_use_fails_at_once_before_any_request(
    network: FakeNetwork,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setting: tuple[str, str],
    error: str,
) -> None:
    monkeypatch.setenv(*setting)

    assert_stops_at_once(network, capsys, error)

    assert network.requests == []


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
    save_cache(path, {"k": VECTOR})
    assert load_cache(path) == {"k": VECTOR}
    assert json.loads(path.read_text(encoding="utf-8")) == {"k": VECTOR}
    assert [item.name for item in path.parent.iterdir()] == ["cache.json"]


def store_and_answer(openai: FakeOpenAI, path: Path, element: object) -> None:
    vector = [element] * FAKE_DIMENSIONS
    path.write_text(json.dumps({"k": vector}), encoding="utf-8")
    body = json.dumps(answer_with(vector))
    openai.responses.append(httpx.Response(200, content=body.encode()))


@pytest.mark.parametrize("element", [1.0, 1, -0.5, 1e-30])
def test_a_vector_of_numbers_is_accepted_from_the_cache_and_from_openai(
    openai: FakeOpenAI, tmp_path: Path, element: float,
) -> None:
    path = tmp_path / "cache.json"
    store_and_answer(openai, path, element)

    vectors, _tokens = embed_texts(["a"], API_KEY)

    assert vectors == [[element] * FAKE_DIMENSIONS]
    assert load_cache(path) == {"k": vectors[0]}


@pytest.mark.parametrize(
    "element",
    [
        True,
        "1.0",
        None,
        [1.0],
        0,
        math.nan,
        math.inf,
        pytest.param(1e200, id="sum-of-squares-too-large"),
        pytest.param(10**400, id="too-large-for-a-float"),
    ],
)
def test_an_unusable_vector_is_rejected_from_the_cache_and_from_openai(
    openai: FakeOpenAI, tmp_path: Path, element: object,
) -> None:
    path = tmp_path / "cache.json"
    store_and_answer(openai, path, element)

    with pytest.raises(EmbeddingError) as caught:
        embed_texts(["a"], API_KEY)

    assert str(caught.value) == "status 200, svaret hade fel form (1 fel)"
    assert load_cache(path) == {}


def test_only_a_vector_of_1536_numbers_is_loaded(tmp_path: Path) -> None:
    path = tmp_path / "cache.json"
    save_cache(path, {str(size): [1.0] * size for size in (8, 1535, 1536, 1537)})

    assert load_cache(path) == {"1536": [1.0] * 1536}


def test_a_cache_file_the_json_reader_cannot_read_counts_as_empty(
    tmp_path: Path,
) -> None:
    path = tmp_path / "cache.json"
    path.write_text(NESTED_LISTS, encoding="utf-8")

    assert load_cache(path) == {}


def test_a_folder_as_cache_stops_embed_before_any_request(
    openai: FakeOpenAI, tmp_path: Path,
) -> None:
    with pytest.raises(EmbeddingError) as caught:
        embed_with_cache(["a"], API_KEY, cache_path=tmp_path)

    assert str(caught.value) == f"cachen '{tmp_path}' kunde inte läsas"
    assert openai.requests == []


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


@pytest.mark.parametrize("indexes", [(1, 2), (True, False)])
def test_embed_with_cache_saves_nothing_from_an_answer_with_wrong_indexes(
    openai: FakeOpenAI, tmp_path: Path, indexes: tuple[int, int],
) -> None:
    path = tmp_path / "cache.json"
    openai.responses.extend(
        [embedding_response(["a", "b"]), answer_with_indexes(*indexes)],
    )

    with pytest.raises(EmbeddingError):
        embed_with_cache(["a", "b", "c", "d"], API_KEY, cache_path=path, batch_size=2)

    assert set(load_cache(path)) == {cache_key("a"), cache_key("b")}


def test_embed_with_cache_keeps_models_apart(
    openai: FakeOpenAI, tmp_path: Path,
) -> None:
    path = tmp_path / "cache.json"
    embed_with_cache(["a"], API_KEY, cache_path=path)

    _vectors, stats = embed_with_cache(["a"], API_KEY, cache_path=path, model="other")

    assert stats["misses"] == 1
    assert openai.requests[-1]["json"]["model"] == "other"


def test_texts_are_sent_in_batches_of_32(openai: FakeOpenAI, tmp_path: Path) -> None:
    texts = [f"text {n}" for n in range(33)]

    embed_with_cache(texts, API_KEY, cache_path=tmp_path / "cache.json")

    assert [len(request["json"]["input"]) for request in openai.requests] == [32, 1]


def test_an_interrupted_save_keeps_the_old_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    save_cache(path, {"old": VECTOR})
    write_text = Path.write_text

    def interrupted(self: Path, data: str, *_args: object, **_kwargs: object) -> int:
        write_text(self, data[:5], encoding="utf-8")
        raise InterruptedError

    monkeypatch.setattr(Path, "write_text", interrupted)

    with pytest.raises(InterruptedError):
        save_cache(path, {"new": [2.0]})

    monkeypatch.undo()
    assert load_cache(path) == {"old": VECTOR}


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
