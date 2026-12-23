import errno
import json
import math
import os
import shutil
from dataclasses import dataclass
from typing import Any
lazy from collections.abc import Callable
lazy from pathlib import Path

import httpx
import pytest

from permission_aware_rag.embeddings import cache_key
from tests.conftest import (
    FAKE_DIMENSIONS,
    ROOT,
    fill_the_disk_under_reports,
    overlap_the_next_save_under_reports,
)
lazy from tests.conftest import FakeOpenAI, Run, ScriptRunner

Records = list[dict[str, Any]]

USERS: Records = [
    {"username": "anna.berg", "groups": ["hr"]},
    {"username": "johan.ny", "groups": ["it"]},
    {"username": "gäst"},
]
ALLOWED_GROUPS = [["hr", "it"], ["hr"], ["it"], ["hr"], ["hr"]]
SIMILARITIES_TO_EACH_QUESTION = [
    [0.57, 0.30, 0.30],
    [0.62, 0.35, 0.62],
    [0.62, 0.47, 0.62],
    [0.62, 0.30, 0.30],
    [0.62, 0.30, 0.30],
]
QUESTION_AXES = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
DOCUMENTS: Records = [
    {
        "id": f"DOC-{position + 1:03d}",
        "title": "Titel",
        "department": "IT",
        "owner": "per.vall",
        "allowed_groups": groups,
        "size_kb": 1,
        "text": f"Text {position}",
    }
    for position, groups in enumerate(ALLOWED_GROUPS)
]
QUESTIONS = ["Hur blir jag ledig?", "Vad kostar resan?", "Vem byter servern?"]
CASES: Records = [
    {
        "case_id": f"case-{position}",
        "query": question,
        "document_id": DOCUMENTS[position]["id"],
        "document_position": position,
    }
    for position, question in enumerate(QUESTIONS)
]
MEASUREMENT = """# Mätning

## Hämtning

- Embeddingsmodell: text-embedding-3-small
- Frågor: 3
- Användare: 3
- Fall med synligt måldokument: 4
- Fall med osynligt måldokument: 5

| top_k | Tröskel | Synliga måldokument som hittas \
| Osynliga måldokument utan träff | Summa |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.40 | 0.250 | 0.600 | 0.850 |
| 1 | 0.45 | 0.250 | 0.600 | 0.850 |
| 1 | 0.50 | 0.250 | 0.800 | 1.050 |
| 1 | 0.55 | 0.250 | 0.800 | 1.050 |
| 1 | 0.60 | 0.250 | 0.800 | 1.050 |
| 3 | 0.40 | 0.500 | 0.600 | 1.100 |
| 3 | 0.45 | 0.500 | 0.600 | 1.100 |
| 3 | 0.50 | 0.500 | 0.800 | 1.300 |
| 3 | 0.55 | 0.500 | 0.800 | 1.300 |
| 3 | 0.60 | 0.250 | 0.800 | 1.050 |
| 5 | 0.40 | 0.750 | 0.600 | 1.350 |
| 5 | 0.45 | 0.750 | 0.600 | 1.350 |
| 5 | 0.50 | 0.750 | 0.800 | 1.550 |
| 5 | 0.55 | 0.750 | 0.800 | 1.550 |
| 5 | 0.60 | 0.250 | 0.800 | 1.050 |

Bäst: top_k 5 och tröskel 0.55"""
ONE_SIDED = (
    "Frågorna i data/eval.json ger inte både synliga och osynliga måldokument.\n"
)
UNREADABLE = "Filen 'reports/eval.md' kunde inte läsas.\n"
UNSENDABLE = "Ett dokument har tecken som inte går att skicka\n"
TITLE = "# Mätning"
LAST_RETRIEVAL_SECTION = "## Hämtning\n\nförra hämtningen"
LAST_ANSWERS_SECTION = "## Svar\n\nförra svaren"
LAST_SAVED = f"{TITLE}\n\n{LAST_RETRIEVAL_SECTION}"


def vector(similarities: list[float]) -> list[float]:
    rest = math.sqrt(1 - math.sumprod(similarities, similarities))
    padding = [0.0] * (FAKE_DIMENSIONS - len(similarities) - 1)
    return [*similarities, rest, *padding]


