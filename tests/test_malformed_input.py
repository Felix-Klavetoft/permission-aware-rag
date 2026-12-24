import json
import os
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
lazy from collections.abc import Callable, Iterator
lazy from pathlib import Path

import httpx
import pytest

from tests.conftest import (
    DATA_FILE,
    EVAL_FILE,
    LONG_NUMBER,
    NESTED_LISTS,
    ROOT,
    load_data,
    load_eval_data,
)
lazy from tests.conftest import FakeOpenAI, Run, ScriptRunner

pytestmark = pytest.mark.usefixtures("anthropic")

DOCUMENTS = "data/documents.json"
QUESTIONS = "data/eval.json"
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
    "eval --answers": ["eval", "--answers"],
}
COMMANDS = {*MAIN_ARGUMENTS, LEAK_CHECK}
READ_THE_CACHE = COMMANDS - {"report", "search"}

DATA = load_data()
MANY_LINES = "rad\n" * 1000
MAX_ERROR_LENGTH = 400
REAL_HTTPX_POST = httpx.post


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
) -> Iterator[App]:
    folder = tmp_path / "app"
    (folder / "data").mkdir(parents=True)
    for script in ("main.py", LEAK_CHECK):
        shutil.copy(ROOT / script, folder)
    for file in (DATA_FILE, EVAL_FILE):
        shutil.copy(file, folder / "data")
    app = App(folder, run_script, monkeypatch)
    app.run("embed")
    openai.requests.clear()
    yield app
    with suppress(FileNotFoundError):
        (folder / CACHE).parent.chmod(0o700)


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


def a_cache_in_a_folder_without_permission(app: App) -> None:
    (app.folder / CACHE).parent.chmod(0)
    if os.access(app.folder / CACHE, os.R_OK):
        pytest.skip("this user reads in a folder with mode 000, as root and Windows do")


def a_link_to_a_missing_folder_as_cache_folder(app: App) -> None:
    cache_folder = (app.folder / CACHE).parent
    shutil.rmtree(cache_folder)
    cache_folder.symlink_to(app.folder / "missing", target_is_directory=True)


def a_key_outside_ascii(app: App) -> None:
    app.monkeypatch.setattr(httpx, "post", REAL_HTTPX_POST)
    app.monkeypatch.setenv("OPENAI_API_KEY", "sk-ö")


INPUTS = {
    "an-empty-object": MalformedInput(documents({}), set()),
    "null-allowed-groups": MalformedInput(
        documents(
            DATA
            | {"documents": [d | {"allowed_groups": None} for d in DATA["documents"]]},
        ),
        set(),
    ),
    "a-folder-as-cache": MalformedInput(a_folder_as_cache, set()),
    "a-link-to-a-missing-folder-as-cache-folder": MalformedInput(
        a_link_to_a_missing_folder_as_cache_folder, set(),
    ),
    "a-key-outside-ascii": MalformedInput(a_key_outside_ascii, set()),
    "no-documents": MalformedInput(
        documents({key: DATA[key] for key in DATA.keys() - {"documents"}}),
        set(),
    ),
    "no-users": MalformedInput(
        documents({key: DATA[key] for key in DATA.keys() - {"users"}}),
        set(),
    ),
    "null-groups": MalformedInput(
        documents(DATA | {"users": [u | {"groups": None} for u in DATA["users"]]}),
        set(),
    ),
    "users-as-an-object": MalformedInput(
        documents(DATA | {"users": {"per.vall": ["it"]}}), set(),
    ),
    "a-list-at-the-top": MalformedInput(documents([DATA]), set()),
    "nested-lists-as-cache": MalformedInput(
        text_in(CACHE, NESTED_LISTS), set(),
    ),
    "nested-lists-as-documents": MalformedInput(
        text_in(DOCUMENTS, NESTED_LISTS), set(),
    ),
    "a-long-number-as-documents": MalformedInput(
        text_in(DOCUMENTS, LONG_NUMBER), set(),
    ),
    "many-lines-as-id-and-null-allowed-groups": MalformedInput(
        documents(
            DATA
            | {
                "documents": [
                    d | {"id": MANY_LINES, "allowed_groups": None}
                    for d in DATA["documents"]
                ],
            },
        ),
        set(),
    ),
    "many-lines-as-username-and-null-groups": MalformedInput(
        documents(
            DATA
            | {
                "users": [
                    u | {"username": MANY_LINES, "groups": None} for u in DATA["users"]
                ],
            },
        ),
        set(),
    ),
    "many-lines-as-case-id-and-document-id": MalformedInput(
        text_in(
            QUESTIONS,
            json.dumps(
                {
                    "cases": [
                        case | {"case_id": MANY_LINES, "document_id": MANY_LINES}
                        for case in load_eval_data()["cases"]
                    ],
                },
            ),
        ),
        set(),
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

    shown = result.out + result.err
    assert result.code == 0 or (result.code, len(shown.splitlines())) == (1, 1)
    assert result.code == 0 or len(shown) <= MAX_ERROR_LENGTH


@pytest.mark.parametrize("command", sorted(READ_THE_CACHE))
@pytest.mark.parametrize(
    "put_into", [a_folder_as_cache, a_cache_in_a_folder_without_permission],
)
def test_a_cache_that_cannot_be_opened_stops_a_command_before_any_request(
    app: App, openai: FakeOpenAI, put_into: Callable[[App], None], command: str,
) -> None:
    sees_nothing = {"username": "per.vall", "groups": ["no such group"]}
    others = [user for user in DATA["users"] if user["username"] != "per.vall"]
    documents(DATA | {"users": [*others, sees_nothing]})(app)
    put_into(app)

    result = app.run(command)

    message = f"misslyckades: cachen '{app.folder / CACHE}' kunde inte läsas\n"
    assert (result.code, openai.requests) == (1, [])
    assert (result.out + result.err).endswith(message)
    assert (result.out + result.err).count("\n") == 1


def test_every_command_is_tried_with_malformed_input(run_script: ScriptRunner) -> None:
    usage = run_script("main.py", "--help").out

    [offered, *_] = re.findall(r"\{(.+?)\}", usage)

    tried = {command.split()[0] for command in COMMANDS}
    assert {"report", LEAK_CHECK, *offered.split(",")} == tried


def test_every_command_succeeds_with_the_input_as_it_is(app: App) -> None:
    assert {app.run(command).code for command in COMMANDS} == {0}
