import hashlib
import json
import sys
import time
from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError

EMBEDDING_MODEL = "text-embedding-3-small"
OPENAI_EMBEDDINGS_URL = "https://api.openai.com/v1/embeddings"
# Relativt till filen, inte arbetskatalogen: annars skapas en ny cache
# (utanför .gitignore) när main.py körs från en annan mapp.
CACHE_PATH = Path(__file__).parent / ".cache" / "embeddings.json"
BATCH_SIZE = 32

# 429-koder för slut på kredit, kvot eller utgiftstak. Ett nytt försök hjälper
# inte, till skillnad från vanlig rate limit (429 utan kod eller med slow_down).
PERMANENT_429_CODES = {
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
}


class EmbeddingItem(BaseModel):
    index: int
    embedding: list[float]


class EmbeddingUsage(BaseModel):
    prompt_tokens: int
    total_tokens: int


class EmbeddingResponse(BaseModel):
    data: list[EmbeddingItem]
    usage: EmbeddingUsage


class EmbeddingError(Exception):
    pass


def _error_code(response):
    # Bara error.code, aldrig message eller hela kroppen: 401-svaret upprepar nyckeln.
    try:
        return response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None


def embed_texts(texts, api_key, model=EMBEDDING_MODEL, max_attempts=3, timeout=30.0):
    headers = {"Authorization": f"Bearer {api_key}"}
    body = {"model": model, "input": list(texts)}
    last_failure = None

    for attempt in range(1, max_attempts + 1):
        try:
            response = httpx.post(
                OPENAI_EMBEDDINGS_URL, headers=headers, json=body, timeout=timeout
            )
        except httpx.TransportError as error:
            last_failure = type(error).__name__
        else:
            status = response.status_code
            code = _error_code(response) if status >= 400 else None
            if status == 429 and code in PERMANENT_429_CODES:
                raise EmbeddingError(f"status {status}, kod {code}")
            if status == 429 or status >= 500:
                last_failure = f"status {status}, kod {code}"
            elif status >= 400:
                raise EmbeddingError(f"status {status}, kod {code}")
            else:
                # Kort egen text: ValidationError innehåller delar av svaret.
                try:
                    parsed = EmbeddingResponse.model_validate(response.json())
                except ValidationError as error:  # före ValueError: den är en underklass
                    raise EmbeddingError(
                        f"status {status}, svaret hade fel form ({error.error_count()} fel)"
                    ) from None
                except ValueError:
                    raise EmbeddingError(f"status {status}, svaret var inte JSON") from None
                if len(parsed.data) != len(texts):
                    raise EmbeddingError(
                        f"fick {len(parsed.data)} vektorer för {len(texts)} texter"
                    )
                items = sorted(parsed.data, key=lambda item: item.index)
                vectors = [item.embedding for item in items]
                return vectors, parsed.usage.total_tokens

        print(f"försök {attempt}/{max_attempts} misslyckades: {last_failure}", file=sys.stderr)
        if attempt < max_attempts:
            time.sleep(2 ** (attempt - 1))

    raise EmbeddingError(f"gav upp efter {max_attempts} försök: {last_failure}")



def embed_query(query, api_key, model=EMBEDDING_MODEL):
    # Medvetet utan cache: frågor kan innehålla känslig information om
    # användaren och upprepas sällan. Se docs/decisions.md.
    vectors, _tokens = embed_texts([query], api_key, model=model)
    return vectors[0]


def cache_key(text, model=EMBEDDING_MODEL):
    # Modellen ingår i nyckeln så att vektorer från olika modeller aldrig blandas.
    return hashlib.sha256(f"{model}\n{text}".encode("utf-8")).hexdigest()


def load_cache(path):
    path = Path(path)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_cache(path, cache):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Skriv till en temporär fil och byt sedan namn: avbryts skrivningen
    # ligger den gamla cachen kvar hel i stället för en halv JSON-fil.
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(cache), encoding="utf-8")
    tmp_path.replace(path)


def embed_with_cache(
    texts, api_key, cache_path=CACHE_PATH, model=EMBEDDING_MODEL, batch_size=BATCH_SIZE
):
    cache = load_cache(cache_path)
    keys = [cache_key(text, model) for text in texts]

    # Unika missar i inputordning: samma text två gånger skickas bara en gång.
    missing = {}
    for key, text in zip(keys, texts):
        if key not in cache and key not in missing:
            missing[key] = text

    missing_keys = list(missing)
    tokens = 0
    for start in range(0, len(missing_keys), batch_size):
        batch_keys = missing_keys[start : start + batch_size]
        vectors, batch_tokens = embed_texts(
            [missing[key] for key in batch_keys], api_key, model=model
        )
        cache.update(zip(batch_keys, vectors))
        tokens += batch_tokens
        # Spara efter varje batch så att redan betalda vektorer finns kvar
        # om en senare batch misslyckas.
        save_cache(cache_path, cache)

    stats = {
        "hits": len(texts) - len(missing_keys),
        "misses": len(missing_keys),
        "tokens": tokens,
    }
    return [cache[key] for key in keys], stats