def question_vectors() -> httpx.Response:
    data = [
        {"index": index, "embedding": vector(axis)}
        for index, axis in enumerate(QUESTION_AXES)
    ]
    usage = {"prompt_tokens": 3, "total_tokens": 3}
    return httpx.Response(200, json={"data": data, "usage": usage})


@dataclass
class EvalApp:
    folder: Path
    saved: Path
    run_script: ScriptRunner

    def write_cache(self) -> None:
        cache = {
            cache_key(document["text"]): vector(similarities)
            for document, similarities in zip(
                DOCUMENTS, SIMILARITIES_TO_EACH_QUESTION, strict=True,
            )
        }
        path = self.folder / ".cache" / "embeddings.json"
        path.parent.mkdir()
        path.write_text(json.dumps(cache), encoding="utf-8")

    def run(
        self, users: Records, cases: Records, *, documents: Records = DOCUMENTS,
    ) -> Run:
        documents_file = self.folder / "data" / "documents.json"
        documents_file.write_text(
            json.dumps({"users": users, "documents": documents}), encoding="utf-8",
        )
        (self.folder / "data" / "eval.json").write_text(
            json.dumps({"cases": cases}), encoding="utf-8",
        )
        return self.run_script(
            str(self.folder / "main.py"), str(documents_file), "eval",
        )


@pytest.fixture
def eval_app(tmp_path: Path, run_script: ScriptRunner) -> EvalApp:
    folder = tmp_path / "app"
    (folder / "data").mkdir(parents=True)
    shutil.copy(ROOT / "main.py", folder)
    saved = tmp_path / "reports" / "eval.md"
    saved.parent.mkdir()
    saved.write_text(LAST_SAVED, encoding="utf-8")
    return EvalApp(folder, saved, run_script)


def test_eval_prints_the_measurement_and_saves_it_in_the_working_directory(
    openai: FakeOpenAI, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())

    result = eval_app.run(USERS, CASES)

    assert (result.code, result.out, result.err) == (0, MEASUREMENT + "\n", "")
    assert eval_app.saved.read_text(encoding="utf-8") == MEASUREMENT
    assert [request["json"]["input"] for request in openai.requests] == [QUESTIONS]


@pytest.mark.parametrize(
    ("users", "cases", "error"),
    [
        (
            USERS,
            [CASES[0] | {"document_id": "DOC-002"}],
            (
                "Frågorna i data/eval.json kunde inte läsas: cases[0] (case-0): "
                "dokumentet på position 0 är DOC-001, inte DOC-002\n"
            ),
        ),
        ([{"username": "per.vall", "groups": ["hr", "it"]}], CASES, ONE_SIDED),
        ([{"username": "gäst"}], CASES, ONE_SIDED),
    ],
    ids=["invalid-questions", "every-target-visible", "every-target-hidden"],
)
def test_unusable_questions_stop_eval_before_the_cache_is_needed(
    openai: FakeOpenAI, eval_app: EvalApp, users: Records, cases: Records, error: str,
) -> None:
    result = eval_app.run(users, cases)

    assert (result.code, result.out, result.err) == (1, "", error)
    assert openai.requests == []
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED


