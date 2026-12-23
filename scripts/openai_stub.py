import hashlib
import os
import runpy
import sys
from pathlib import Path
from typing import TypedDict
from unittest.mock import patch
lazy from collections.abc import Mapping

import httpx


class EmbeddingRequest(TypedDict):
    model: str
    input: list[str]


def fake_vector(text: str) -> list[float]:
    return [float(byte) + 1.0 for byte in hashlib.sha256(text.encode()).digest()[:8]]


def post(
    url: str,
    *,
    headers: Mapping[str, str],
    json: EmbeddingRequest,
    timeout: float,
) -> httpx.Response:
    texts = json["input"]
    expected = "Bearer " + os.environ["OPENAI_API_KEY"]
    key_unchanged = headers["Authorization"] == expected
    data = [
        {"index": index, "embedding": fake_vector(text)}
        for index, text in enumerate(texts)
    ]
    with Path(os.environ["REQUESTS_FILE"]).open("a", encoding="utf-8") as log:
        log.write(
            f"{url} key-unchanged={key_unchanged} batch={len(texts)}"
            f" timeout={timeout}\n",
        )
    body = {"data": data, "usage": {"prompt_tokens": 3, "total_tokens": 3}}
    return httpx.Response(200, json=body, request=httpx.Request("POST", url))


def main() -> None:
    script = Path(sys.argv[1]).absolute()
    sys.argv = sys.argv[1:]
    sys.path.insert(0, str(script.parent))
    stub_dimensions_at_any_ref = patch(
        "permission_aware_rag.embeddings.EMBEDDING_DIMENSIONS",
        len(fake_vector("")),
        create=True,
    )
    with stub_dimensions_at_any_ref, patch("httpx.post", post), patch("time.sleep"):
        runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
