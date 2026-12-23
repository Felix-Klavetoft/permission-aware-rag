import json
import os
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

import httpx


def quote_each_chunk(chunks: list[dict[str, str]]) -> str:
    excerpts = [
        {
            "chunk_id": chunk["chunk_id"],
            "quote": next(line for line in chunk["text"].splitlines() if line.strip()),
        }
        for chunk in chunks
    ]
    return json.dumps({"excerpts": excerpts}, ensure_ascii=False)


def handle_request(
    _transport: httpx.HTTPTransport, request: httpx.Request,
) -> httpx.Response:
    [message] = json.loads(request.content)["messages"]
    _question, *chunks = [json.loads(block["text"]) for block in message["content"]]
    expected = "Bearer " + os.environ["ANTHROPIC_API_KEY"]
    key_unchanged = request.headers["Authorization"] == expected
    with Path(os.environ["REQUESTS_FILE"]).open("a", encoding="utf-8") as log:
        log.write(
            f"{request.url} key-unchanged={key_unchanged} chunks={len(chunks)}\n",
        )
    text = os.environ.get("MODEL_TEXT", quote_each_chunk(chunks))
    body = {
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 3, "output_tokens": 3},
    }
    return httpx.Response(200, stream=httpx.ByteStream(json.dumps(body).encode()))


def main() -> None:
    script = Path(sys.argv[1]).absolute()
    sys.argv = sys.argv[1:]
    sys.path.insert(0, str(script.parent))
    with patch("httpx.HTTPTransport.handle_request", handle_request):
        runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
