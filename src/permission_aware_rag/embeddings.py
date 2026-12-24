import hashlib
import json
import math
import re
import sys
import time
from contextlib import contextmanager, suppress
from typing import Annotated, cast
lazy from collections.abc import Generator, Sequence
lazy from pathlib import Path

import httpx
from pydantic import (
    AfterValidator,
    BaseModel,
    FailFast,
    StrictFloat,
    StrictInt,
    TypeAdapter,
    ValidationError,
)

from permission_aware_rag.console import write_line
from permission_aware_rag.files import (
    check_can_be_replaced,
    make_folder_if_missing,
    make_new_file_beside,
)

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
OPENAI_EMBEDDINGS_URL = "https://api.openai.com/v1/embeddings"
BATCH_SIZE = 32
HTTP_BAD_REQUEST = 400
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR = 500
ERROR_CODE_SHAPE = re.compile(r"[a-z0-9_]{1,64}")
KEY_SHAPE = re.compile(r"[!-~]+")
HIDDEN_CODE = "dold"

PERMANENT_429_CODES = {
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
}


Vector = list[float]
Cache = dict[str, Vector]


def _check_rankable(vector: Vector) -> Vector:
    if (
        len(vector) != EMBEDDING_DIMENSIONS
        or not 0 < math.sumprod(vector, vector) < math.inf
    ):
        msg = "the vector cannot be ranked"
        raise ValueError(msg)
    return vector


RankableVector = Annotated[
    list[StrictFloat], FailFast(), AfterValidator(_check_rankable),
]


class EmbeddingItem(BaseModel):
    index: StrictInt
    embedding: RankableVector


class EmbeddingUsage(BaseModel):
    prompt_tokens: int
    total_tokens: int


class EmbeddingResponse(BaseModel):
    data: list[EmbeddingItem]
    usage: EmbeddingUsage


class EmbeddingError(Exception):
    pass


def _error_code(response: httpx.Response) -> str | None:
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if code is None:
        return None
    if isinstance(code, str) and ERROR_CODE_SHAPE.fullmatch(code):
        return code
    return HIDDEN_CODE


def _retryable_failure(response: httpx.Response) -> str | None:
    status = response.status_code
    code = _error_code(response) if status >= HTTP_BAD_REQUEST else None
    if status == HTTP_TOO_MANY_REQUESTS and code in PERMANENT_429_CODES:
        msg = f"status {status}, kod {code}"
        raise EmbeddingError(msg)
    if status == HTTP_TOO_MANY_REQUESTS or status >= HTTP_SERVER_ERROR:
        return f"status {status}, kod {code}"
    if status >= HTTP_BAD_REQUEST:
        msg = f"status {status}, kod {code}"
        raise EmbeddingError(msg)
    return None


def _parse_vectors(
    response: httpx.Response, texts: Sequence[str],
) -> tuple[list[Vector], int]:
    status = response.status_code
    try:
        parsed = EmbeddingResponse.model_validate(response.json())
    except ValidationError as error:
        msg = f"status {status}, svaret hade fel form ({error.error_count()} fel)"
        raise EmbeddingError(msg) from None
    except (ValueError, RecursionError):
        msg = f"status {status}, svaret var inte JSON"
        raise EmbeddingError(msg) from None
    if len(parsed.data) != len(texts):
        msg = f"fick {len(parsed.data)} vektorer för {len(texts)} texter"
        raise EmbeddingError(msg)
    items = sorted(parsed.data, key=lambda item: item.index)
    if [item.index for item in items] != list(range(len(texts))):
        msg = f"status {status}, svaret hade dubbla eller saknade index"
        raise EmbeddingError(msg)
    vectors = [item.embedding for item in items]
    return vectors, parsed.usage.total_tokens


