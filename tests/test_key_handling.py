import json
import logging
import re
import runpy
import traceback
from dataclasses import dataclass, field
from functools import partial
from typing import override
lazy from collections.abc import Callable
lazy from pathlib import Path

import httpcore
import pytest

from permission_aware_rag.embeddings import EmbeddingError, embed_texts
from permission_aware_rag.llm import LLMError, create_message
from tests.conftest import API_KEY, ROOT, key_fragments_in, no_sleep

TEXT = "HEMLIG-CHUNK"
AUTHORIZATION = re.compile(rb"^authorization: (.*)\r$", re.IGNORECASE | re.MULTILINE)


@dataclass
class Client:
    call: Callable[[str], object]
    error: type[Exception]
    host: str
    answer: dict[str, object]


CLIENTS = {
    "src/permission_aware_rag/embeddings.py": Client(
        partial(embed_texts, [TEXT]),
        EmbeddingError,
        "api.openai.com",
        {
            "data": [{"index": 0, "embedding": [1.0] * 1536}],
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        },
    ),
    "src/permission_aware_rag/llm.py": Client(
        partial(create_message, TEXT, [TEXT], {}),
        LLMError,
        "api.anthropic.com",
        {
            "content": [],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
    ),
}
PLACES = ("traceback", "output", "log")
LENGTH_AND_BODY = "content-length: 2\r\n\r\n{}"
ANSWERS_WITH_THE_KEY = {
    "status-line": f"HTTP/1.1 401 {API_KEY}\r\n{LENGTH_AND_BODY}",
    "header": f"HTTP/1.1 401 X\r\nx-key: {API_KEY}\r\n{LENGTH_AND_BODY}",
    "broken-status-line": f"HTTP/1.1 abc {API_KEY}\r\n{LENGTH_AND_BODY}",
    "broken-header": f"HTTP/1.1 401 X\r\n{API_KEY}\r\n{LENGTH_AND_BODY}",
    "broken-chunk": (
        f"HTTP/1.1 401 X\r\ntransfer-encoding: chunked\r\n\r\n{API_KEY}\r\n"
    ),
}


def http(status: int, body: object) -> bytes:
    content = json.dumps(body).encode()
    head = f"HTTP/1.1 {status} X\r\ncontent-length: {len(content)}\r\n\r\n"
    return head.encode() + content


@dataclass(repr=False)
class Connection(httpcore.NetworkStream):
    host: str
    port: int
    answer: bytes | Exception
    written: bytes = b""

    @override
    def start_tls(self, *_args: object, **_options: object) -> httpcore.NetworkStream:
        return self

    @override
    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.written += buffer

    @override
    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    @override
    def close(self) -> None:
        return None

    @property
    def request(self) -> tuple[str, int, list[bytes]]:
        return self.host, self.port, AUTHORIZATION.findall(self.written)


@dataclass
class Network:
    answers: list[bytes | Exception] = field(default_factory=list[bytes | Exception])
    connections: list[Connection] = field(default_factory=list[Connection])


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> Network:
    network = Network()

    def connect_tcp(
        _backend: httpcore.SyncBackend, host: str, port: int, **_options: object,
    ) -> Connection:
        connection = Connection(host, port, network.answers.pop(0))
        network.connections.append(connection)
        return connection

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect_tcp)
    monkeypatch.setattr("time.sleep", no_sleep)
    monkeypatch.setenv("no_proxy", "*")
    return network


@dataclass
class Shown:
    caplog: pytest.LogCaptureFixture
    capsys: pytest.CaptureFixture[str]

    def places_with_secrets(self, error: Exception) -> set[str]:
        texts = (
            "".join(traceback.format_exception(error, limit=0)),
            "".join(self.capsys.readouterr()),
            self.caplog.text,
        )
        return {
            place
            for place, text in zip(PLACES, texts, strict=True)
            if key_fragments_in(text) or TEXT in text
        }


@pytest.fixture
def shown(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str],
) -> Shown:
    for logger in (None, "httpx", "httpcore.http11"):
        caplog.set_level(logging.DEBUG, logger)
    return Shown(caplog, capsys)


