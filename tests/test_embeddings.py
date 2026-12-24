import errno
import hashlib
import json
import math
import os
import tempfile
from itertools import count
from pathlib import Path
from urllib.request import getproxies_environment
lazy from collections.abc import Callable, Iterator, Sequence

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
    OCCUPANTS,
    FakeOpenAI,
    embedding_response,
    fake_vector,
    fill_the_disk,
    folder_that_puts_a_file_at_the_path_limit,
    hide_attributes_of_folders,
    key_fragments_in,
    let_another_run_take_the_first_name,
    look_at,
    make_draws_repeat_one_name,
    overlap_the_next_saves,
    refuse_to_replace,
    remove_write_permission,
    umask,
    watch_the_writes,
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
        caller.setattr(
            "httpx._utils.getproxies",
            lambda: getproxies_environment() or {"https": "http://::1:8080"},
        )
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


@pytest.fixture
def cache_in_own_home(tmp_path: Path) -> Iterator[Path]:
    home = tmp_path / "home"
    home.mkdir()
    yield home / ".cache" / "embeddings.json"
    for folder in (home, home / ".cache"):
        if folder.exists():
            folder.chmod(0o700)


def link_to_a_missing_folder(cache: Path) -> None:
    missing = cache.parent.with_name("missing")
    cache.parent.symlink_to(missing, target_is_directory=True)


def folder_without_write_permission(cache: Path) -> None:
    cache.parent.mkdir()
    remove_write_permission(cache.parent)


def folder_that_cannot_be_made(cache: Path) -> None:
    remove_write_permission(cache.parent.parent)


@pytest.mark.parametrize(
    "spoil",
    [
        link_to_a_missing_folder,
        folder_without_write_permission,
        folder_that_cannot_be_made,
    ],
)
def test_a_cache_that_cannot_be_saved_stops_embed_before_any_request(
    openai: FakeOpenAI, cache_in_own_home: Path, spoil: Callable[[Path], None],
) -> None:
    spoil(cache_in_own_home)

    with pytest.raises(EmbeddingError) as caught:
        embed_with_cache(["a"], API_KEY, cache_path=cache_in_own_home)

    assert str(caught.value) == f"cachen '{cache_in_own_home}' kunde inte skrivas"
    assert openai.requests == []


