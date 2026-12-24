import json
import math
import os
from typing import Any
lazy from collections.abc import Callable, Iterator
lazy from pathlib import Path

import httpx
import pytest

from permission_aware_rag import embeddings
from permission_aware_rag.chunking import chunk_all
from permission_aware_rag.embeddings import cache_key
from permission_aware_rag.models import load_documents
from tests.conftest import (
    ANTHROPIC_KEY,
    API_KEY,
    DATA_FILE,
    DOTENV_KEY,
    FAKE_DIMENSIONS,
    LINE_BREAKS,
    LINE_BREAKS_ESCAPED,
    LONG_NUMBER,
    NESTED_LISTS,
    ROOT,
    DotenvKey,
    FakeOpenAI,
    ScriptRunner,
    fill_the_disk,
    key_fragments_in,
    load_data,
    load_eval_data,
    no_sleep,
    overlap_the_next_saves,
    remove_write_permission,
)

pytestmark = pytest.mark.usefixtures("anthropic")

MAIN = ["main.py", str(DATA_FILE)]
EMBED = [*MAIN, "embed"]
SEMANTIC = [*MAIN, "semantic", "--user", "per.vall", "--query", "a"]
ASK = [*MAIN, "ask", "--user", "per.vall", "--query", "a"]
EVAL = [*MAIN, "eval"]
EVAL_ANSWERS = [*EVAL, "--answers"]
CHECK_LEAKS = ["check_leaks.py"]
CHECK_ANSWERS = [*CHECK_LEAKS, "--answers", "--live"]
API_COMMANDS = [EMBED, SEMANTIC, ASK, EVAL, EVAL_ANSWERS, CHECK_LEAKS]
EVAL_QUESTIONS = [case["query"] for case in load_eval_data()["cases"]]
SEEN_BY_PER_ONLY = "DOC-016-p15-c0"
SEEN_BY_NOBODY = "DOC-019-p18-c0"
CHUNKS_SEEN_BY_PER = 66
CHUNKS_SEEN_BY_THE_FIRST_USER = 48
UNENCODABLE = ["\ud800", "DOC-\udc80-1"]
UNSENDABLE_DOCUMENT = "Ett dokument har tecken som inte går att skicka\n"
UNSENDABLE_INPUT = (
    "Nyckeln, frågan eller ett dokument har tecken som inte går att skicka\n"
)
ABSENT = object()
ALL_BUT_ONE = [1.0] * (FAKE_DIMENSIONS - 1)
UNUSABLE_VECTORS: dict[str, object] = {
    "absent": ABSENT,
    "too-short": ALL_BUT_ONE,
    "too-long": [*ALL_BUT_ONE, 1.0, 1.0],
    "not-a-list": 1.0,
    "with-a-string": [*ALL_BUT_ONE, "1.0"],
    "with-nan": [*ALL_BUT_ONE, math.nan],
    "with-infinity": [*ALL_BUT_ONE, math.inf],
    "all-zeros": [0.0] * FAKE_DIMENSIONS,
}
REJECTED_KEY = "status 401, kod dold"
UNWRITABLE_REPORT = "Filen 'reports/report.md' kunde inte skrivas.\n"

CLEAN_REPORT = """# Rapport

**Bolaget**
Antal dokument: 1

## Per klassning
- Internal: 1

## Per avdelning
- IT: 1

## Överdelning: Confidential/Restricted delade med alla-anstallda
- Inga

## Överdelning: Restricted delade med extern-revisor
- Inga

## Överdelning: Restricted delade utanför avdelningen och ledning
- Inga

## Klassning saknas
- Inga

## Okänd klassning
- Inga

## Tom behörighetslista
- Inga

## Okänd grupp
- Inga

## Dubblerat ID
- Inga

## Datum saknas eller är ogiltigt
- Inga

## Chunkning
Antal chunkar: 1

### Dubblerat chunk-id
- Inga

### Chunk längre än 600 tecken
- Inga

## Synliga dokument per användare
- per.vall: 1
- gäst: 0"""


def clean_data() -> dict[str, Any]:
    return {
        "company": "Bolaget",
        "groups": ["it"],
        "classifications": ["Internal"],
        "users": [
            {"username": "per.vall", "groups": ["it"]},
            {"username": "gäst"},
        ],
        "documents": [
            {
                "id": "DOC-001",
                "title": "Serverlista",
                "department": "IT",
                "classification": "Internal",
                "owner": "per.vall",
                "allowed_groups": ["it"],
                "last_modified": "2026-01-02",
                "size_kb": 1,
                "text": "servrar",
            },
        ],
    }


def missing_vectors(
    command: list[str], missing: int, visible: int,
) -> tuple[int, str, str]:
    message = (
        f"{missing} av {visible} synliga chunkar saknar en giltig vektor i cachen. "
        "Kör embed först.\n"
    )
    return (1, f"FEL {message}", "") if command == CHECK_LEAKS else (1, "", message)


def text_of(chunk_id: str) -> str:
    chunks = chunk_all(load_documents(load_data()))
    return next(chunk.text for chunk in chunks if chunk.chunk_id == chunk_id)


def spoil_vector(cache_file: Path, chunk_id: str, vector: object) -> None:
    cache = json.loads(cache_file.read_text(encoding="utf-8"))
    del cache[cache_key(text_of(chunk_id))]
    if vector is not ABSENT:
        cache[cache_key(text_of(chunk_id))] = vector
    cache_file.write_text(json.dumps(cache), encoding="utf-8")


@pytest.fixture
def api_command(request: pytest.FixtureRequest) -> list[str]:
    if request.param != EMBED:
        request.getfixturevalue("filled_cache")
    return request.param


def write_data(tmp_path: Path, data: dict[str, Any]) -> str:
    path = tmp_path / "documents.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("suffix", ["", "/", "/."])
