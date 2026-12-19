import hashlib
import io
import json
import logging
import runpy
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import dotenv
import httpx
import pytest

from permission_aware_rag import embeddings, retrieval
from permission_aware_rag.console import write_line

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "documents.json"
KEY_PREFIX = "sk-proj-"
API_KEY = KEY_PREFIX + "QQQQqqqqXXXXxxxxZZZZzzzzWWWWwwww" * 5
DOTENV_KEY = KEY_PREFIX + "JJJJjjjjVVVVvvvvKKKKkkkkYYYYyyyy" * 5
FRAGMENT = 3


def key_fragments_in(text: str, key: str = API_KEY) -> list[str]:
    secret = key.removeprefix(KEY_PREFIX)
    fragments = {
        secret[start : start + FRAGMENT]
        for start in range(len(secret) - FRAGMENT + 1)
    }
    return sorted(fragment for fragment in fragments if fragment in text)


class RecordingStream(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.writes: list[str] = []

    def write(self, s: str, /) -> int:
        self.writes.append(s)
        return super().write(s)


def fake_vector(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode()).digest()
    return [float(byte) + 1.0 for byte in digest[:8]]


@dataclass
class FakeOpenAI:
    responses: list[httpx.Response | Exception] = field(
        default_factory=list[httpx.Response | Exception],
    )
    requests: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
        timeout: float,
    ) -> httpx.Response:
        self.requests.append(
            {"url": url, "headers": headers, "json": json, "timeout": timeout},
        )
        if self.responses:
            answer = self.responses.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        texts: list[str] = json["input"]
        return embedding_response(texts)


def embedding_response(texts: list[str], *, reverse: bool = False) -> httpx.Response:
    data = [
        {"index": position, "embedding": fake_vector(text)}
        for position, text in enumerate(texts)
    ]
    if reverse:
        data.reverse()
    body = {"data": data, "usage": {"prompt_tokens": 3, "total_tokens": 3}}
    return httpx.Response(200, json=body)


def _no_sleep(_seconds: float) -> None:
    return None


def _no_dotenv(*_args: object, **_kwargs: object) -> bool:
    return False


@pytest.fixture
def no_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotenv.load_dotenv", _no_dotenv)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


@pytest.fixture
def openai(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeOpenAI:
    fake = FakeOpenAI()
    monkeypatch.setattr(httpx, "post", fake.post)
    monkeypatch.setattr("time.sleep", _no_sleep)
    real = embeddings.embed_with_cache
    cache_file = tmp_path / "cache" / "embeddings.json"

    def cached(
        texts: list[str],
        api_key: str,
        _cache_path: str | Path,
    ) -> tuple[list[list[float]], dict[str, int]]:
        return real(texts, api_key, cache_path=cache_file)

    monkeypatch.setattr(embeddings, "embed_with_cache", cached)
    monkeypatch.setattr(retrieval, "embed_with_cache", cached)
    monkeypatch.setenv("OPENAI_API_KEY", API_KEY)
    return fake


@dataclass
class DotenvKey:
    openai: FakeOpenAI
    paths: list[str | Path | None]


@pytest.fixture
def dotenv_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    openai: FakeOpenAI,
) -> DotenvKey:
    env_file = tmp_path / ".env"
    env_file.write_text(f"OPENAI_API_KEY={DOTENV_KEY}\n", encoding="utf-8")
    real = dotenv.load_dotenv
    paths: list[str | Path | None] = []

    def load(
        dotenv_path: str | Path | None = None,
        *,
        override: bool = False,
        **_kwargs: object,
    ) -> bool:
        paths.append(dotenv_path)
        return real(env_file, override=override)

    monkeypatch.setattr("dotenv.load_dotenv", load)
    monkeypatch.delenv("OPENAI_API_KEY")
    return DotenvKey(openai, paths)


@dataclass
class Run:
    code: int
    out: str
    err: str
    log: str

    @property
    def shown(self) -> str:
        return self.out + self.err + self.log


ScriptRunner = Callable[..., Run]


def exit_status(code: object) -> int:
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    write_line(str(code), sys.stderr)
    return 1


@pytest.fixture
def run_script(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> ScriptRunner:
    caplog.set_level(logging.DEBUG)

    def run(script: str, *arguments: str) -> Run:
        monkeypatch.setattr("sys.argv", [script, *arguments])
        caplog.clear()
        code = 0
        try:
            runpy.run_path(str(ROOT / script), run_name="__main__")
        except SystemExit as error:
            code = exit_status(error.code)
        captured = capsys.readouterr()
        return Run(code, captured.out, captured.err, caplog.text)

    return run


def load_data() -> dict[str, Any]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))