def embed_texts(
    texts: Sequence[str],
    api_key: str,
    model: str = EMBEDDING_MODEL,
    max_attempts: int = 3,
    timeout: float = 30.0,
) -> tuple[list[Vector], int]:
    if not KEY_SHAPE.fullmatch(api_key):
        msg = "nyckeln är tom eller har otillåtna tecken"
        raise EmbeddingError(msg)
    headers = {"Authorization": f"Bearer {api_key}"}
    body = {"model": model, "input": list(texts)}
    last_failure = None

    for attempt in range(1, max_attempts + 1):
        try:
            response = httpx.post(
                OPENAI_EMBEDDINGS_URL, headers=headers, json=body, timeout=timeout,
            )
        except httpx.RequestError as error:
            last_failure = type(error).__name__
        except (httpx.InvalidURL, ImportError, OSError, ValueError) as error:
            msg = (
                f"anropet avbröts med {type(error).__name__}, "
                "kontrollera inställningarna för proxy och certifikat"
            )
            raise EmbeddingError(msg) from None
        else:
            last_failure = _retryable_failure(response)
            if last_failure is None:
                return _parse_vectors(response, texts)

        write_line(
            f"försök {attempt}/{max_attempts} misslyckades: {last_failure}",
            sys.stderr,
        )
        if attempt < max_attempts:
            time.sleep(2 ** (attempt - 1))

    msg = f"gav upp efter {max_attempts} försök: {last_failure}"
    raise EmbeddingError(msg)


def embed_query(query: str, api_key: str, model: str = EMBEDDING_MODEL) -> Vector:
    vectors, _tokens = embed_texts([query], api_key, model=model)
    return vectors[0]


def cache_key(text: str, model: str = EMBEDDING_MODEL) -> str:
    return hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()


def load_cache(path: Path) -> Cache:
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return {}
    except OSError as error:
        msg = f"cachen '{path}' kunde inte läsas"
        raise EmbeddingError(msg) from error
    if not isinstance(stored, dict):
        return {}
    rankable = TypeAdapter[Vector](RankableVector)
    cache: Cache = {}
    for key, entry in cast("dict[str, object]", stored).items():
        with suppress(ValidationError):
            cache[key] = rankable.validate_python(entry)
    return cache


@contextmanager
def _saving(path: Path) -> Generator[None]:
    try:
        yield
    except OSError as error:
        msg = f"cachen '{path}' kunde inte skrivas"
        raise EmbeddingError(msg) from error


@contextmanager
def _unfinished_cache(path: Path, cache: Cache) -> Generator[Path]:
    make_folder_if_missing(path.parent)
    unfinished, file = make_new_file_beside(
        path, lambda new: new.open("x", encoding="utf-8"),
    )
    try:
        with file:
            file.write(json.dumps(cache))
        yield unfinished
    except BaseException:
        unfinished.unlink(missing_ok=True)
        raise


def check_cache_can_be_saved(path: Path) -> None:
    with _saving(path), _unfinished_cache(path, {}) as unfinished:
        check_can_be_replaced(path)
        unfinished.unlink()


def save_cache(path: Path, cache: Cache) -> None:
    with _unfinished_cache(path, cache) as unfinished:
        unfinished.replace(path)


def embed_with_cache(
    texts: Sequence[str],
    api_key: str,
    cache_path: Path,
    model: str = EMBEDDING_MODEL,
    batch_size: int = BATCH_SIZE,
) -> tuple[list[Vector], dict[str, int]]:
    cache = load_cache(cache_path)
    keys = [cache_key(text, model) for text in texts]

    missing: dict[str, str] = {}
    for key, text in zip(keys, texts, strict=False):
        if key not in cache and key not in missing:
            missing[key] = text

    missing_keys = list(missing)
    if missing_keys:
        check_cache_can_be_saved(cache_path)
    tokens = 0
    for start in range(0, len(missing_keys), batch_size):
        batch_keys = missing_keys[start : start + batch_size]
        vectors, batch_tokens = embed_texts(
            [missing[key] for key in batch_keys], api_key, model=model,
        )
        cache.update(zip(batch_keys, vectors, strict=True))
        tokens += batch_tokens
        with _saving(cache_path):
            save_cache(cache_path, cache)

    stats = {
        "hits": len(texts) - len(missing_keys),
        "misses": len(missing_keys),
        "tokens": tokens,
    }
    return [cache[key] for key in keys], stats