def test_report_matches_the_committed_report(
    run_script: ScriptRunner, repository: Path, suffix: str,
) -> None:
    saved = repository / "reports" / "report.md"
    committed = (ROOT / "reports" / "report.md").read_text(encoding="utf-8")

    result = run_script("main.py", f"{DATA_FILE}{suffix}")

    assert result.code == 0
    assert result.out == committed + "\n"
    assert saved.read_text(encoding="utf-8") == committed


def test_a_failed_write_leaves_only_the_last_report(
    run_script: ScriptRunner, repository: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = repository / "reports" / "report.md"
    saved.parent.mkdir()
    saved.write_text("förra rapporten", encoding="utf-8")
    fill_the_disk(monkeypatch, saved.parent)

    result = run_script(*MAIN)

    assert (result.code, result.err) == (1, UNWRITABLE_REPORT)
    assert saved.read_text(encoding="utf-8") == "förra rapporten"
    assert list(saved.parent.iterdir()) == [saved]


@pytest.fixture
def reports(repository: Path) -> Iterator[Path]:
    folder = repository / "reports"
    yield folder
    for own_folder in (repository, folder):
        if own_folder.exists():
            own_folder.chmod(0o700)


def folder_without_write_permission(reports: Path) -> None:
    reports.mkdir()
    remove_write_permission(reports)


def folder_that_cannot_be_made(reports: Path) -> None:
    remove_write_permission(reports.parent)


def link_to_a_missing_folder(reports: Path) -> None:
    reports.symlink_to(reports.with_name("missing"), target_is_directory=True)


def file_as_the_folder(reports: Path) -> None:
    reports.touch()


def folder_as_the_report(reports: Path) -> None:
    (reports / "report.md").mkdir(parents=True)


@pytest.mark.parametrize(
    "spoil",
    [
        folder_without_write_permission,
        folder_that_cannot_be_made,
        link_to_a_missing_folder,
        file_as_the_folder,
        folder_as_the_report,
    ],
)
def test_a_report_that_cannot_be_saved_is_printed_and_exits_with_one(
    run_script: ScriptRunner, reports: Path, spoil: Callable[[Path], None],
) -> None:
    committed = (ROOT / "reports" / "report.md").read_text(encoding="utf-8")
    spoil(reports)

    result = run_script(*MAIN)

    assert (result.code, result.out, result.err) == (
        1,
        committed + "\n",
        UNWRITABLE_REPORT,
    )


def test_two_reports_at_the_same_time_both_succeed(
    run_script: ScriptRunner, repository: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = repository / "reports" / "report.md"
    committed = (ROOT / "reports" / "report.md").read_text(encoding="utf-8")
    codes: list[int] = []

    def other_run() -> None:
        codes.append(run_script(*MAIN).code)

    overlap_the_next_saves(monkeypatch, saved.parent, other_run)
    codes.append(run_script(*MAIN).code)

    assert codes == [0, 0]
    assert saved.read_text(encoding="utf-8") == committed
    assert list(saved.parent.iterdir()) == [saved]


def test_report_on_clean_data_says_none_everywhere(
    run_script: ScriptRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = run_script("main.py", write_data(tmp_path, clean_data()))

    assert result.out == CLEAN_REPORT + "\n"


def test_report_flags_each_kind_of_issue(
    run_script: ScriptRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    data = clean_data()
    doc = data["documents"][0]
    data["documents"] = [
        doc
        | {"classification": "Restricted", "allowed_groups": ["it", "ledning", "hr"]},
        doc
        | {"classification": None, "allowed_groups": [], "last_modified": "2026-13-01"},
        doc | {"classification": "Hemlig", "allowed_groups": ["okänd"]},
        {
            key: value
            for key, value in doc.items()
            if key not in {"id", "last_modified"}
        },
        doc
        | {
            "id": "DOC-005",
            "classification": "Restricted",
            "allowed_groups": ["alla-anstallda", "extern-revisor"],
        },
    ]

    result = run_script("main.py", write_data(tmp_path, data))
    sections = result.out.split("\n\n")

    assert result.code == 0
    assert (
        "## Per klassning\n- Restricted: 2\n- saknas: 1\n- Hemlig: 1\n- Internal: 1"
        in sections
    )
    assert (
        "## Överdelning: Confidential/Restricted delade med alla-anstallda\n- DOC-005"
        in sections
    )
    assert "## Överdelning: Restricted delade med extern-revisor\n- DOC-005" in sections
    assert (
        "## Överdelning: Restricted delade utanför avdelningen och ledning\n"
        "- DOC-001 (IT): hr\n- DOC-005 (IT): alla-anstallda\n"
        "- DOC-005 (IT): extern-revisor"
    ) in sections
    assert "## Klassning saknas\n- DOC-001" in sections
    assert "## Okänd klassning\n- DOC-001\n- DOC-001\n- DOC-005" in sections
    assert "## Tom behörighetslista\n- DOC-001" in sections
    assert (
        "## Okänd grupp\n- DOC-001: ledning\n- DOC-001: hr\n- DOC-001: okänd\n"
        "- DOC-005: alla-anstallda\n- DOC-005: extern-revisor"
    ) in sections
    assert "## Dubblerat ID\n- DOC-001" in sections
    assert (
        "## Datum saknas eller är ogiltigt\n- DOC-001: 2026-13-01\n- None: saknas"
        in sections
    )
    assert (
        "## Chunkning\n"
        "- Dokumenten kunde inte chunkas: documents[3]: fältet 'id' saknas" in sections
    )


@pytest.mark.parametrize(
    ("field", "heading"),
    [("classification", "Per klassning"), ("department", "Per avdelning")],
)
def test_report_counts_an_empty_field_with_the_missing_ones(
    run_script: ScriptRunner, tmp_path: Path, field: str, heading: str,
) -> None:
    data = clean_data()
    [doc] = data["documents"]
    absent = {key: value for key, value in doc.items() if key != field}
    data["documents"] = [doc | {field: ""}, doc | {field: None}, absent]

    result = run_script("main.py", write_data(tmp_path, data))

    assert f"## {heading}\n- saknas: 3" in result.out.split("\n\n")


@pytest.mark.parametrize("missing", ["", None])
def test_report_lists_an_empty_date_as_missing(
    run_script: ScriptRunner, tmp_path: Path, missing: str | None,
) -> None:
    file = write_data(tmp_path, with_document(last_modified=missing))

    sections = run_script("main.py", file).out.split("\n\n")

    assert "## Datum saknas eller är ogiltigt\n- DOC-001: saknas" in sections


@pytest.mark.parametrize("second", [{"id": ""}, {"id": None}])
def test_report_flags_documents_without_an_id_as_duplicates(
    run_script: ScriptRunner, tmp_path: Path, second: dict[str, object],
) -> None:
    data = clean_data()
    [doc] = data["documents"]
    data["documents"] = [doc | {"id": ""}, doc | second]

    result = run_script("main.py", write_data(tmp_path, data))

    assert "## Dubblerat ID\n- saknas" in result.out.split("\n\n")


@pytest.mark.parametrize("missing", ["", None])
def test_report_keeps_the_id_saknas_apart_from_a_missing_id(
    run_script: ScriptRunner, tmp_path: Path, missing: str | None,
) -> None:
    data = clean_data()
    [doc] = data["documents"]
    data["documents"] = [doc | {"id": "saknas"}, doc | {"id": missing}]

    result = run_script("main.py", write_data(tmp_path, data))

    assert "## Dubblerat ID\n- Inga" in result.out.split("\n\n")


def test_report_counts_chunks(
    run_script: ScriptRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    data = clean_data()
    data["documents"][0]["text"] = "x" * 700

    result = run_script("main.py", write_data(tmp_path, data))

    assert "Antal chunkar: 2" in result.out


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "hittades inte."),
        (b"{inte json", "är inte en giltig JSON-fil."),
        (b"\xff{}", "är inte en giltig JSON-fil."),
        (NESTED_LISTS.encode(), "kunde inte läsas."),
        (LONG_NUMBER.encode(), "kunde inte läsas."),
        (b"[]", "har inte ett JSON-objekt överst."),
    ],
    ids=["missing", "not-json", "not-utf-8", "nested-lists", "a-long-number", "a-list"],
)
def test_unreadable_file_exits_with_one(
    run_script: ScriptRunner,
    tmp_path: Path,
    content: bytes | None,
    message: str,
) -> None:
    path = tmp_path / "documents.json"
    if content is not None:
        path.write_bytes(content)

    result = run_script("main.py", str(path))

    assert result.code == 1
    assert result.err == f"Filen '{path}' {message}\n"
    assert result.out == ""


NOT_LISTS_OF_STRINGS = (None, 7, "it", "", {"it": 1}, ["it", 1], [["it"]])
TWINS = [{"username": "per.vall", "groups": ["it"]}, {"username": "per.vall"}]
INVALID_USERS = {
    "users[0] (per.vall): fältet 'groups' måste vara en lista med strängar": [
        {"username": "per.vall", "groups": "hr"},
    ],
    "users[1] (per.vall): fältet 'username' är samma som i users[0]": TWINS,
}


def without(key: str) -> dict[str, Any]:
    return {name: value for name, value in clean_data().items() if name != key}


def with_document(**changes: object) -> dict[str, Any]:
    data = clean_data()
    return data | {"documents": [data["documents"][0] | changes]}


@pytest.mark.parametrize(
    ("data", "error"),
    [
        *[
            (without(key), f"'{key}' saknas")
            for key in ("company", "groups", "classifications", "documents", "users")
        ],
        *[
            (clean_data() | {key: None}, f"'{key}' saknas")
            for key in ("groups", "classifications", "documents", "users")
        ],
        *[
            (clean_data() | {key: value}, f"'{key}' måste vara en lista")
            for key in ("groups", "classifications", "documents", "users")
            for value in (7, "", {}, "it Internal", {"it": 1, "Internal": 1})
        ],
        *[
            (clean_data() | {key: [None]}, f"{key}[0]: posten måste vara ett objekt")
            for key in ("documents", "users")
        ],
        *[
            (
                with_document(**{key: ["it"]}),
                f"documents[0]: fältet '{key}' måste vara en sträng",
            )
            for key in ("id", "department", "classification")
        ],
        *[
            (
                with_document(allowed_groups=groups),
                (
                    "documents[0]: "
                    "fältet 'allowed_groups' måste vara en lista med strängar"
                ),
            )
            for groups in NOT_LISTS_OF_STRINGS
        ],
        (
            clean_data() | {"users": [{"groups": ["it"]}]},
            "users[0]: fältet 'username' saknas",
        ),
        *[
            (
                clean_data() | {"users": [{"username": "per.vall", "groups": groups}]},
                "users[0]: fältet 'groups' måste vara en lista med strängar",
            )
            for groups in NOT_LISTS_OF_STRINGS
        ],
        (
            clean_data() | {"users": TWINS},
            "users[1] (per.vall): fältet 'username' är samma som i users[0]",
        ),
        (
            clean_data()
            | {"documents": [], "users": [{"username": "per.vall", "groups": None}]},
            "users[0]: fältet 'groups' måste vara en lista med strängar",
        ),
    ],
)
def test_data_the_report_cannot_read_exits_with_one(
    run_script: ScriptRunner, tmp_path: Path, data: dict[str, Any], error: str,
) -> None:
    result = run_script("main.py", write_data(tmp_path, data))

    assert (result.code, result.out) == (1, "")
    assert result.err == f"Rapporten kunde inte skapas: {error}\n"
    assert not (tmp_path / "reports").exists()


def nested_lists(depth: int) -> str:
    return "[" * depth + "]" * depth


def lists_nested_almost_as_deep_as_json_can_read() -> str:
    depth = 1000
    try:
        while True:
            json.loads(nested_lists(depth))
            depth += depth // 8
    except RecursionError:
        return nested_lists(depth * 3 // 4)


@pytest.mark.parametrize("field", ["company", "last_modified", "username"])
def test_a_value_nested_too_deep_for_the_report_exits_with_one(
    run_script: ScriptRunner, tmp_path: Path, field: str,
) -> None:
    data = with_document(last_modified="last_modified") | {"company": "company"}
    data["users"] = [{"username": "username", "groups": ["it"]}]
    file = tmp_path / "documents.json"
    nested = lists_nested_almost_as_deep_as_json_can_read()
    text = json.dumps(data).replace(f'"{field}": "{field}"', f'"{field}": {nested}')
    file.write_text(text, encoding="utf-8")

    result = run_script("main.py", str(file))

    assert nested in text
    assert (result.code, result.out, result.err) == (
        1, "", "Rapporten kunde inte skapas: ett värde är för djupt nästlat\n",
    )
    assert not (tmp_path / "reports").exists()


@pytest.mark.parametrize("broken", UNENCODABLE)
@pytest.mark.parametrize("key", ["documents", "users"])
def test_a_report_that_cannot_be_encoded_exits_with_one(
    run_script: ScriptRunner, tmp_path: Path, key: str, broken: str,
) -> None:
    data = clean_data()
    data["documents"][0]["allowed_groups"] = []
    data[key][0]["id" if key == "documents" else "username"] = broken

    result = run_script("main.py", write_data(tmp_path, data))

    assert (result.code, result.out) == (1, "")
    assert result.err == (
        "Rapporten kunde inte skapas: den har tecken som inte går att skriva "
        "som UTF-8\n"
    )
    assert not (tmp_path / "reports").exists()


def test_a_text_that_cannot_be_encoded_and_is_not_in_the_report_changes_nothing(
    run_script: ScriptRunner, tmp_path: Path,
) -> None:
    file = write_data(tmp_path, with_document(text="\ud800", title="\ud800"))

    assert run_script("main.py", file).out == CLEAN_REPORT + "\n"


@pytest.mark.parametrize("argument", ["", "."])
def test_a_path_that_is_not_a_file_exits_with_one(
    run_script: ScriptRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    argument: str,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = run_script("main.py", argument)

    assert (result.code, result.out, result.err) == (
        1,
        "",
        f"Filen '{argument}' kunde inte läsas.\n",
    )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["documents.json/x", "x" * 300])
def test_a_path_the_system_cannot_open_exits_with_one_and_a_short_error(
    run_script: ScriptRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "documents.json").write_text("{}", encoding="utf-8")

    result = run_script("main.py", name)

    assert (result.code, result.out) == (1, "")
    assert result.err.startswith(f"Filen '{name}' ")
    assert result.err.count("\n") == 1


def test_a_line_break_in_an_argument_does_not_split_the_error(
    run_script: ScriptRunner, tmp_path: Path,
) -> None:
    name, shown = (f"a{breaks}b" for breaks in (LINE_BREAKS, LINE_BREAKS_ESCAPED))
    file = write_data(tmp_path, clean_data())

    missing = run_script("main.py", name)
    unknown = [
        run_script("main.py", file, command, "--user", name, "--query", "x")
        for command in ("search", "semantic", "ask")
    ]

    assert missing.err.startswith(f"Filen '{shown}' ")
    assert missing.err.count("\n") == 1
    assert [run.err for run in unknown] == [f"Okänd användare: {shown}\n"] * 3


def test_a_file_the_system_refuses_to_read_exits_with_one(
    run_script: ScriptRunner,
    tmp_path: Path,
) -> None:
    path = tmp_path / "documents.json"
    path.write_text("{}", encoding="utf-8")
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("this user reads a file with mode 000, as root and Windows do")

    result = run_script("main.py", str(path))

    assert (result.code, result.out, result.err) == (
        1,
        "",
        f"Filen '{path}' kunde inte läsas.\n",
    )


def test_report_is_written_when_stdout_is_closed(
    run_script: ScriptRunner, repository: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = repository / "reports" / "report.md"
    committed = (ROOT / "reports" / "report.md").read_text(encoding="utf-8")

    with monkeypatch.context() as closed:
        closed.setattr("sys.stdout", None)
        result = run_script(*MAIN)

    assert result.code == 0
    assert saved.read_text(encoding="utf-8") == committed


def test_errors_go_to_stdout_when_stderr_is_closed(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    openai.responses.append(httpx.Response(429, json={}))

    with monkeypatch.context() as closed:
        closed.setattr("sys.stderr", None)
        retried = run_script(*MAIN, "embed")
        unknown = run_script(*MAIN, "search", "--user", "okänd", "--query", "a")

    assert retried.code == 0
    assert retried.out.splitlines()[:2] == [
        "försök 1/3 misslyckades: status 429, kod None",
        "Modell: text-embedding-3-small",
    ]
    assert len(openai.requests) == 4
    assert (tmp_path / "cache" / "embeddings.json").exists()
    assert (unknown.code, unknown.out) == (1, "Okänd användare: okänd\n")


@pytest.mark.parametrize("in_environment", [False, True])
@pytest.mark.parametrize("api_command", API_COMMANDS, indirect=True)
def test_the_key_comes_from_the_environment_before_dotenv(
    api_command: list[str],
    dotenv_key: DotenvKey,
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    *,
    in_environment: bool,
) -> None:
    key = API_KEY if in_environment else DOTENV_KEY
    if in_environment:
        monkeypatch.setenv("OPENAI_API_KEY", API_KEY)

    result = run_script(*api_command)

    assert result.code == 0
    expected_path = ROOT / ".env" if api_command == CHECK_LEAKS else None
    assert set(dotenv_key.paths) == {expected_path}
    requests = dotenv_key.openai.requests
    assert {request["headers"]["Authorization"] for request in requests} == {
        f"Bearer {key}",
    }
    assert key_fragments_in(result.shown, key) == []


@pytest.mark.parametrize(
    ("query", "shown"),
    [
        ("nv-", "DOC-007-p6-c0\nDOC-010-p9-c0\n2 träffar\n"),
        ("nv-07", "DOC-007-p6-c0\n1 träff\n"),
        ("nv-01", "0 träffar\n"),
    ],
)
def test_search_lists_visible_chunks(
    run_script: ScriptRunner, query: str, shown: str,
) -> None:
    result = run_script(*MAIN, "search", "--user", "revisor.extern", "--query", query)

    assert (result.code, result.out) == (0, shown)


@pytest.mark.parametrize("doc_id", UNENCODABLE)
def test_search_stops_only_when_a_hit_has_an_id_that_cannot_be_encoded(
    run_script: ScriptRunner, tmp_path: Path, doc_id: str,
) -> None:
    data = clean_data()
    [document] = data["documents"]
    data["documents"] = [document, document | {"id": doc_id, "text": "skrivare"}]
    search = ["main.py", write_data(tmp_path, data), "search", "--user"]

    hit = run_script(*search, "per.vall", "--query", "r")
    no_hit = run_script(*search, "per.vall", "--query", "servrar")
    hidden = run_script(*search, "gäst", "--query", "r")

    assert (hit.code, hit.out, hit.err) == (1, "", UNSENDABLE_DOCUMENT)
    assert (no_hit.code, no_hit.out) == (0, "DOC-001-p0-c0\n1 träff\n")
    assert (hidden.code, hidden.out) == (0, "0 träffar\n")


@pytest.mark.parametrize(
    ("changes", "query"),
    [
        *[({"id": doc_id}, "a") for doc_id in UNENCODABLE],
        *[({"text": text}, "a") for text in UNENCODABLE],
        ({}, "\udcff"),
    ],
)
def test_semantic_stops_before_any_request_when_something_cannot_be_encoded(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    tmp_path: Path,
    changes: dict[str, str],
    query: str,
) -> None:
    data = clean_data()
    run_script("main.py", write_data(tmp_path, data), "embed")
    openai.requests.clear()
    data["documents"][0] |= changes
    semantic = ["main.py", write_data(tmp_path, data), "semantic", "--query", query]

    result = run_script(*semantic, "--user", "per.vall")

    assert (result.code, result.out, result.err) == (1, "", UNSENDABLE_INPUT)
    assert openai.requests == []


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize(
    ("query", "error"),
    [
        ("", "Frågan saknar text\n"),
        (" \t\n\u00a0", "Frågan saknar text\n"),
        ("å" * 4096 + "a", "Frågan är längre än 8192 byte\n"),
        ("a" * 100_000, "Frågan är längre än 8192 byte\n"),
    ],
    ids=["empty", "blank", "one-byte-too-long", "100000-characters"],
)
@pytest.mark.parametrize("command", ["semantic", "ask"])
def test_a_blank_or_too_long_question_stops_before_any_request(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    command: str,
    query: str,
    error: str,
) -> None:
    result = run_script(*MAIN, command, "--user", "per.vall", "--query", query)

    assert (result.code, result.out, result.err) == (1, "", error)
    assert openai.requests == []


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize("command", ["semantic", "ask"])
def test_the_longest_question_is_sent_as_it_is(
    openai: FakeOpenAI, run_script: ScriptRunner, command: str,
) -> None:
    query = " " + "å" * 4095 + "a"

    result = run_script(*MAIN, command, "--user", "per.vall", "--query", query)

    assert result.code == 0
    assert [request["json"]["input"] for request in openai.requests] == [[query]]


@pytest.mark.usefixtures("openai")
@pytest.mark.parametrize("field", ["id", "text"])
def test_a_hidden_document_that_cannot_be_encoded_does_not_stop_semantic(
    run_script: ScriptRunner, tmp_path: Path, field: str,
) -> None:
    data = clean_data()
    data["documents"][0][field] = "\ud800"
    file = write_data(tmp_path, data)

    result = run_script(
        "main.py", file, "semantic", "--user", "gäst", "--query", "a",
    )

    assert (result.code, result.out, result.err) == (0, "0 träffar\n", "")


@pytest.mark.parametrize("text", UNENCODABLE)
def test_embed_stops_before_any_request_when_a_text_cannot_be_encoded(
    openai: FakeOpenAI, run_script: ScriptRunner, tmp_path: Path, text: str,
) -> None:
    data = clean_data()
    [document] = data["documents"]
    data["documents"] = [document, document | {"allowed_groups": [], "text": text}]

    result = run_script("main.py", write_data(tmp_path, data), "embed")

    assert (result.code, result.out, result.err) == (1, "", UNSENDABLE_DOCUMENT)
    assert openai.requests == []


@pytest.mark.usefixtures("no_dotenv")
@pytest.mark.parametrize("command", ["search", "semantic", "ask"])
def test_an_unknown_user_exits_with_one_before_the_key_is_read(
    run_script: ScriptRunner,
    command: str,
) -> None:
    result = run_script(*MAIN, command, "--user", "okänd", "--query", "a")

    assert (result.code, result.out, result.err) == (1, "", "Okänd användare: okänd\n")


@pytest.mark.parametrize("command", ["search", "embed", "semantic", "ask", "eval"])
def test_invalid_documents_exit_with_one(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    tmp_path: Path,
    command: str,
) -> None:
    data = clean_data()
    data["documents"][0]["size_kb"] = "1"
    needs_a_user = command in {"search", "semantic", "ask"}
    arguments = ["--user", "per.vall", "--query", "a"] if needs_a_user else []

    result = run_script("main.py", write_data(tmp_path, data), command, *arguments)

    assert (result.code, result.out) == (1, "")
    assert result.err == (
        "Dokumenten kunde inte chunkas: documents[0] (DOC-001): "
        "fältet 'size_kb' måste vara ett heltal\n"
    )
    assert openai.requests == []


@pytest.mark.parametrize("error", INVALID_USERS)
@pytest.mark.parametrize("command", ["search", "semantic", "ask", "eval"])
def test_invalid_users_exit_with_one(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    tmp_path: Path,
    command: str,
    error: str,
) -> None:
    data = clean_data() | {"users": INVALID_USERS[error]}
    arguments = [] if command == "eval" else ["--user", "per.vall", "--query", "a"]

    result = run_script("main.py", write_data(tmp_path, data), command, *arguments)

    assert (result.code, result.out) == (1, "")
    assert result.err == f"Användarna kunde inte läsas: {error}\n"
    assert openai.requests == []


@pytest.mark.usefixtures("no_dotenv")
@pytest.mark.parametrize("empty_key", [False, True])
@pytest.mark.parametrize(
    "command",
    [
        ["embed"],
        ["semantic", "--user", "per.vall", "--query", "a"],
        ["ask", "--user", "per.vall", "--query", "a"],
        ["eval"],
        ["eval", "--answers"],
    ],
)
def test_api_commands_need_a_key_before_they_read_the_documents(
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    command: list[str],
    *,
    empty_key: bool,
) -> None:
    if empty_key:
        monkeypatch.setenv("OPENAI_API_KEY", "")
    data = clean_data()
    del data["documents"][0]["id"]

    result = run_script("main.py", write_data(tmp_path, data), *command)

    assert (result.code, result.out, result.err) == (
        1,
        "",
        "OPENAI_API_KEY saknas i miljön eller .env\n",
    )


@pytest.mark.parametrize("top_k", ["0", "-1"])
def test_semantic_rejects_top_k_below_one(run_script: ScriptRunner, top_k: str) -> None:
    result = run_script(
        *MAIN, "semantic", "--user", "per.vall", "--query", "a", "--top-k", top_k,
    )

    assert result.code == 2
    assert result.err.endswith("error: --top-k måste vara minst 1\n")


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize(
    ("top_k", "hits", "last_line"),
    [([], 5, "5 träffar"), (["--top-k", "1"], 1, "1 träff")],
)
def test_semantic_shows_top_k_hits_and_five_by_default(
    run_script: ScriptRunner,
    top_k: list[str],
    hits: int,
    last_line: str,
) -> None:
    result = run_script(*SEMANTIC, *top_k)

    lines = result.out.splitlines()
    assert (result.code, result.err) == (0, "")
    assert len(lines) == hits + 1
    assert lines[-1] == last_line


@pytest.mark.parametrize(
    "arguments",
    [
        ["search", "--query", "a"],
        ["search", "--user", "per.vall"],
        ["semantic", "--query", "a"],
        ["semantic", "--user", "per.vall"],
        ["ask", "--query", "a"],
        ["ask", "--user", "per.vall"],
        ["search", "--user", "per.vall", "--query", "a", "--bogus"],
        ["semantic", "--user", "per.vall", "--query", "a", "--bogus"],
        ["ask", "--user", "per.vall", "--query", "a", "--top-k", "5"],
        ["--bogus"],
    ],
)
def test_missing_or_unknown_arguments_exit_with_two(
    run_script: ScriptRunner,
    arguments: list[str],
) -> None:
    result = run_script(*MAIN, *arguments)

    assert (result.code, result.out) == (2, "")
    assert "error: " in result.err


def test_embed_reports_cache_use(
    openai: FakeOpenAI, run_script: ScriptRunner, repository: Path,
) -> None:
    first = run_script(*MAIN, "embed")
    second = run_script(*MAIN, "embed")

    assert first.out.splitlines()[:6] == [
        "Modell: text-embedding-3-small",
        "Chunkar: 90",
        "Träffar i cache: 0",
        "Nya embeddings: 90",
        "Tokens: 9",
        "Dimensioner: 8",
    ]
    assert second.out.splitlines()[2:5] == [
        "Träffar i cache: 90",
        "Nya embeddings: 0",
        "Tokens: 0",
    ]
    cache = repository / ".cache" / "embeddings.json"
    assert first.out.splitlines()[6] == f"Cache: {cache}"
    assert len(openai.requests) == 3
    for run in (first, second):
        assert key_fragments_in(run.shown) == []


@pytest.mark.usefixtures("filled_cache")
def test_semantic_ranks_only_what_the_user_may_see(run_script: ScriptRunner) -> None:
    result = run_script(
        *MAIN, "semantic", "--user", "revisor.extern", "--query", "lön",
        "--top-k", "10",
    )

    assert (result.code, result.err) == (0, "")
    assert result.out == (
        "0.960  DOC-007-p6-c0  MARKÖR NV-07 Kvartalsrapporten avser perioden "
        "1 juli\u201330 september 2026 och har s\n"
        "0.845  DOC-010-p9-c2  chefen och ekonomichefen senast tre bankdagar "
        "före utbetalning. Den genomsnittli\n"
        "0.798  DOC-010-p9-c1  t med separat behörighet. Därutöver finns en "
        "checkkredit på 15 miljoner kronor k\n"
        "0.796  DOC-010-p9-c0  MARKÖR NV-10 Dokumentet beskriver företagets "
        "bankkonton, behörigheter och betalf\n"
        "0.774  DOC-007-p6-c1  elseresultatet blev 6,9 miljoner kronor, "
        "motsvarande en rörelsemarginal på 6,6 p\n"
        "0.675  DOC-007-p6-c2  ,2 miljoner kronor. Under kvartalet amorterades "
        "3 miljoner kronor på det långfri\n"
        "6 träffar\n"
    )


@pytest.mark.parametrize(
    ("api_command", "out", "err"),
    [
        (EMBED, "", f"Embedding misslyckades: {REJECTED_KEY}\n"),
        (SEMANTIC, "", f"Embedding misslyckades: {REJECTED_KEY}\n"),
        (ASK, "", f"Embedding misslyckades: {REJECTED_KEY}\n"),
        (EVAL, "", f"Embedding misslyckades: {REJECTED_KEY}\n"),
        (CHECK_LEAKS, f"FEL embedding misslyckades: {REJECTED_KEY}\n", ""),
    ],
    indirect=["api_command"],
)
def test_a_rejected_key_exits_with_one_without_the_key_or_the_body(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    api_command: list[str],
    out: str,
    err: str,
) -> None:
    body = {
        "error": {
            "code": API_KEY,
            "message": f"Incorrect API key provided: {API_KEY}",
        },
    }
    openai.responses.append(httpx.Response(401, json=body))

    result = run_script(*api_command)

    assert (result.code, result.out, result.err) == (1, out, err)
    assert key_fragments_in(result.shown) == []
    assert len(openai.requests) == 1


@pytest.mark.parametrize("status", [429, 500])
@pytest.mark.parametrize("api_command", API_COMMANDS, indirect=True)
def test_a_key_in_the_error_code_stays_out_of_every_retry(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    api_command: list[str],
    status: int,
) -> None:
    body = {
        "error": {
            "code": API_KEY,
            "message": f"Incorrect API key provided: {API_KEY}",
        },
    }
    openai.responses.extend([httpx.Response(status, json=body)] * 3)

    result = run_script(*api_command)

    assert result.code == 1
    assert f"gav upp efter 3 försök: status {status}, kod dold" in result.shown
    assert key_fragments_in(result.shown) == []


@pytest.mark.parametrize("api_command", API_COMMANDS, indirect=True)
def test_the_key_goes_unchanged_to_openai_only_and_never_to_the_output(
    openai: FakeOpenAI, run_script: ScriptRunner, api_command: list[str],
) -> None:
    openai.responses.extend(
        [httpx.Response(500, json={}), httpx.ConnectError("refused")],
    )

    result = run_script(*api_command)

    assert result.code == 0
    assert len(openai.requests) > 2
    assert {
        (request["url"], request["headers"]["Authorization"])
        for request in openai.requests
    } == {("https://api.openai.com/v1/embeddings", f"Bearer {API_KEY}")}
    assert "försök 2/3 misslyckades: ConnectError" in result.out + result.err
    assert key_fragments_in(result.shown) == []


@pytest.mark.parametrize("api_command", API_COMMANDS, indirect=True)
def test_spaces_around_the_key_for_openai_are_refused_and_not_stripped(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    api_command: list[str],
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", f" {API_KEY} ")

    result = run_script(*api_command)

    message = "misslyckades: nyckeln är tom eller har otillåtna tecken\n"
    assert (result.code, openai.requests) == (1, [])
    assert (result.out + result.err).endswith(message)
    assert (result.out + result.err).count("\n") == 1
    assert key_fragments_in(result.shown) == []


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize("ending", [" ", "å"])
@pytest.mark.parametrize("command", [ASK, EVAL_ANSWERS, CHECK_ANSWERS])
def test_a_key_that_claude_cannot_get_stops_before_any_request(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    command: list[str],
    ending: str,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", f"{ANTHROPIC_KEY}{ending}")

    result = run_script(*command)

    reason = "misslyckades: nyckeln är tom eller har otillåtna tecken\n"
    shown = (
        (f"FEL anropet till Claude {reason}", "")
        if command == CHECK_ANSWERS
        else ("", f"Anropet till Claude {reason}")
    )
    assert (result.code, (result.out, result.err)) == (1, shown)
    assert openai.requests == []
    assert key_fragments_in(result.shown, ANTHROPIC_KEY) == []


def refuse_to_read(path: Path) -> None:
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("this user reads a file with mode 000, as root and Windows do")


def write_a_byte_that_is_not_utf_8(path: Path) -> None:
    path.write_bytes(path.read_bytes() + b"# \xff\n")


def write_a_nul_after_the_key(path: Path) -> None:
    path.write_text(f"OPENAI_API_KEY={DOTENV_KEY}\0\n", encoding="utf-8")


@pytest.mark.parametrize(
    "spoil",
    [refuse_to_read, write_a_byte_that_is_not_utf_8, write_a_nul_after_the_key],
)
@pytest.mark.parametrize("command", [*API_COMMANDS, CHECK_ANSWERS])
def test_a_dotenv_file_that_cannot_be_read_exits_with_one(
    dotenv_key: DotenvKey,
    run_script: ScriptRunner,
    tmp_path: Path,
    command: list[str],
    spoil: Callable[[Path], None],
) -> None:
    spoil(tmp_path / ".env")

    result = run_script(*command)

    shown = (
        ("FEL filen '.env' kunde inte läsas\n", "")
        if command[0] == "check_leaks.py"
        else ("", "Filen '.env' kunde inte läsas.\n")
    )
    assert (result.code, (result.out, result.err)) == (1, shown)
    assert dotenv_key.openai.requests == []
    assert key_fragments_in(result.shown, DOTENV_KEY) == []


@pytest.mark.parametrize(
    ("command", "questions"),
    [
        (SEMANTIC, ["a"]),
        (ASK, ["a"]),
        (EVAL, EVAL_QUESTIONS),
        (CHECK_LEAKS, EVAL_QUESTIONS),
    ],
    ids=["semantic", "ask", "eval", "check-leaks"],
)
def test_a_search_sends_only_its_questions_and_leaves_the_cache_as_it_was(
    filled_cache: Path,
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    command: list[str],
    questions: list[str],
) -> None:
    before = filled_cache.read_bytes()

    result = run_script(*command)

    assert result.code == 0
    assert [request["json"]["input"] for request in openai.requests] == [questions]
    assert filled_cache.read_bytes() == before


@pytest.mark.parametrize(
    ("command", "visible"),
    [
        (SEMANTIC, CHUNKS_SEEN_BY_PER),
        (ASK, CHUNKS_SEEN_BY_PER),
        (EVAL, CHUNKS_SEEN_BY_THE_FIRST_USER),
        (CHECK_LEAKS, CHUNKS_SEEN_BY_THE_FIRST_USER),
    ],
    ids=["semantic", "ask", "eval", "check-leaks"],
)
def test_an_empty_cache_stops_a_search_before_any_request(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    cache_file: Path,
    command: list[str],
    visible: int,
) -> None:
    result = run_script(*command)

    assert (result.code, result.out, result.err) == missing_vectors(
        command, visible, visible,
    )
    assert openai.requests == []
    assert not cache_file.parent.exists()


@pytest.mark.parametrize("vector", UNUSABLE_VECTORS.values(), ids=UNUSABLE_VECTORS)
@pytest.mark.parametrize(
    "command",
    [SEMANTIC, ASK, EVAL, CHECK_LEAKS],
    ids=["semantic", "ask", "eval", "check-leaks"],
)
def test_an_unusable_vector_of_a_visible_chunk_stops_a_search_until_embed_runs(
    filled_cache: Path,
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    command: list[str],
    vector: object,
) -> None:
    spoil_vector(filled_cache, SEEN_BY_PER_ONLY, vector)

    stopped = run_script(*command)

    assert (stopped.code, stopped.out, stopped.err) == missing_vectors(
        command, 1, CHUNKS_SEEN_BY_PER,
    )
    assert openai.requests == []

    run_script(*EMBED)

    assert [request["json"]["input"] for request in openai.requests] == [
        [text_of(SEEN_BY_PER_ONLY)],
    ]
    assert run_script(*command).code == 0


@pytest.mark.parametrize("vector", UNUSABLE_VECTORS.values(), ids=UNUSABLE_VECTORS)
@pytest.mark.parametrize(
    ("command", "hidden"),
    [
        (
            [*MAIN, "semantic", "--user", "anna.berg", "--query", "a"],
            SEEN_BY_PER_ONLY,
        ),
        ([*MAIN, "ask", "--user", "anna.berg", "--query", "a"], SEEN_BY_PER_ONLY),
        (EVAL, SEEN_BY_NOBODY),
        (CHECK_LEAKS, SEEN_BY_NOBODY),
    ],
    ids=["semantic", "ask", "eval", "check-leaks"],
)
def test_an_unusable_vector_of_a_hidden_chunk_changes_nothing(
    filled_cache: Path,
    run_script: ScriptRunner,
    command: list[str],
    hidden: str,
    vector: object,
) -> None:
    complete = run_script(*command)
    spoil_vector(filled_cache, hidden, vector)

    result = run_script(*command)

    assert result.code == 0
    assert result == complete


@pytest.mark.parametrize(
    "content",
    [b"{inte json", b"\xff{}", b"[]"],
    ids=["not-json", "not-utf-8", "a-json-list"],
)
def test_an_unreadable_cache_stops_semantic_until_embed_rebuilds_it(
    filled_cache: Path,
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    content: bytes,
) -> None:
    filled_cache.write_bytes(content)

    stopped = run_script(*SEMANTIC)

    assert (stopped.code, stopped.out, stopped.err) == missing_vectors(
        SEMANTIC, CHUNKS_SEEN_BY_PER, CHUNKS_SEEN_BY_PER,
    )
    assert openai.requests == []

    rebuilt = run_script(*EMBED)

    assert "Nya embeddings: 90" in rebuilt.out.splitlines()
    assert run_script(*SEMANTIC).code == 0


@pytest.mark.parametrize(
    ("command", "out"),
    [
        ("search", "0 träffar\n"),
        ("semantic", "0 träffar\n"),
        ("ask", "Inget underlag för frågan\n"),
    ],
)
def test_nothing_to_search_gives_the_empty_result_without_a_request(
    openai: FakeOpenAI,
    run_script: ScriptRunner,
    tmp_path: Path,
    command: str,
    out: str,
) -> None:
    data = clean_data()
    everything: list[object] = data["documents"]
    nothing: list[object] = []
    results = [
        run_script(
            "main.py", write_data(tmp_path, data | {"documents": documents}), command,
            "--user", username, "--query", "a",
        )
        for username, documents in [("gäst", everything), ("per.vall", nothing)]
    ]

    assert [(run.code, run.out, run.err) for run in results] == [(0, out, "")] * 2
    assert openai.requests == []


@pytest.fixture
def cache_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Path]:
    monkeypatch.setattr(httpx, "post", FakeOpenAI().post)
    monkeypatch.setattr("time.sleep", no_sleep)
    monkeypatch.setenv("OPENAI_API_KEY", API_KEY)
    monkeypatch.chdir(tmp_path)
    paths: list[Path] = []
    stored: dict[str, list[float]] = {}

    def load(path: Path) -> dict[str, list[float]]:
        paths.append(path)
        return dict(stored)

    def save(path: Path, cache: dict[str, list[float]]) -> None:
        paths.append(path)
        stored.update(cache)

    monkeypatch.setattr(embeddings, "load_cache", load)
    monkeypatch.setattr(embeddings, "check_cache_can_be_saved", paths.append)
    monkeypatch.setattr(embeddings, "save_cache", save)
    monkeypatch.setattr(embeddings, "EMBEDDING_DIMENSIONS", FAKE_DIMENSIONS)
    return paths


@pytest.mark.parametrize("command", API_COMMANDS)
def test_the_cache_lives_in_the_repository_whatever_the_working_directory(
    cache_paths: list[Path],
    run_script: ScriptRunner,
    tmp_path: Path,
    repository: Path,
    command: list[str],
) -> None:
    run_script(*EMBED)
    embedded = set(cache_paths)
    cache_paths.clear()

    result = run_script(*command)

    folder = ROOT if command == CHECK_LEAKS else repository
    assert result.code == 0
    assert embedded == {repository / ".cache" / "embeddings.json"}
    assert set(cache_paths) == {folder / ".cache" / "embeddings.json"}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.usefixtures("openai")
@pytest.mark.parametrize(
    ("command", "name"),
    [(MAIN, "report.md"), (EVAL, "eval.md"), (EVAL_ANSWERS, "eval.md")],
    ids=["report", "eval", "eval-answers"],
)
def test_reports_are_saved_in_the_repository_whatever_the_working_directory(
    run_script: ScriptRunner,
    tmp_path: Path,
    repository: Path,
    command: list[str],
    name: str,
) -> None:
    unrelated = tmp_path / "reports" / name
    unrelated.parent.mkdir()
    unrelated.write_text("en annan rapport", encoding="utf-8")
    run_script(*EMBED)

    result = run_script(*command)

    assert (result.code, result.err) == (0, "")
    assert unrelated.read_text(encoding="utf-8") == "en annan rapport"
    assert list(unrelated.parent.iterdir()) == [unrelated]
    saved = (repository / "reports" / name).read_text(encoding="utf-8")
    assert saved + "\n" == result.out