def test_a_cache_the_system_refuses_to_replace_stops_embed_before_any_request(
    openai: FakeOpenAI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    path.write_text("{}", encoding="utf-8")
    refuse_to_replace(monkeypatch, path)

    with pytest.raises(EmbeddingError) as caught:
        embed_with_cache(["a"], API_KEY, cache_path=path)

    assert str(caught.value) == f"cachen '{path}' kunde inte skrivas"
    assert openai.requests == []
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_text(encoding="utf-8") == "{}"


LEFTOVERS: dict[str, Callable[[Path], None]] = {
    "folder": lambda path: path.mkdir(),
    "read-only-file": lambda path: path.touch(0o400),
    "write-only-file": lambda path: path.touch(0o200),
    "link-to-a-missing-file": lambda path: path.symlink_to("missing"),
    "link-to-a-missing-folder": lambda path: path.symlink_to("missing/file"),
    "link-to-the-cache": lambda path: path.symlink_to("cache.json"),
    "link-to-another-file": lambda path: path.symlink_to("someone-elses"),
}


@pytest.mark.parametrize("mask", [0o022, 0o200], ids=["umask-022", "umask-200"])
@pytest.mark.parametrize("leave", LEFTOVERS.values(), ids=LEFTOVERS)
def test_what_an_older_version_left_at_its_temporary_file_does_not_matter(
    openai: FakeOpenAI, tmp_path: Path, leave: Callable[[Path], None], mask: int,
) -> None:
    path = tmp_path / "cache.json"
    someone_elses = tmp_path / "someone-elses"
    someone_elses.write_text("a note", encoding="utf-8")
    leave(tmp_path / "cache.json.tmp")

    with umask(mask):
        embed_with_cache(["a", "b"], API_KEY, cache_path=path, batch_size=1)

    assert len(openai.requests) == 2
    assert load_cache(path) == {cache_key(text): fake_vector(text) for text in "ab"}
    assert someone_elses.read_text(encoding="utf-8") == "a note"


@pytest.mark.usefixtures("openai")
def test_the_longest_path_that_a_save_of_the_cache_can_use_does_not_stop_embed(
    tmp_path: Path,
) -> None:
    folder = folder_that_puts_a_file_at_the_path_limit(tmp_path, Path("cache.json.123"))
    path = folder / "cache.json"

    embed_with_cache(["a"], API_KEY, cache_path=path)

    assert load_cache(path) == {cache_key("a"): fake_vector("a")}


def test_a_new_cache_folder_that_hides_its_attributes_does_not_stop_embed(
    openai: FakeOpenAI, cache_in_own_home: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hide_attributes_of_folders(monkeypatch)

    embed_with_cache(["a", "b"], API_KEY, cache_path=cache_in_own_home, batch_size=1)

    assert len(openai.requests) == 2
    assert len(load_cache(cache_in_own_home)) == 2


def test_two_saves_at_the_same_time_both_succeed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    seen: list[object] = []

    def other_save() -> None:
        save_cache(path, {"other": VECTOR})
        seen.append(load_cache(path))

    overlap_the_next_saves(monkeypatch, tmp_path, other_save)
    save_cache(path, {"own": VECTOR})
    seen.append(load_cache(path))

    assert seen == [{"other": VECTOR}, {"own": VECTOR}]
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("occupy", OCCUPANTS.values(), ids=OCCUPANTS)
def test_embed_leaves_a_file_that_was_there(
    openai: FakeOpenAI,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    occupy: Callable[[Path], object],
) -> None:
    folder = tmp_path / "notes"
    folder.mkdir()
    someone_elses = tmp_path / "someone-elses"
    someone_elses.write_text("a note", encoding="utf-8")
    occupy(make_draws_repeat_one_name(monkeypatch, folder / "v", times=1))
    before = look_at(folder)

    embed_with_cache(["a", "b"], API_KEY, cache_path=folder / "v", batch_size=1)

    assert len(openai.requests) == 2
    assert set(load_cache(folder / "v")) == {cache_key("a"), cache_key("b")}
    after = look_at(folder)
    del after["v"]
    assert after == before
    assert someone_elses.read_text(encoding="utf-8") == "a note"


def test_a_save_leaves_a_file_that_another_run_makes_right_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    notes = let_another_run_take_the_first_name(monkeypatch, "open")

    save_cache(path, {"a": VECTOR})

    assert load_cache(path) == {"a": VECTOR}
    assert [note.read_text(encoding="utf-8") for note in notes] == ["a note"]


@pytest.mark.parametrize("other_saves_at", [1, 2], ids=["check", "save"])
@pytest.mark.usefixtures("openai")
def test_embed_leaves_the_caches_that_other_runs_save_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other_saves_at: int,
) -> None:
    others = {name: {name: FAKE_ONES} for name in "0123456789abcdef"}
    writes = count(1)

    def let_the_others_save() -> None:
        if next(writes) == other_saves_at:
            for name, cache in others.items():
                save_cache(tmp_path / name, cache)

    watch_the_writes(monkeypatch, tmp_path, let_the_others_save)

    embed_with_cache(["a"], API_KEY, cache_path=tmp_path / "v")

    own = {"v": {cache_key("a"): fake_vector("a")}}
    saved = {path.name: load_cache(path) for path in tmp_path.iterdir()}
    assert saved == others | own


def test_an_unfinished_cache_is_not_at_the_name_of_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    seen: list[bool] = []
    watch_the_writes(monkeypatch, tmp_path, lambda: seen.append(path.exists()))

    save_cache(path, {"a": VECTOR})

    assert seen == [False]


def test_a_name_that_another_run_takes_after_the_save_stays_with_that_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    replace = Path.replace
    taken: list[Path] = []

    def replace_and_let_another_run_take_the_name(self: Path, target: Path) -> Path:
        replaced = replace(self, target)
        self.write_text("another run", encoding="utf-8")
        taken.append(self)
        return replaced

    monkeypatch.setattr(Path, "replace", replace_and_let_another_run_take_the_name)

    save_cache(tmp_path / "cache.json", {"a": VECTOR})

    assert [path.read_text(encoding="utf-8") for path in taken] == ["another run"]


def test_a_save_that_fails_after_the_check_stops_embed_and_keeps_the_last_cache(
    openai: FakeOpenAI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    first = json.dumps({cache_key("a"): fake_vector("a")})
    fill_the_disk(monkeypatch, tmp_path, room=len(first))

    with pytest.raises(EmbeddingError) as caught:
        embed_with_cache(["a", "b", "c"], API_KEY, cache_path=path, batch_size=1)

    assert str(caught.value) == f"cachen '{path}' kunde inte skrivas"
    assert len(openai.requests) == 2
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {cache_key("a"): fake_vector("a")}


def test_a_full_disk_stops_embed_before_any_request_and_leaves_no_file(
    openai: FakeOpenAI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    fill_the_disk(monkeypatch, tmp_path, room=1)

    with pytest.raises(EmbeddingError) as caught:
        embed_with_cache(["a"], API_KEY, cache_path=path)

    assert str(caught.value) == f"cachen '{path}' kunde inte skrivas"
    assert openai.requests == []
    assert list(tmp_path.iterdir()) == []


def test_a_first_request_that_fails_leaves_no_file(
    openai: FakeOpenAI, tmp_path: Path,
) -> None:
    openai.responses.append(error_response(401, None))

    with pytest.raises(EmbeddingError):
        embed_with_cache(["a"], API_KEY, cache_path=tmp_path / "cache.json")

    assert len(openai.requests) == 1
    assert list(tmp_path.iterdir()) == []


def test_a_full_cache_in_a_folder_without_write_permission_is_enough_for_embed(
    openai: FakeOpenAI, cache_in_own_home: Path,
) -> None:
    embed_with_cache(["a"], API_KEY, cache_path=cache_in_own_home)
    openai.requests.clear()
    remove_write_permission(cache_in_own_home.parent)

    vectors, _stats = embed_with_cache(["a"], API_KEY, cache_path=cache_in_own_home)

    assert vectors == [fake_vector("a")]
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


def test_a_failed_save_keeps_the_old_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "cache.json"
    save_cache(path, {"old": VECTOR})
    fill_the_disk(monkeypatch, tmp_path)

    with pytest.raises(OSError, match=os.strerror(errno.ENOSPC)):
        save_cache(path, {"new": [2.0]})

    monkeypatch.undo()
    assert load_cache(path) == {"old": VECTOR}


def test_an_unfinished_save_is_only_next_to_the_cache_and_does_not_stay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    for folder in ("work", "home", "temp"):
        (tmp_path / folder).mkdir()
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    cache_dir = tmp_path / "repo" / ".cache"

    def files() -> list[Path]:
        return [path for path in tmp_path.rglob("*") if path.is_file()]

    unfinished: list[Path] = []

    def interrupted(_self: Path, _target: Path) -> Path:
        unfinished.extend(files())
        raise InterruptedError

    monkeypatch.setattr(Path, "replace", interrupted)

    with pytest.raises(InterruptedError):
        save_cache(cache_dir / "embeddings.json", {"a": [1.0]})

    assert [path.parent for path in unfinished] == [cache_dir]
    assert files() == []


def test_the_saved_cache_gets_the_permissions_of_an_ordinary_new_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "cache.json"
    ordinary = tmp_path / "ordinary"
    ordinary.touch()

    save_cache(path, {"a": VECTOR})

    assert path.stat().st_mode == ordinary.stat().st_mode
