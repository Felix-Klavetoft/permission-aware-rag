import json
import re
import shutil
from dataclasses import dataclass
lazy from collections.abc import Callable
lazy from pathlib import Path

import httpx
import pytest

from tests.conftest import DATA_FILE, EVAL_FILE, ROOT, load_data
lazy from tests.conftest import FakeOpenAI, Run, ScriptRunner

pytestmark = pytest.mark.usefixtures("anthropic")

DOCUMENTS = "data/documents.json"
CACHE = ".cache/embeddings.json"
LEAK_CHECK = "check_leaks.py"
AS_A_USER = ["--user", "per.vall", "--query", "a"]
MAIN_ARGUMENTS = {
    "report": [],
    "search": ["search", *AS_A_USER],
    "embed": ["embed"],
    "semantic": ["semantic", *AS_A_USER],
    "ask": ["ask", *AS_A_USER],
    "eval": ["eval"],
}
COMMANDS = {*MAIN_ARGUMENTS, LEAK_CHECK}
CRASH_ON_USERS = {"report", "search", "semantic", "ask", "eval", LEAK_CHECK}
CRASH_ON_THE_CACHE = {"embed", "semantic", "ask", "eval", LEAK_CHECK}
CRASH_ON_THE_KEY = {"semantic", "eval", LEAK_CHECK}
CRASH_ON_THE_FILE = {
    "report", "search", "embed", "semantic", "ask", "eval", LEAK_CHECK,
}

DATA = load_data()
REAL_HTTPX_POST = httpx.post
NESTED_LISTS = "[" * 200_000 + "]" * 200_000
LONG_NUMBER = "9" * 4301


@dataclass
class App:
    folder: Path
    run_script: ScriptRunner
    monkeypatch: pytest.MonkeyPatch

    def run(self, command: str) -> Run:
        if command == LEAK_CHECK:
            return self.run_script(str(self.folder / LEAK_CHECK))
        return self.run_script(
            str(self.folder / "main.py"),
            str(self.folder / DOCUMENTS),
            *MAIN_ARGUMENTS[command],
        )


@pytest.fixture
def app(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> App:
    folder = tmp_path / "app"
    (folder / "data").mkdir(parents=True)
    for script in ("main.py", LEAK_CHECK):
        shutil.copy(ROOT / script, folder)
    for file in (DATA_FILE, EVAL_FILE):
        shutil.copy(file, folder / "data")
    app = App(folder, run_script, monkeypatch)
    app.run("embed")
    openai.requests.clear()
    return app


@dataclass
class MalformedInput:
    put_into: Callable[[App], None]
    known_crashes: set[str]


def text_in(file: str, text: str) -> Callable[[App], None]:
    def put_into(app: App) -> None:
        (app.folder / file).write_text(text, encoding="utf-8")

    return put_into


def documents(content: object) -> Callable[[App], None]:
    return text_in(DOCUMENTS, json.dumps(content))


def a_folder_as_cache(app: App) -> None:
    (app.folder / CACHE).unlink()
    (app.folder / CACHE).mkdir()


def a_key_outside_ascii(app: App) -> None:
    app.monkeypatch.setattr(httpx, "post", REAL_HTTPX_POST)
    app.monkeypatch.setenv("OPENAI_API_KEY", "sk-ö")


INPUTS = {
    "an-empty-object": MalformedInput(
        documents({}), {"report", "search", "semantic", "ask", LEAK_CHECK},
    ),
    "null-allowed-groups": MalformedInput(
        documents(
            DATA
            | {"documents": [d | {"allowed_groups": None} for d in DATA["documents"]]},
        ),
        {"report", LEAK_CHECK},
    ),
    "a-folder-as-cache": MalformedInput(a_folder_as_cache, CRASH_ON_THE_CACHE),
    "a-key-outside-ascii": MalformedInput(a_key_outside_ascii, CRASH_ON_THE_KEY),
    "no-documents": MalformedInput(
        documents({key: DATA[key] for key in DATA.keys() - {"documents"}}),
        {"report", LEAK_CHECK},
    ),
    "no-users": MalformedInput(
        documents({key: DATA[key] for key in DATA.keys() - {"users"}}),
        CRASH_ON_USERS,
    ),
    "null-groups": MalformedInput(
        documents(DATA | {"users": [u | {"groups": None} for u in DATA["users"]]}),
        CRASH_ON_USERS,
    ),
    "users-as-an-object": MalformedInput(
        documents(DATA | {"users": {"per.vall": ["it"]}}), CRASH_ON_USERS,
    ),
    "a-list-at-the-top": MalformedInput(documents([DATA]), CRASH_ON_THE_FILE),
    "nested-lists-as-cache": MalformedInput(
        text_in(CACHE, NESTED_LISTS), CRASH_ON_THE_CACHE,
    ),
    "nested-lists-as-documents": MalformedInput(
        text_in(DOCUMENTS, NESTED_LISTS), CRASH_ON_THE_FILE,
    ),
    "a-long-number-as-documents": MalformedInput(
        text_in(DOCUMENTS, LONG_NUMBER), CRASH_ON_THE_FILE,
    ),
}


@pytest.mark.parametrize(
    ("name", "command"),
    [
        pytest.param(
            name,
            command,
            marks=pytest.mark.xfail(
                command in malformed.known_crashes,
                reason="known crash",
                raises=(
                    AttributeError,
                    KeyError,
                    OSError,
                    RecursionError,
                    TypeError,
                    ValueError,
                ),
                strict=True,
            ),
        )
        for name, malformed in INPUTS.items()
        for command in sorted(COMMANDS)
    ],
)
def test_malformed_input_gives_no_traceback(app: App, name: str, command: str) -> None:
    INPUTS[name].put_into(app)

    result = app.run(command)

    lines = (result.out + result.err).splitlines()
    assert result.code == 0 or (result.code, len(lines)) == (1, 1)


def test_every_command_is_tried_with_malformed_input(run_script: ScriptRunner) -> None:
    usage = run_script("main.py", "--help").out

    [offered, *_] = re.findall(r"\{(.+?)\}", usage)

    assert {"report", LEAK_CHECK, *offered.split(",")} == COMMANDS


def test_every_command_succeeds_with_the_input_as_it_is(app: App) -> None:
    assert {app.run(command).code for command in COMMANDS} == {0}