def test_a_failed_embedding_leaves_the_last_measurement_as_it_was(
    openai: FakeOpenAI, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    openai.responses.append(httpx.Response(401, json={}))

    result = eval_app.run(USERS, CASES)

    assert (result.code, result.out) == (1, "")
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED


def test_a_failed_write_leaves_only_the_last_measurement(
    openai: FakeOpenAI, eval_app: EvalApp, monkeypatch: pytest.MonkeyPatch,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    fill_the_disk_under_reports(monkeypatch)

    with pytest.raises(OSError, match=os.strerror(errno.ENOSPC)):
        eval_app.run(USERS, CASES)

    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


def test_a_failed_write_leaves_the_measurement_of_a_run_at_the_same_time(
    openai: FakeOpenAI, eval_app: EvalApp, monkeypatch: pytest.MonkeyPatch,
) -> None:
    eval_app.write_cache()
    openai.responses += [question_vectors(), question_vectors()]

    def other_run() -> None:
        fill_the_disk_under_reports(monkeypatch)
        with pytest.raises(OSError, match=os.strerror(errno.ENOSPC)):
            eval_app.run(USERS, CASES)

    overlap_the_next_save_under_reports(monkeypatch, other_run)
    result = eval_app.run(USERS, CASES)

    assert result.code == 0
    assert eval_app.saved.read_text(encoding="utf-8") == MEASUREMENT
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


def saved_text(*sections: str) -> str:
    return "\n\n".join([TITLE, *sections])


def section_in(output: str) -> str:
    return output.removeprefix(f"{TITLE}\n\n").removesuffix("\n")


@pytest.mark.parametrize(
    "before",
    [
        saved_text(LAST_RETRIEVAL_SECTION, LAST_ANSWERS_SECTION),
        saved_text(LAST_ANSWERS_SECTION, LAST_RETRIEVAL_SECTION),
    ],
    ids=["retrieval-first", "answers-first"],
)
def test_eval_replaces_only_its_own_section(
    openai: FakeOpenAI, eval_app: EvalApp, before: str,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    eval_app.saved.write_text(before, encoding="utf-8")

    result = eval_app.run(USERS, CASES)

    assert result.code == 0
    after = before.replace(LAST_RETRIEVAL_SECTION, section_in(result.out))
    assert after != before
    assert eval_app.saved.read_text(encoding="utf-8") == after


def test_the_saved_file_is_the_printed_text_when_there_was_no_file(
    openai: FakeOpenAI, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    eval_app.saved.unlink()
    eval_app.saved.parent.rmdir()

    result = eval_app.run(USERS, CASES)

    assert result.code == 0
    assert eval_app.saved.read_text(encoding="utf-8") + "\n" == result.out


def test_a_section_saved_before_the_replacement_is_kept(
    openai: FakeOpenAI, eval_app: EvalApp, monkeypatch: pytest.MonkeyPatch,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())

    def save_answers(section: str) -> None:
        text = saved_text(LAST_RETRIEVAL_SECTION, section)
        eval_app.saved.write_text(text, encoding="utf-8")

    def second_other_save() -> None:
        save_answers(LAST_ANSWERS_SECTION)

    def first_other_save() -> None:
        save_answers("## Svar\n\nännu äldre svar")
        overlap_the_next_save_under_reports(monkeypatch, second_other_save)

    overlap_the_next_save_under_reports(monkeypatch, first_other_save)
    result = eval_app.run(USERS, CASES)

    assert result.code == 0
    saved = eval_app.saved.read_text(encoding="utf-8")
    assert saved == f"{MEASUREMENT}\n\n{LAST_ANSWERS_SECTION}"
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


def put_a_folder_in_its_place(saved: Path) -> None:
    saved.unlink()
    saved.mkdir()


def write_bytes_that_are_not_utf_8(saved: Path) -> None:
    saved.write_bytes(b"# M\xe4tning")


@pytest.mark.parametrize(
    "spoil", [put_a_folder_in_its_place, write_bytes_that_are_not_utf_8],
)
def test_a_saved_file_that_cannot_be_read_stops_eval_before_any_request(
    openai: FakeOpenAI, eval_app: EvalApp, spoil: Callable[[Path], None],
) -> None:
    eval_app.write_cache()
    spoil(eval_app.saved)

    result = eval_app.run(USERS, CASES)

    assert (result.code, result.out, result.err) == (1, "", UNREADABLE)
    assert openai.requests == []


def test_a_visible_document_that_cannot_be_sent_stops_eval_before_any_request(
    openai: FakeOpenAI, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    documents = [*DOCUMENTS[:-1], DOCUMENTS[-1] | {"text": "\ud800"}]

    result = eval_app.run(USERS, CASES, documents=documents)

    assert (result.code, result.out, result.err) == (1, "", UNSENDABLE)
    assert openai.requests == []
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED


def test_a_document_that_cannot_be_sent_and_nobody_may_see_changes_nothing(
    openai: FakeOpenAI, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    hidden = DOCUMENTS[-1] | {"allowed_groups": ["ledning"], "text": "\ud800"}

    result = eval_app.run(USERS, CASES, documents=[*DOCUMENTS, hidden])

    assert (result.code, result.out, result.err) == (0, MEASUREMENT + "\n", "")
