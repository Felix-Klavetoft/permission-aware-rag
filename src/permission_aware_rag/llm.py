import gzip
import re
import sys
import time
import zlib
from dataclasses import dataclass
from http import HTTPStatus
lazy from collections.abc import Mapping, Sequence

import httpx
from pydantic import BaseModel, ValidationError

from permission_aware_rag.console import write_line

ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
LLM_MODEL = "claude-haiku-5-5"
MAX_TOKENS = 4096
MAX_ATTEMPTS = 3
TIMEOUT_SECONDS = 120.0
SPEND_LIMIT_CODES = ("contract_spend_limit_reached", "enforced_spend_limit_reached")
GZIP_CODINGS = ("gzip", "x-gzip")
KEY_SHAPE = re.compile(r"[!-~]+")
RETRY_AFTER_SHAPE = re.compile(r"[0-9]{1,9}(\.[0-9]{1,9})?")


class ContentBlock(BaseModel):
    type: str
    text: str = ""


class LLMUsage(BaseModel):
    input_tokens: int
    output_tokens: int


class LLMResponse(BaseModel):
    content: list[ContentBlock]
    stop_reason: str
    usage: LLMUsage


class ErrorDetails(BaseModel):
    error_code: str


class ErrorBody(BaseModel):
    details: ErrorDetails


class ErrorResponse(BaseModel):
    error: ErrorBody


@dataclass(slots=True, kw_only=True)
class LLMResult:
    text: str
    stop_reason: str
    input_tokens: int
    output_tokens: int


class LLMError(Exception):
    pass


def _wrong_shape(response: httpx.Response) -> LLMError:
    return LLMError(f"status {response.status_code}, svaret hade fel form")


def _reject_unexpected_status(response: httpx.Response) -> None:
    if not (response.is_success or response.is_error):
        raise _wrong_shape(response)


def _unpack(body: bytes, codings: Sequence[str]) -> bytes | None:
    for coding in codings:
        if coding in ("", "identity"):
            continue
        if coding not in GZIP_CODINGS or not body:
            return None
        try:
            body = gzip.decompress(body)
        except (EOFError, gzip.BadGzipFile, zlib.error):
            return None
    return body


def _read_body(response: httpx.Response) -> bytes | None:
    try:
        body = b"".join(response.iter_raw())
    except httpx.RequestError:
        return None
    codings = response.headers.get_list("content-encoding", split_commas=True)
    return _unpack(body, [coding.lower() for coding in codings])


def _spend_limit_reached(response: httpx.Response, body: bytes | None) -> bool:
    if response.status_code == HTTPStatus.PAYMENT_REQUIRED:
        return True
    try:
        parsed = ErrorResponse.model_validate_json(body or b"")
    except ValidationError:
        return False
    return parsed.error.details.error_code in SPEND_LIMIT_CODES


def _retryable_failure(response: httpx.Response, body: bytes | None) -> str:
    failure = f"status {response.status_code}" if response.is_error else "transportfel"
    if _spend_limit_reached(response, body):
        msg = f"{failure}, krediten, betalningen eller utgiftstaket stoppar anropet"
        raise LLMError(msg)
    should_retry = response.headers.get("x-should-retry")
    if should_retry == "false":
        msg = f"{failure}, anropet ska inte göras om"
        raise LLMError(msg)
    if (
        should_retry == "true"
        or response.status_code == HTTPStatus.TOO_MANY_REQUESTS
        or not response.is_client_error
    ):
        return failure
    raise LLMError(failure)


def _seconds_to_wait(response: httpx.Response, backoff: float) -> float:
    retry_after = response.headers.get("retry-after", "")
    return float(retry_after) if RETRY_AFTER_SHAPE.fullmatch(retry_after) else backoff


def _parse_result(response: httpx.Response, body: bytes) -> LLMResult:
    try:
        parsed = LLMResponse.model_validate_json(body, strict=True)
    except ValidationError:
        raise _wrong_shape(response) from None
    return LLMResult(
        text="".join(block.text for block in parsed.content if block.type == "text"),
        stop_reason=parsed.stop_reason,
        input_tokens=parsed.usage.input_tokens,
        output_tokens=parsed.usage.output_tokens,
    )


def check_key(api_key: str) -> None:
    if not KEY_SHAPE.fullmatch(api_key):
        msg = "nyckeln är tom eller har otillåtna tecken"
        raise LLMError(msg)


def create_message(
    system: str, parts: Sequence[str], schema: Mapping[str, object], api_key: str,
) -> LLMResult:
    check_key(api_key)
    headers = {
        "Accept-Encoding": "gzip",
        "Authorization": f"Bearer {api_key}",
        "anthropic-version": ANTHROPIC_VERSION,
    }
    content = [{"type": "text", "text": part} for part in parts]
    body = {
        "model": LLM_MODEL,
        "max_tokens": MAX_TOKENS,
        "system": system,
        "messages": [{"role": "user", "content": content}],
        "output_config": {"format": {"type": "json_schema", "schema": schema}},
    }
    last_failure = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        wait = 2.0 ** (attempt - 1)
        try:
            with (
                httpx.Client(
                    event_hooks={"response": [_reject_unexpected_status]},
                    timeout=TIMEOUT_SECONDS,
                ) as client,
                client.stream(
                    "POST",
                    ANTHROPIC_MESSAGES_URL,
                    headers=headers,
                    json=body,
                ) as response,
            ):
                answer = _read_body(response)
        except UnicodeEncodeError:
            msg = "texten har tecken som inte går att skicka"
            raise LLMError(msg) from None
        except httpx.RequestError:
            last_failure = "transportfel"
        else:
            if response.is_success and answer is not None:
                return _parse_result(response, answer)
            last_failure = _retryable_failure(response, answer)
            wait = _seconds_to_wait(response, wait)

        write_line(
            f"försök {attempt}/{MAX_ATTEMPTS} misslyckades: {last_failure}",
            sys.stderr,
        )
        if attempt < MAX_ATTEMPTS:
            time.sleep(wait)

    msg = f"gav upp efter {MAX_ATTEMPTS} försök: {last_failure}"
    raise LLMError(msg)
