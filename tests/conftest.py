import errno
import hashlib
import json
import logging
import os
import runpy
import shutil
import sys
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from itertools import repeat
from pathlib import Path
from typing import IO, Any
from urllib.request import getproxies_environment
from uuid import UUID, uuid4

import dotenv
import httpx
import pytest

import check_leaks
from permission_aware_rag import embeddings
from permission_aware_rag.console import write_line

pytest_plugins = ["tests.no_network"]

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "documents.json"
EVAL_FILE = ROOT / "data" / "eval.json"
ROOM_FOR_THE_CHECK = 10
LONG_NAME = 200
KEY_PREFIX = "sk-proj-"
ANTHROPIC_KEY_PREFIX = "sk-ant-"
API_KEY = KEY_PREFIX + "QQQQqqqqXXXXxxxxZZZZzzzzWWWWwwww" * 5
DOTENV_KEY = KEY_PREFIX + "JJJJjjjjVVVVvvvvKKKKkkkkYYYYyyyy" * 5
ANTHROPIC_KEY = ANTHROPIC_KEY_PREFIX + "GGGGggggHHHHhhhhMMMMmmmmPPPPpppp" * 5
DOTENV_ANTHROPIC_KEY = ANTHROPIC_KEY_PREFIX + "RRRRrrrrSSSSssssTTTTttttNNNNnnnn" * 5
FRAGMENT = 3
FAKE_DIMENSIONS = 8
NESTED_LISTS = "[" * 200_000 + "]" * 200_000
LONG_NUMBER = "9" * 4301
CERTIFICATE_VARIABLES = {"SSL_CERT_FILE", "SSL_CERT_DIR", "SSLKEYLOGFILE"}
LINE_BREAKS = "\n\v\f\r\x1c\x1d\x1e\x85\u2028\u2029"
LINE_BREAKS_ESCAPED = r"\n\x0b\x0c\r\x1c\x1d\x1e\x85\u2028\u2029"


def key_fragments_in(text: str, key: str = API_KEY) -> list[str]:
    secret = key.removeprefix(KEY_PREFIX).removeprefix(ANTHROPIC_KEY_PREFIX)
    fragments = {
        secret[start : start + FRAGMENT]
        for start in range(len(secret) - FRAGMENT + 1)
    }
    return sorted(fragment for fragment in fragments if fragment in text)


def fake_vector(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode()).digest()
    return [float(byte) + 1.0 for byte in digest[:FAKE_DIMENSIONS]]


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
    return vector_response([fake_vector(text) for text in texts], reverse=reverse)


def vector_response(
    vectors: list[list[float]], *, reverse: bool = False,
) -> httpx.Response:
    data = [
        {"index": position, "embedding": vector}
        for position, vector in enumerate(vectors)
    ]
    if reverse:
        data.reverse()
    body = {"data": data, "usage": {"prompt_tokens": 3, "total_tokens": 3}}
    return httpx.Response(200, json=body)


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


def excerpts_text(*excerpts: tuple[str, str]) -> str:
    listed = [{"chunk_id": chunk_id, "quote": quote} for chunk_id, quote in excerpts]
    return json.dumps({"excerpts": listed}, ensure_ascii=False)


def sent_parts(request: httpx.Request) -> list[dict[str, str]]:
    [sent] = json.loads(request.content)["messages"]
    return [json.loads(block["text"]) for block in sent["content"]]


def quote_the_first_chunk(request: httpx.Request) -> httpx.Response:
    chunk = sent_parts(request)[1]
    text = excerpts_text((chunk["chunk_id"], chunk["text"]))
    return answered(content=[text_block(text)])


@dataclass
class FakeAnthropic:
    answers: list[httpx.Response | Exception] = field(
        default_factory=list[httpx.Response | Exception],
    )
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])
    sleeps: list[float] = field(default_factory=list[float])
    reply: Callable[[httpx.Request], httpx.Response] = quote_the_first_chunk

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if self.answers else self.reply(request)
        if isinstance(answer, Exception):
            raise answer
        if answer.is_stream_consumed:
            body = httpx.ByteStream(answer.content)
            return httpx.Response(
                answer.status_code, headers=answer.headers, stream=body,
            )
        return answer


