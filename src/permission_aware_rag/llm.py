import re
import sys
import time
from dataclasses import dataclass
from http import HTTPStatus
lazy from collections.abc import Sequence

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


def _spend_limit_reached(response: httpx.Response) -> bool:
    if response.status_code == HTTPStatus.PAYMENT_REQUIRED:
        return True
    try:
        parsed = ErrorResponse.model_validate_json(response.content)
    except ValidationError:
        return False
    return parsed.error.details.error_code in SPEND_LIMIT_CODES


def _retryable_failure(response: httpx.Response) -> str | None:
    if not response.is_error:
        return None
    failure = f"status {response.status_code}"
    if _spend_limit_reached(response):
        msg = f"{failure}, krediten, betalningen eller utgiftstaket stoppar anropet"
        raise LLMError(msg)
    should_retry = response.headers.get("x-should-retry")
    if should_retry == "false":
        msg = f"{failure}, anropet ska inte göras om"
        raise LLMError(msg)
    if (
        should_retry == "true"
        or response.status_code == HTTPStatus.TOO_MANY_REQUESTS
        or response.is_server_error
    ):
        return failure
    raise LLMError(failure)


def _seconds_to_wait(response: httpx.Response, backoff: float) -> float:
    retry_after = response.headers.get("retry-after", "")
    return float(retry_after) if RETRY_AFTER_SHAPE.fullmatch(retry_after) else backoff


def _parse_result(response: httpx.Response) -> LLMResult:
    try:
        parsed = LLMResponse.model_validate_json(response.content, strict=True)
    except ValidationError:
        msg = f"status {response.status_code}, svaret hade fel form"
        raise LLMError(msg) from None
    return LLMResult(
        text="".join(block.text for block in parsed.content if block.type == "text"),
        stop_reason=parsed.stop_reason,
        input_tokens=parsed.usage.input_tokens,
        output_tokens=parsed.usage.output_tokens,
    )


def create_message(system: str, parts: Sequence[str], api_key: str) -> LLMResult:
    if not KEY_SHAPE.fullmatch(api_key):
        msg = "nyckeln är tom eller har otillåtna tecken"
        raise LLMError(msg)
    headers = {
        "Authorization": f"Bearer {api_key}",
        "anthropic-version": ANTHROPIC_VERSION,
    }
    content = [{"type": "text", "text": part} for part in parts]
    body = {
        "model": LLM_MODEL,
        "max_tokens": MAX_TOKENS,
        "system": system,
        "messages": [{"role": "user", "content": content}],
    }
    last_failure = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        wait = 2.0 ** (attempt - 1)
        try:
            response = httpx.post(
                ANTHROPIC_MESSAGES_URL,
                headers=headers,
                json=body,
                timeout=TIMEOUT_SECONDS,
            )
        except UnicodeEncodeError:
            msg = "texten har tecken som inte går att skicka"
            raise LLMError(msg) from None
        except httpx.RequestError:
            last_failure = "transportfel"
        else:
            last_failure = _retryable_failure(response)
            if last_failure is None:
                return _parse_result(response)
            wait = _seconds_to_wait(response, wait)

        write_line(
            f"försök {attempt}/{MAX_ATTEMPTS} misslyckades: {last_failure}",
            sys.stderr,
        )
        if attempt < MAX_ATTEMPTS:
            time.sleep(wait)

    msg = f"gav upp efter {MAX_ATTEMPTS} försök: {last_failure}"
    raise LLMError(msg)
