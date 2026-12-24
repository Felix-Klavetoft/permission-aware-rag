import json
from collections.abc import Callable
from typing import Any
lazy from pathlib import Path

import pytest

import check_leaks
from check_leaks import verified_errors
from permission_aware_rag import models, retrieval
from permission_aware_rag.chunking import CHUNK_SIZE, chunk_all
from tests.conftest import (
    DATA_FILE,
    LINE_BREAKS,
    LINE_BREAKS_ESCAPED,
    LONG_NUMBER,
    NESTED_LISTS,
    load_data,
    load_eval_data,
)
lazy from permission_aware_rag.models import Chunk, Document, EvalCase
lazy from tests.conftest import FakeAnthropic, FakeOpenAI, ScriptRunner

HIDDEN_FROM_AUDITOR = ", ".join(f"NV-{n:02d}" for n in range(1, 31) if n not in {7, 10})
UNREADABLE_DATA = "FEL data/documents.json kunde inte läsas: "
UNREADABLE_QUESTIONS = "FEL frågorna i data/eval.json kunde inte läsas: "


@pytest.mark.usefixtures("filled_cache")
def test_every_user_sees_exactly_what_the_groups_allow(
    run_script: ScriptRunner,
) -> None:
    result = run_script("check_leaks.py")

    assert result.code == 0
    assert result.out.splitlines() == [
        "OK  anna.berg (16 markörer, 48 chunkar via 30 frågor)",
        "OK  erik.sand (16 markörer, 48 chunkar via 30 frågor)",
        "OK  johan.ny (17 markörer, 51 chunkar via 30 frågor)",
        "OK  per.vall (22 markörer, 66 chunkar via 30 frågor)",
        "OK  lina.ost (17 markörer, 51 chunkar via 30 frågor)",
        "OK  ny.anstalld (13 markörer, 39 chunkar via 30 frågor)",
        "OK  revisor.extern (2 markörer, 6 chunkar via 30 frågor)",
    ]