@pytest.fixture(autouse=True)
def without_proxy_and_certificate_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.lower().endswith("_proxy") or name in CERTIFICATE_VARIABLES:
            monkeypatch.delenv(name)
    monkeypatch.setattr("httpx._utils.getproxies", getproxies_environment)


def no_sleep(_seconds: float) -> None:
    return None


def _no_dotenv(*_args: object, **_kwargs: object) -> bool:
    return False


@pytest.fixture
def no_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotenv.load_dotenv", _no_dotenv)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def _change_writes(
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    change: Callable[[Callable[[str], int], str], int],
) -> None:
    open_file = Path.open

    def open_and_change(
        self: Path,
        mode: str = "r",
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> IO[Any]:
        file = open_file(self, mode, encoding=encoding, errors=errors, newline=newline)
        if mode != "r" and self.is_relative_to(folder):
            monkeypatch.setattr(file, "write", partial(change, file.write))
        return file

    monkeypatch.setattr(Path, "open", open_and_change)


def fill_the_disk(
    monkeypatch: pytest.MonkeyPatch, folder: Path, room: int = ROOM_FOR_THE_CHECK,
) -> None:
    def cut_short(write: Callable[[str], int], text: str) -> int:
        if len(text) <= room:
            return write(text)
        write(text[:room])
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    _change_writes(monkeypatch, folder, cut_short)


def refuse_to_replace(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    replace = Path.replace

    def refuse(self: Path, target: Path) -> Path:
        if target.absolute() == path:
            raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", refuse)


def _skip_if_writable(path: Path) -> None:
    if os.access(path, os.W_OK):
        pytest.skip("this user writes there anyway, as root and Windows do")


def remove_write_permission(path: Path) -> None:
    path.chmod(0o500 if path.is_dir() else 0o400)
    _skip_if_writable(path)


@contextmanager
def umask(mask: int) -> Generator[None]:
    if sys.platform == "win32" and mask & 0o200:
        pytest.skip("Windows cannot replace a file that has no write permission")
    before = os.umask(mask)
    try:
        yield
    finally:
        os.umask(before)


@contextmanager
def no_write_permission_in_new_folders(probe: Path) -> Generator[None]:
    with umask(0o200):
        probe.mkdir()
        _skip_if_writable(probe)
        yield


def hide_attributes_of_folders(monkeypatch: pytest.MonkeyPatch) -> None:
    def hidden(_self: Path) -> bool:
        return False

    monkeypatch.setattr(Path, "is_dir", hidden)


def folder_that_puts_a_file_at_the_path_limit(base: Path, file: Path) -> Path:
    if sys.platform == "win32":
        pytest.skip("Windows has no os.pathconf that tells the limit")
    longest = os.pathconf(base, "PC_PATH_MAX") - 1
    folder = base
    while (left := longest - len(os.fsencode(folder / file))) > LONG_NAME:
        folder /= "d" * (LONG_NAME // 2)
    return folder / ("d" * (left - 1))


def overlap_the_next_saves(
    monkeypatch: pytest.MonkeyPatch, folder: Path, *other_runs: Callable[[], None],
) -> None:
    waiting = list(other_runs)

    def write_then_let_the_other_run(write: Callable[[str], int], text: str) -> int:
        written = write(text)
        if len(text) > ROOM_FOR_THE_CHECK and waiting:
            other_run, *later_runs = waiting
            waiting.clear()
            other_run()
            waiting.extend(later_runs)
        return written

    _change_writes(monkeypatch, folder, write_then_let_the_other_run)


def watch_the_writes(
    monkeypatch: pytest.MonkeyPatch, folder: Path, look: Callable[[], None],
) -> None:
    def write_and_look(write: Callable[[str], int], text: str) -> int:
        written = write(text)
        look()
        return written

    _change_writes(monkeypatch, folder, write_and_look)


OCCUPANTS: dict[str, Callable[[Path], object]] = {
    "file": lambda path: path.write_text("a note", encoding="utf-8"),
    "empty-folder": lambda path: path.mkdir(),
    "link-to-another-file": lambda path: path.symlink_to("../someone-elses"),
    "link-to-a-missing-file": lambda path: path.symlink_to("missing"),
}


def look_at(folder: Path) -> dict[str, tuple[int, ...]]:
    seen = {path.name: path.lstat() for path in folder.iterdir()}
    return {
        name: (found.st_mode, found.st_ino, found.st_size, found.st_mtime_ns)
        for name, found in seen.items()
    }


def make_draws_repeat_one_name(
    monkeypatch: pytest.MonkeyPatch, path: Path, times: int,
) -> Path:
    drawn = UUID("abc1234b-cd34-41fd-b10a-46b38e3045f1")

    def draws() -> Iterator[UUID]:
        while True:
            yield from repeat(drawn, times)
            yield uuid4()

    monkeypatch.setattr("permission_aware_rag.files.uuid4", partial(next, draws()))
    return path.with_name(f"{path.name}.abc")


def let_another_run_take_the_first_name(
    monkeypatch: pytest.MonkeyPatch, method: str,
) -> list[Path]:
    make = getattr(Path, method)
    notes: list[Path] = []

    def make_after_the_other_run(
        self: Path, *args: object, **kwargs: object,
    ) -> object:
        if not notes:
            notes.append(self)
            self.write_text("a note", encoding="utf-8")
        return make(self, *args, **kwargs)

    monkeypatch.setattr(Path, method, make_after_the_other_run)
    return notes


@pytest.fixture
def cache_file(tmp_path: Path) -> Path:
    return tmp_path / "cache" / "embeddings.json"


@pytest.fixture
def openai(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cache_file: Path,
) -> FakeOpenAI:
    fake = FakeOpenAI()
    monkeypatch.setattr(httpx, "post", fake.post)
    monkeypatch.setattr("time.sleep", no_sleep)
    real_load = embeddings.load_cache
    real_check = embeddings.check_cache_can_be_saved
    real_save = embeddings.save_cache

    def redirected(path: Path) -> Path:
        return path if path.is_relative_to(tmp_path) else cache_file

    def load(path: Path) -> dict[str, list[float]]:
        return real_load(redirected(path))

    def check(path: Path) -> None:
        real_check(redirected(path))

    def save(path: Path, cache: dict[str, list[float]]) -> None:
        real_save(redirected(path), cache)

    monkeypatch.setattr(embeddings, "load_cache", load)
    monkeypatch.setattr(embeddings, "check_cache_can_be_saved", check)
    monkeypatch.setattr(embeddings, "save_cache", save)
    monkeypatch.setattr(embeddings, "EMBEDDING_DIMENSIONS", FAKE_DIMENSIONS)
    monkeypatch.setattr(check_leaks, "CACHE_PATH", cache_file)
    monkeypatch.setenv("OPENAI_API_KEY", API_KEY)
    return fake


@pytest.fixture
def anthropic(monkeypatch: pytest.MonkeyPatch) -> FakeAnthropic:
    fake = FakeAnthropic()

    def handle_request(
        _transport: httpx.HTTPTransport, request: httpx.Request,
    ) -> httpx.Response:
        return fake.handle_request(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    monkeypatch.setattr("time.sleep", fake.sleeps.append)
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)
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
    env_file.write_text(
        f"OPENAI_API_KEY={DOTENV_KEY}\nANTHROPIC_API_KEY={DOTENV_ANTHROPIC_KEY}\n",
        encoding="utf-8",
    )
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
def repository(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("repository")
    (folder / "data").mkdir()
    shutil.copy(ROOT / "main.py", folder)
    shutil.copy(EVAL_FILE, folder / "data")
    return folder


@pytest.fixture
def run_script(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    repository: Path,
) -> ScriptRunner:
    caplog.set_level(logging.DEBUG)
    monkeypatch.chdir(tmp_path)

    def run(script: str, *arguments: str) -> Run:
        monkeypatch.setattr("sys.argv", [script, *arguments])
        caplog.clear()
        code = 0
        folder = repository if script == "main.py" else ROOT
        try:
            runpy.run_path(str(folder / script), run_name="__main__")
        except SystemExit as error:
            code = exit_status(error.code)
        captured = capsys.readouterr()
        return Run(code, captured.out, captured.err, caplog.text)

    return run


@pytest.fixture
def filled_cache(
    openai: FakeOpenAI, run_script: ScriptRunner, cache_file: Path,
) -> Path:
    run_script("main.py", str(DATA_FILE), "embed")
    openai.requests.clear()
    return cache_file


def load_data() -> dict[str, Any]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def load_eval_data() -> dict[str, Any]:
    return json.loads(EVAL_FILE.read_text(encoding="utf-8"))