@pytest.mark.parametrize(
    "failure",
    [http(429, {}), http(500, {}), b"", httpcore.ReadTimeout("slow")],
    ids=["429", "500", "no-answer", "timeout"],
)
@pytest.mark.parametrize("client", CLIENTS.values(), ids=CLIENTS)
def test_every_retry_sends_the_same_key_to_the_same_host(
    network: Network, client: Client, failure: bytes | Exception,
) -> None:
    network.answers.extend([failure, failure, http(200, client.answer)])

    client.call(API_KEY)

    assert [connection.request for connection in network.connections] == [
        (client.host, 443, [f"Bearer {API_KEY}".encode()]),
    ] * 3


@pytest.mark.parametrize("status", [200, 401, 429, 500])
@pytest.mark.parametrize(
    "body",
    [f"{API_KEY} {TEXT}", {"error": {"code": API_KEY, "message": TEXT}}],
    ids=["text", "error"],
)
@pytest.mark.parametrize("client", CLIENTS.values(), ids=CLIENTS)
def test_a_failure_shows_neither_the_key_nor_the_body(
    network: Network, shown: Shown, client: Client, status: int, body: object,
) -> None:
    network.answers.extend([http(status, body)] * 3)

    with pytest.raises(client.error) as caught:
        client.call(API_KEY)

    assert "httpcore.http11" in {record.name for record in shown.caplog.records}
    assert shown.places_with_secrets(caught.value) == set()


@pytest.mark.parametrize(
    "answer", ANSWERS_WITH_THE_KEY.values(), ids=ANSWERS_WITH_THE_KEY,
)
@pytest.mark.parametrize("client", CLIENTS.values(), ids=CLIENTS)
def test_a_key_that_the_server_repeats_outside_the_body_is_not_shown(
    network: Network, shown: Shown, client: Client, answer: str,
) -> None:
    network.answers.extend([answer.encode()] * 3)

    with pytest.raises(client.error) as caught:
        client.call(API_KEY)

    assert "httpcore.http11" in {record.name for record in shown.caplog.records}
    assert shown.places_with_secrets(caught.value) == set()


@pytest.mark.parametrize(
    "ending",
    ["\n", " ", "\r\nx: y", "å"],
    ids=["newline", "space", "header", "outside-ascii"],
)
@pytest.mark.parametrize("client", CLIENTS.values(), ids=CLIENTS)
def test_a_key_that_cannot_be_a_header_is_not_shown(
    network: Network, shown: Shown, client: Client, ending: str,
) -> None:
    network.answers.extend([http(200, client.answer)] * 3)

    with pytest.raises(client.error) as caught:
        client.call(API_KEY + ending)

    assert shown.places_with_secrets(caught.value) == set()


@pytest.mark.parametrize("client", CLIENTS.values(), ids=CLIENTS)
def test_the_fake_network_ignores_the_proxy_of_the_computer(
    monkeypatch: pytest.MonkeyPatch, network: Network, client: Client,
) -> None:
    monkeypatch.setenv("https_proxy", "http://proxy.example:8080")
    network.answers.append(http(200, client.answer))

    client.call(API_KEY)

    assert [connection.host for connection in network.connections] == [client.host]


@pytest.mark.parametrize(
    ("message", "places"),
    [("", set[str]()), (API_KEY, {"traceback"})],
    ids=["path", "key"],
)
def test_a_traceback_is_searched_for_the_key_but_not_its_file_paths(
    tmp_path: Path, shown: Shown, message: str, places: set[str],
) -> None:
    script = tmp_path / "www" / "app.py"
    script.parent.mkdir()
    script.write_text("raise RuntimeError(message)", encoding="utf-8")

    with pytest.raises(RuntimeError) as caught:
        runpy.run_path(str(script), {"message": message})

    assert shown.places_with_secrets(caught.value) == places


def test_only_the_clients_here_and_the_log_filter_name_httpx() -> None:
    package = ROOT / "src" / "permission_aware_rag"
    modules = [*ROOT.glob("*.py"), *package.rglob("*.py")]

    assert CLIENTS.keys() | {"src/permission_aware_rag/__init__.py"} == {
        module.relative_to(ROOT).as_posix()
        for module in modules
        if "httpx" in module.read_text(encoding="utf-8")
    }