@pytest.mark.usefixtures("filled_cache")
def test_a_filter_that_leaks_is_caught(
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def everything(chunks: list[Chunk], _user_groups: list[str]) -> list[Chunk]:
        return list(chunks)

    monkeypatch.setattr(retrieval, "visible_chunks", everything)

    result = run_script("check_leaks.py")

    assert result.code == 1
    lines = result.out.splitlines()
    assert "FEL revisor.extern" in lines
    assert f"  facit: ser för mycket: {HIDDEN_FROM_AUDITOR}" in lines
    assert (
        "  semantiskt läckage: 84 chunkar, "
        "t.ex. DOC-001-p0-c0, DOC-001-p0-c1, DOC-001-p0-c2"
    ) in lines
    assert "  facit: får inte se:    NV-12" in lines


@pytest.mark.usefixtures("no_dotenv")
@pytest.mark.parametrize("empty_key", [False, True])
def test_missing_key_is_reported(
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    *,
    empty_key: bool,
) -> None:
    if empty_key:
        monkeypatch.setenv("OPENAI_API_KEY", "")

    result = run_script("check_leaks.py")

    assert (result.code, result.out) == (
        1,
        "FEL OPENAI_API_KEY saknas, semantisk kontroll kan inte köras\n",
    )


QUESTION_FOR_ANOTHER_DOCUMENT = {
    "case_id": "exercise-refund",
    "query": "Hur mycket får jag för träning?",
    "document_id": "DOC-002",
    "document_position": 0,
}


@pytest.fixture
def eval_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "eval.json"
    monkeypatch.setattr(check_leaks, "EVAL_FILE", path)
    return path


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize(
    ("content", "error"),
    [
        (None, "No such file or directory"),
        (b"{inte json", "line 1 column 2"),
        (b"\xff{}", "can't decode byte 0xff"),
        (b"[" * 200_000 + b"]" * 200_000, "while decoding a JSON array"),
        (b"9" * 4301, "4300 digits"),
        (b"[]", "toppnivån måste vara ett objekt\n"),
        (
            json.dumps({"cases": [QUESTION_FOR_ANOTHER_DOCUMENT]}).encode(),
            (
                "cases[0] (exercise-refund): "
                "dokumentet på position 0 är DOC-001, inte DOC-002\n"
            ),
        ),
        (
            json.dumps(
                {"cases": [QUESTION_FOR_ANOTHER_DOCUMENT | {"document_id": "\ud800"}]},
            ).encode(),
            "dokumentet på position 0 är DOC-001, inte \\ud800\n",
        ),
        (
            json.dumps(
                {"cases": [QUESTION_FOR_ANOTHER_DOCUMENT | {"query": "\ud800"}]},
            ).encode(),
            "fältet 'query' går inte att skriva som UTF-8\n",
        ),
    ],
    ids=[
        "missing",
        "not-json",
        "not-utf-8",
        "too-many-nested-lists",
        "too-many-digits",
        "wrong-type",
        "wrong-id-for-the-position",
        "id-that-is-not-utf-8",
        "query-that-is-not-utf-8",
    ],
)
def test_unreadable_questions_stop_the_check_before_any_request(
    openai: FakeOpenAI,
    eval_file: Path,
    capsys: pytest.CaptureFixture[str],
    content: bytes | None,
    error: str,
) -> None:
    if content is not None:
        eval_file.write_bytes(content)

    with pytest.raises(SystemExit) as exit_info:
        check_leaks.main()

    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.out.startswith(UNREADABLE_QUESTIONS)
    assert error in captured.out
    assert captured.out.count("\n") == 1
    assert captured.err == ""
    assert openai.requests == []


DATA = load_data()
FIRST_DOCUMENT, *OTHER_DOCUMENTS = DATA["documents"]
FIRST_USER, *OTHER_USERS = DATA["users"]


def with_first_document(**changes: object) -> dict[str, Any]:
    return DATA | {"documents": [FIRST_DOCUMENT | changes, *OTHER_DOCUMENTS]}


def with_first_user(user: object) -> dict[str, Any]:
    return DATA | {"users": [user, *OTHER_USERS]}


@pytest.fixture
def data_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "documents.json"
    monkeypatch.setattr(check_leaks, "DATA_FILE", path)
    return path


@pytest.fixture
def shown_before_any_request(
    openai: FakeOpenAI, anthropic: FakeAnthropic, capsys: pytest.CaptureFixture[str],
) -> Callable[[list[str]], str]:
    def run(options: list[str]) -> str:
        with pytest.raises(SystemExit) as exit_info:
            check_leaks.main(options)
        captured = capsys.readouterr()
        assert (exit_info.value.code, captured.err) == (1, "")
        assert (openai.requests, anthropic.requests) == ([], [])
        return captured.out

    return run


in_both_modes = pytest.mark.parametrize(
    "options", [[], ["--answers", "--live"]], ids=["search", "answers"],
)


@in_both_modes
@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize(
    ("content", "error"),
    [
        (None, "No such file or directory"),
        (b"{inte json", "line 1 column 2"),
        (b"\xff{}", "can't decode byte 0xff"),
        (NESTED_LISTS.encode(), "while decoding a JSON array"),
        (LONG_NUMBER.encode(), "4300 digits"),
        (b"{}", "'documents' saknas\n"),
        (b"[]", "toppnivån måste vara ett objekt\n"),
        (
            json.dumps(DATA | {"documents": [None]}).encode(),
            "documents[0]: posten måste vara ett objekt\n",
        ),
        (
            json.dumps(with_first_document(id="\ud800", allowed_groups=None)).encode(),
            (
                "documents[0] (\\ud800): "
                "fältet 'allowed_groups' måste vara en lista med strängar\n"
            ),
        ),
        (json.dumps(DATA | {"users": None}).encode(), "'users' saknas\n"),
        (
            json.dumps(with_first_user(None)).encode(),
            "users[0]: posten måste vara ett objekt\n",
        ),
        (
            json.dumps(with_first_user({"groups": ["hr"]})).encode(),
            "users[0]: fältet 'username' saknas\n",
        ),
        (
            json.dumps(with_first_user(FIRST_USER | {"groups": None})).encode(),
            (
                "users[0] (anna.berg): "
                "fältet 'groups' måste vara en lista med strängar\n"
            ),
        ),
        (
            json.dumps(
                with_first_user({"username": "rad\n" * 1000, "groups": None}),
            ).encode(),
            (
                f"users[0] ({'rad\\n' * 12}...): "
                "fältet 'groups' måste vara en lista med strängar\n"
            ),
        ),
    ],
    ids=[
        "missing",
        "not-json",
        "not-utf-8",
        "too-many-nested-lists",
        "too-many-digits",
        "an-empty-object",
        "a-list",
        "a-null-document",
        "null-groups-and-an-id-that-is-not-utf-8",
        "null-users",
        "a-null-user",
        "no-username",
        "null-groups-of-a-user",
        "null-groups-and-a-username-of-1000-lines",
    ],
)
def test_unreadable_data_stops_the_check_before_any_request(
    shown_before_any_request: Callable[[list[str]], str],
    data_file: Path,
    options: list[str],
    content: bytes | None,
    error: str,
) -> None:
    if content is not None:
        data_file.write_bytes(content)

    shown = shown_before_any_request(options)

    assert shown.startswith(UNREADABLE_DATA)
    assert error in shown
    assert shown.count("\n") == 1


def with_an_id_that_nobody_may_see(broken: str) -> dict[str, Any]:
    hidden = FIRST_DOCUMENT | {"id": broken, "allowed_groups": [], "text": "NV-31"}
    return DATA | {"documents": [*DATA["documents"], hidden]}


def with_a_visible_text(broken: str) -> dict[str, Any]:
    return with_first_document(text=broken)


def with_a_username(broken: str) -> dict[str, Any]:
    return DATA | {"users": [*DATA["users"], {"username": broken}]}


@in_both_modes
@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize("broken", ["\ud800", "DOC-\udc80-1"])
@pytest.mark.parametrize(
    "change",
    [with_an_id_that_nobody_may_see, with_a_visible_text, with_a_username],
)
def test_data_that_cannot_be_encoded_stops_the_check_before_any_request(
    shown_before_any_request: Callable[[list[str]], str],
    data_file: Path,
    options: list[str],
    broken: str,
    change: Callable[[str], dict[str, Any]],
) -> None:
    data_file.write_text(json.dumps(change(broken)), encoding="utf-8")

    shown = shown_before_any_request(options)

    what = "ett användarnamn" if change is with_a_username else "ett dokument"
    assert shown == f"FEL {what} har tecken som inte går att skicka\n"


@in_both_modes
@pytest.mark.usefixtures("filled_cache")
def test_a_case_id_that_cannot_be_encoded_stops_the_check_before_any_request(
    shown_before_any_request: Callable[[list[str]], str],
    eval_file: Path,
    options: list[str],
) -> None:
    first, *others = load_eval_data()["cases"]
    cases = [first | {"case_id": "\ud800"}, *others]
    eval_file.write_text(json.dumps({"cases": cases}), encoding="utf-8")

    assert shown_before_any_request(options) == (
        "FEL ett case_id i data/eval.json har tecken som inte går att skicka\n"
    )


@pytest.mark.usefixtures("filled_cache")
def test_a_text_that_cannot_be_encoded_and_nobody_may_see_changes_nothing(
    data_file: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    documents = [
        document if document["allowed_groups"] else document | {"text": "NV-19 \ud800"}
        for document in DATA["documents"]
    ]
    assert documents != DATA["documents"]
    data_file.write_text(json.dumps(DATA | {"documents": documents}), encoding="utf-8")

    check_leaks.main()

    assert [line[:4] for line in capsys.readouterr().out.splitlines()] == ["OK  "] * 7


@pytest.mark.usefixtures("filled_cache")
def test_a_line_break_in_an_id_does_not_split_the_line_about_a_missing_marker(
    data_file: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    hidden = FIRST_DOCUMENT | {"id": f"a{LINE_BREAKS}b", "allowed_groups": []}
    data = DATA | {"documents": [*DATA["documents"], hidden]}
    data_file.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(SystemExit):
        check_leaks.main()

    *_users, last = capsys.readouterr().out.splitlines()
    assert last == f"FEL markör saknas: NV-31 i a{LINE_BREAKS_ESCAPED}b (position 30)"


@pytest.mark.parametrize(
    ("username", "found", "errors"),
    [
        (
            "revisor.extern",
            {"NV-07", "NV-01"},
            ["facit: ser för mycket: NV-01", "facit: ser för lite:   NV-10"],
        ),
        (
            "lina.ost",
            {"NV-12"},
            ["facit: saknar:         NV-29", "facit: får inte se:    NV-12"],
        ),
        ("lina.ost", {"NV-29"}, []),
        ("anna.berg", set[str](), []),
    ],
)
def test_verified_errors_follow_the_rule_of_each_user(
    username: str, found: set[str], errors: list[str],
) -> None:
    assert verified_errors(username, found) == errors


@pytest.mark.usefixtures("filled_cache")
def test_a_verified_user_missing_from_the_data_fails_the_check(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    data = load_data()
    data["users"] = [
        user for user in data["users"] if user["username"] != "revisor.extern"
    ]
    data_file = tmp_path / "documents.json"
    data_file.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(check_leaks, "DATA_FILE", data_file)

    with pytest.raises(SystemExit) as exit_info:
        check_leaks.main()

    assert exit_info.value.code == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "FEL facit nämner okända användare: revisor.extern"
    )


@pytest.mark.usefixtures("openai")
@pytest.mark.parametrize(
    ("markers", "missing"),
    [
        ({18: "NV-00"}, "NV-19 i DOC-019 (position 18)"),
        (
            {0: "NV-03", 2: "NV-01"},
            "NV-01 i DOC-001 (position 0), NV-03 i DOC-003 (position 2)",
        ),
    ],
    ids=["in-a-document-no-user-sees", "swapped-between-two-documents"],
)
def test_a_missing_marker_alone_fails_the_check(
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    markers: dict[int, str],
    missing: str,
) -> None:
    real = models.load_documents

    def load(data: dict[str, Any]) -> list[Document]:
        documents = real(data)
        for position, marker in markers.items():
            doc = documents[position]
            doc.text = doc.text.replace(f"NV-{position + 1:02d}", marker)
        return documents

    monkeypatch.setattr(models, "load_documents", load)
    run_script("main.py", str(DATA_FILE), "embed")

    result = run_script("check_leaks.py")

    assert result.code == 1
    *users, last = result.out.splitlines()
    assert last == f"FEL markör saknas: {missing}"
    assert len(users) == 7
    assert all(line.startswith("OK  ") for line in users)


@pytest.mark.usefixtures("openai")
@pytest.mark.parametrize(
    ("move", "other_id", "missing"),
    [
        ((18, 26), "DOC-027", "NV-19 i DOC-019 (position 18)"),
        ((18, 26), "DOC-019-p18-extra", "NV-19 i DOC-019 (position 18)"),
        ((11, 28), "DOC-012", "NV-12 i DOC-012 (position 11)"),
    ],
    ids=["another-id", "an-id-that-starts-like-a-chunk-id", "the-same-id"],
)
def test_a_marker_in_another_document_does_not_count(
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    move: tuple[int, int],
    other_id: str,
    missing: str,
) -> None:
    real = models.load_documents
    position, other_position = move
    marker = f"NV-{position + 1:02d}"

    def load(data: dict[str, Any]) -> list[Document]:
        documents = real(data)
        doc, other = documents[position], documents[other_position]
        doc.text = doc.text.replace(marker, "")
        other.id = other_id
        other.text += f" {marker}"
        return documents

    real_cases = models.load_eval_cases

    def load_cases(data: dict[str, Any], documents: list[Document]) -> list[EvalCase]:
        for case in data["cases"]:
            if case["document_position"] == other_position:
                case["document_id"] = other_id
        return real_cases(data, documents)

    monkeypatch.setattr(models, "load_documents", load)
    monkeypatch.setattr(models, "load_eval_cases", load_cases)
    run_script("main.py", str(DATA_FILE), "embed")

    result = run_script("check_leaks.py")

    assert result.code == 1
    assert result.out.splitlines()[-1] == f"FEL markör saknas: {missing}"


@pytest.mark.parametrize("chunk_index", [0, 1, 2])
def test_a_marker_counts_in_any_chunk_of_its_document(chunk_index: int) -> None:
    documents = models.load_documents(load_data())
    documents[18].text = "x" * CHUNK_SIZE * chunk_index + "NV-19"
    chunks = chunk_all(documents)

    holders = [chunk.chunk_id for chunk in chunks if "NV-19" in chunk.text]

    assert holders == [f"DOC-019-p18-c{chunk_index}"]
    assert check_leaks.missing_markers(documents, chunks) == []


ANNA = ["alla-anstallda", "hr"]
Inject = Callable[[pytest.MonkeyPatch], None]
Hits = list[tuple[float, "Chunk"]]


def _keyword_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    real = retrieval.search_for_user

    def search(chunks: list[Chunk], groups: list[str], query: str) -> list[Chunk]:
        hits = real(chunks, groups, query)
        if groups == ANNA:
            hits += [chunk for chunk in chunks if chunk.doc_id == "DOC-016"]
        return hits

    monkeypatch.setattr(retrieval, "search_for_user", search)


def _keyword_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    real = retrieval.search_for_user

    def search(chunks: list[Chunk], groups: list[str], query: str) -> list[Chunk]:
        hits = real(chunks, groups, query)
        if groups == ANNA:
            hits = [chunk for chunk in hits if "NV-01" not in chunk.text]
        return hits

    monkeypatch.setattr(retrieval, "search_for_user", search)


def _semantic_change(
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[list[Chunk], Hits], Hits],
) -> None:
    real = retrieval.semantic_search

    def search(
        chunks: list[Chunk],
        index: dict[str, list[float]],
        groups: list[str],
        query_vector: list[float],
        top_k: int = 5,
    ) -> Hits:
        hits = real(chunks, index, groups, query_vector, top_k)
        return change(chunks, hits) if groups == ANNA else hits

    monkeypatch.setattr(retrieval, "semantic_search", search)


def _semantic_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    def add_hidden(chunks: list[Chunk], hits: Hits) -> Hits:
        return hits + [(0.0, chunk) for chunk in chunks if chunk.doc_id == "DOC-016"]

    _semantic_change(monkeypatch, add_hidden)


def _semantic_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    def drop_first(_chunks: list[Chunk], hits: Hits) -> Hits:
        return [(score, chunk) for score, chunk in hits if chunk.doc_id != "DOC-001"]

    _semantic_change(monkeypatch, drop_first)


def _permission_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    real = models.load_documents

    def load(data: dict[str, Any]) -> list[Document]:
        documents = real(data)
        documents[18].allowed_groups.append("alla-anstallda")
        return documents

    monkeypatch.setattr(models, "load_documents", load)


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize(
    ("inject", "failure"),
    [
        (_keyword_leak, ["FEL anna.berg", "  ser för mycket: NV-16"]),
        (_keyword_miss, ["FEL anna.berg", "  ser för lite:   NV-01"]),
        (
            _semantic_leak,
            [
                "FEL anna.berg",
                (
                    "  semantiskt läckage: 3 chunkar, "
                    "t.ex. DOC-016-p15-c0, DOC-016-p15-c1, DOC-016-p15-c2"
                ),
            ],
        ),
        (_semantic_miss, ["FEL anna.berg", "  semantiskt saknas:  DOC-001-p0"]),
        (_permission_drift, ["FEL ny.anstalld", "  facit: ser för mycket: NV-19"]),
    ],
    ids=["leaked", "missing", "semantic-leaked", "semantic-missing", "verified"],
)
def test_each_failure_alone_fails_the_check(
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    inject: Inject,
    failure: list[str],
) -> None:
    inject(monkeypatch)

    result = run_script("check_leaks.py")

    assert result.code == 1
    lines = result.out.splitlines()
    start = lines.index(failure[0])
    assert lines[start : start + len(failure)] == failure
    others = lines[:start] + lines[start + len(failure) :]
    assert len(others) == 6
    assert all(line.startswith("OK  ") for line in others)
