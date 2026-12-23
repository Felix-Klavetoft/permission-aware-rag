import gzip
import json
import logging
from dataclasses import dataclass, field
from typing import Any
lazy from collections.abc import Iterator

import httpcore
import httpx
import pytest

from permission_aware_rag.llm import LLMError, LLMResult, create_message
from tests.conftest import API_KEY, key_fragments_in

INSTRUCTIONS = "Svara bara med citat."
QUESTION = "Hur många semesterdagar har jag?"
CHUNK = "HEMLIG-CHUNK: anställda har 25 semesterdagar"
SCHEMA = {"type": "object", "additionalProperties": False}
SECRETS = f"{API_KEY} {CHUNK}"
GAVE_UP = "gav upp efter 3 försök: "
SPENT = "krediten, betalningen eller utgiftstaket stoppar anropet"
NO_RETRY = "anropet ska inte göras om"
WRONG_SHAPE = "status 200, svaret hade fel form"
REDIRECTED = "status 307, svaret hade fel form"
NESTED = "[" * 200_000 + "]" * 200_000
LONG_NUMBER = "1" * 4301


@dataclass
class FakeAnthropic:
    answers: list[httpx.Response | Exception] = field(
        default_factory=list[httpx.Response | Exception],
    )
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])
    sleeps: list[float] = field(default_factory=list[float])

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if self.answers else answered()
        if isinstance(answer, Exception):
            raise answer
        if answer.is_stream_consumed:
            body = httpx.ByteStream(answer.content)
            return httpx.Response(
                answer.status_code, headers=answer.headers, stream=body,
            )
        return answer


@pytest.fixture
def anthropic(monkeypatch: pytest.MonkeyPatch) -> FakeAnthropic:
    fake = FakeAnthropic()

    def handle_request(
        _transport: httpx.HTTPTransport, request: httpx.Request,
    ) -> httpx.Response:
        return fake.handle_request(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    monkeypatch.setattr("time.sleep", fake.sleeps.append)
    return fake


@pytest.fixture
def answering_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def connect_tcp(
        _backend: httpcore.SyncBackend, *_args: object, **_options: object,
    ) -> httpcore.NetworkStream:
        body = json.dumps(message()).encode()
        head = f"HTTP/1.1 200 OK\r\ncontent-length: {len(body)}\r\n\r\n"
        return httpcore.MockStream([head.encode() + body])

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect_tcp)


def text_block(text: str) -> dict[str, str]:
    return {"type": "text", "text": text}


def message(**changes: object) -> dict[str, object]:
    return {
        "content": [text_block("svar")],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 11, "output_tokens": 7},
    } | changes


def answered(**changes: object) -> httpx.Response:
    return httpx.Response(200, json=message(**changes))


def hyphenated(headers: dict[str, str]) -> dict[str, str]:
    return {name.replace("_", "-"): value for name, value in headers.items()}


def failed(
    status: int, error_code: object = None, **headers: str,
) -> httpx.Response:
    error: dict[str, object] = {"type": SECRETS, "message": SECRETS}
    if error_code is not None:
        error["details"] = {"error_code": error_code}
    return httpx.Response(
        status,
        json={"type": "error", "error": error},
        headers=hyphenated(headers),
    )


class CutOffBody(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield f'{{"error": "{SECRETS}'.encode()
        raise httpx.RemoteProtocolError(SECRETS)


def cut_off(status: int, **headers: str) -> httpx.Response:
    return httpx.Response(status, headers=hyphenated(headers), stream=CutOffBody())


def encoded(
    status: int, body: bytes, encoding: str = "gzip", **headers: str,
) -> httpx.Response:
    names = hyphenated(headers) | {"content-encoding": encoding}
    return httpx.Response(status, headers=names, stream=httpx.ByteStream(body))


PLAIN = json.dumps(message()).encode()
GZIPPED = gzip.compress(PLAIN)
SPENT_BODY = failed(429, "enforced_spend_limit_reached").content
BROKEN_GZIP = [
    SECRETS.encode(),
    b"",
    GZIPPED[:5],
    GZIPPED[:10] + SECRETS.encode(),
    GZIPPED[: len(GZIPPED) // 2],
    GZIPPED[:-8],
    GZIPPED[:-1],
    GZIPPED[:-8] + bytes(8),
]


def ask() -> LLMResult:
    return create_message(INSTRUCTIONS, [QUESTION, CHUNK], SCHEMA, API_KEY)


def assert_sent_unchanged(requests: list[httpx.Request], times: int) -> None:
    sent = [
        (
            request.method,
            str(request.url),
            request.headers["authorization"],
            request.headers["anthropic-version"],
            json.loads(request.content),
        )
        for request in requests
    ]
    body: dict[str, Any] = {
        "model": "claude-haiku-5-5",
        "max_tokens": 4096,
        "system": INSTRUCTIONS,
        "messages": [
            {"role": "user", "content": [text_block(QUESTION), text_block(CHUNK)]},
        ],
        "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
    }
    url = "https://api.anthropic.com/v1/messages"
    assert sent == [("POST", url, f"Bearer {API_KEY}", "2026-10-21", body)] * times


def test_sends_the_instructions_apart_from_the_question_and_the_chunk(
    anthropic: FakeAnthropic,
) -> None:
    anthropic.answers.append(answered())

    ask()

    assert_sent_unchanged(anthropic.requests, 1)
    assert anthropic.requests[0].extensions["timeout"]["read"] == 120
    assert anthropic.requests[0].headers["accept-encoding"] == "gzip"


def test_returns_the_text_the_stop_reason_and_the_tokens(
    anthropic: FakeAnthropic,
) -> None:
    thinking = {"type": "thinking", "thinking": "", "signature": "x"}
    tool = {"type": "tool_use", "id": "x", "name": "x", "text": "nej"}
    blocks = [thinking, text_block("25 "), tool, text_block("dagar")]
    anthropic.answers.append(answered(content=blocks))

    assert ask() == LLMResult(
        text="25 dagar", stop_reason="end_turn", input_tokens=11, output_tokens=7,
    )


@pytest.mark.parametrize(
    "answer",
    [
        *[
            encoded(200, GZIPPED, encoding)
            for encoding in (
                "gzip", "GZIP", "x-gzip", "gzip,", ",gzip", "identity, gzip",
            )
        ],
        *[encoded(200, PLAIN, encoding) for encoding in ("identity", "", ",")],
        encoded(200, gzip.compress(GZIPPED), "gzip, gzip"),
        httpx.Response(
            200,
            headers=[("content-encoding", ""), ("content-encoding", "gzip")],
            stream=httpx.ByteStream(GZIPPED),
        ),
    ],
)
def test_a_whole_body_is_read_through_every_encoding_it_has(
    anthropic: FakeAnthropic, answer: httpx.Response,
) -> None:
    anthropic.answers.append(answer)

    assert ask().text == "svar"

    assert_sent_unchanged(anthropic.requests, 1)


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal", "a_new_reason"])
def test_an_answer_that_stopped_early_keeps_its_stop_reason(
    anthropic: FakeAnthropic, stop_reason: str,
) -> None:
    anthropic.answers.append(answered(content=[], stop_reason=stop_reason))

    result = ask()

    assert (result.text, result.stop_reason) == ("", stop_reason)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        *[(failed(status), f"status {status}") for status in (400, 401, 404, 409)],
        (httpx.Response(403, text=SECRETS), "status 403"),
        (failed(402), f"status 402, {SPENT}"),
        (failed(402, x_should_retry="true"), f"status 402, {SPENT}"),
        (failed(429, "enforced_spend_limit_reached"), f"status 429, {SPENT}"),
        (failed(429, "contract_spend_limit_reached"), f"status 429, {SPENT}"),
        (
            failed(
                429, "enforced_spend_limit_reached", x_should_retry="true",
                retry_after="1",
            ),
            f"status 429, {SPENT}",
        ),
        *[
            (
                failed(status, x_should_retry="false", retry_after="1"),
                f"status {status}, {NO_RETRY}",
            )
            for status in (429, 500, 529)
        ],
        (cut_off(400), "status 400"),
        (cut_off(402), f"status 402, {SPENT}"),
        (cut_off(402, x_should_retry="true"), f"status 402, {SPENT}"),
        (cut_off(429, x_should_retry="false"), f"status 429, {NO_RETRY}"),
        (cut_off(500, x_should_retry="false"), f"status 500, {NO_RETRY}"),
        (cut_off(200, x_should_retry="false"), f"transportfel, {NO_RETRY}"),
        *[
            (encoded(200, body, x_should_retry="false"), f"transportfel, {NO_RETRY}")
            for body in BROKEN_GZIP
        ],
        *[
            (encoded(500, body, x_should_retry="false"), f"status 500, {NO_RETRY}")
            for body in BROKEN_GZIP
        ],
        *[
            (encoded(429, gzip.compress(SPENT_BODY), encoding), f"status 429, {SPENT}")
            for encoding in ("gzip", "gzip,")
        ],
        (httpx.Response(400, text=NESTED), "status 400"),
        (httpx.Response(200, text=SECRETS), WRONG_SHAPE),
        (httpx.Response(200, text=NESTED), WRONG_SHAPE),
        (httpx.Response(200, text=LONG_NUMBER), WRONG_SHAPE),
        (httpx.Response(200, json=[SECRETS]), WRONG_SHAPE),
        (answered(content=SECRETS), WRONG_SHAPE),
        (answered(content=[{"text": SECRETS}]), WRONG_SHAPE),
        (answered(stop_reason=None), WRONG_SHAPE),
        (answered(usage={"input_tokens": 1}), WRONG_SHAPE),
        (answered(usage={"input_tokens": "1", "output_tokens": 1}), WRONG_SHAPE),
        *[
            (
                httpx.Response(307, headers={"location": url}, json=message()),
                REDIRECTED,
            )
            for url in ("https://example.com", "http://x:abc/", "https://xn--/")
        ],
        (cut_off(307, location="/other", x_should_retry="true"), REDIRECTED),
        (httpx.Response(600, json=message()), "status 600, svaret hade fel form"),
    ],
)
def test_a_permanent_failure_fails_at_once_with_only_a_fixed_text(
    anthropic: FakeAnthropic,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    answer: httpx.Response,
    expected: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    anthropic.answers.append(answer)

    with pytest.raises(LLMError) as caught:
        ask()

    assert str(caught.value) == expected
    assert_sent_unchanged(anthropic.requests, 1)
    assert anthropic.sleeps == []
    assert capsys.readouterr() == ("", "")
    assert key_fragments_in(caplog.text) == []
    assert CHUNK not in caplog.text


@pytest.mark.parametrize(
    ("failure", "shown"),
    [
        (failed(429), "status 429"),
        (failed(429, "ramp_limit_exceeded"), "status 429"),
        (failed(429, "enforced_spend_limit_reached_soon"), "status 429"),
        (failed(429, [SECRETS]), "status 429"),
        (failed(429, {SECRETS: SECRETS}), "status 429"),
        (httpx.Response(429, text=SECRETS), "status 429"),
        (httpx.Response(429, json=[SECRETS]), "status 429"),
        (httpx.Response(429, text=NESTED), "status 429"),
        (httpx.Response(429, text=LONG_NUMBER), "status 429"),
        *[(failed(status), f"status {status}") for status in (500, 503, 504, 529)],
        (failed(409, x_should_retry="true"), "status 409"),
        (httpx.ConnectError(SECRETS), "transportfel"),
        (httpx.ReadTimeout(SECRETS), "transportfel"),
        (httpx.RemoteProtocolError(SECRETS), "transportfel"),
        (cut_off(200), "transportfel"),
        *[(encoded(200, body), "transportfel") for body in BROKEN_GZIP],
        (encoded(200, PLAIN, "br"), "transportfel"),
        (encoded(200, GZIPPED, "gzip, br"), "transportfel"),
        (encoded(200, GZIPPED[:-8], "gzip,"), "transportfel"),
        (encoded(200, gzip.compress(GZIPPED[:-8]), "gzip, gzip"), "transportfel"),
        (cut_off(409, x_should_retry="true"), "status 409"),
        (cut_off(429), "status 429"),
        (cut_off(500), "status 500"),
    ],
)
def test_a_transient_failure_is_retried_with_the_same_request(
    anthropic: FakeAnthropic,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    failure: httpx.Response | Exception,
    shown: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    anthropic.answers.extend([failure, answered()])

    assert ask().text == "svar"

    assert_sent_unchanged(anthropic.requests, 2)
    assert anthropic.sleeps == [1]
    assert capsys.readouterr() == ("", f"försök 1/3 misslyckades: {shown}\n")
    assert key_fragments_in(caplog.text) == []
    assert CHUNK not in caplog.text


def test_gives_up_after_three_attempts_with_backoff(
    anthropic: FakeAnthropic, capsys: pytest.CaptureFixture[str],
) -> None:
    anthropic.answers.extend(
        [failed(500), httpx.ReadTimeout(SECRETS), failed(429), answered()],
    )

    with pytest.raises(LLMError) as caught:
        ask()

    assert str(caught.value) == f"{GAVE_UP}status 429"
    assert_sent_unchanged(anthropic.requests, 3)
    assert anthropic.sleeps == [1, 2]
    assert capsys.readouterr().err.splitlines() == [
        "försök 1/3 misslyckades: status 500",
        "försök 2/3 misslyckades: transportfel",
        "försök 3/3 misslyckades: status 429",
    ]


@pytest.mark.parametrize("status", [429, 529])
def test_retry_after_sets_the_wait_within_the_three_attempts(
    anthropic: FakeAnthropic, status: int,
) -> None:
    anthropic.answers.extend(
        [
            failed(status, retry_after="30"),
            failed(status, retry_after="0.5"),
            failed(status, retry_after="0"),
            answered(),
        ],
    )

    with pytest.raises(LLMError, match=f"^{GAVE_UP}status {status}$"):
        ask()

    assert anthropic.sleeps == [30, 0.5]


@pytest.mark.parametrize(
    "answer",
    [
        *[cut_off(status, retry_after="30") for status in (200, 429, 500)],
        encoded(200, GZIPPED[:-8], retry_after="30"),
    ],
)
def test_retry_after_is_followed_when_the_body_is_cut_off(
    anthropic: FakeAnthropic, answer: httpx.Response,
) -> None:
    anthropic.answers.extend([answer, answered()])

    ask()

    assert anthropic.sleeps == [30]


@pytest.mark.parametrize(
    "retry_after",
    ["", "-1", "nan", "inf", "1e3", "9" * 10, "Wed, 23 Dec 2026 07:28:00 GMT"],
)
def test_a_retry_after_that_is_not_a_number_of_seconds_gives_the_backoff(
    anthropic: FakeAnthropic, retry_after: str,
) -> None:
    anthropic.answers.extend([failed(429, retry_after=retry_after), answered()])

    ask()

    assert anthropic.sleeps == [1]


def test_a_text_that_cannot_be_sent_fails_before_any_request(
    anthropic: FakeAnthropic,
) -> None:
    with pytest.raises(LLMError) as caught:
        create_message(INSTRUCTIONS, ["\ud800"], SCHEMA, API_KEY)

    assert str(caught.value) == "texten har tecken som inte går att skicka"
    assert anthropic.requests == []


@pytest.mark.usefixtures("answering_network")
def test_a_key_that_is_sent_is_not_in_the_debug_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    assert ask().text == "svar"

    assert "httpcore.http11" in {record.name for record in caplog.records}
    assert key_fragments_in(caplog.text) == []


@pytest.mark.usefixtures("answering_network")
@pytest.mark.parametrize(
    "api_key",
    [
        *[API_KEY + end for end in ("\n", "\r\n", " ", "\t", "\0", "å")],
        "\n" + API_KEY,
        f"{API_KEY}\r\nx-injected: {API_KEY}",
        "",
    ],
)
def test_a_key_with_an_illegal_character_is_not_sent_or_logged(
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    api_key: str,
) -> None:
    caplog.set_level(logging.DEBUG)

    with pytest.raises(LLMError) as caught:
        create_message(INSTRUCTIONS, [CHUNK], SCHEMA, api_key)

    assert key_fragments_in(caplog.text) == []
    assert caplog.records == []
    assert str(caught.value) == "nyckeln är tom eller har otillåtna tecken"
    assert capsys.readouterr() == ("", "")
