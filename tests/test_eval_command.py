import errno
import json
import math
import os
import shutil
from dataclasses import dataclass
from typing import Any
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

    def run(self, users: Records, cases: Records) -> Run:
        documents_file = self.folder / "data" / "documents.json"
        documents_file.write_text(
            json.dumps({"users": users, "documents": DOCUMENTS}), encoding="utf-8",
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
    saved.write_text("förra mätningen", encoding="utf-8")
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
    assert eval_app.saved.read_text(encoding="utf-8") == "förra mätningen"


def test_a_failed_embedding_leaves_the_last_measurement_as_it_was(
    openai: FakeOpenAI, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    openai.responses.append(httpx.Response(401, json={}))

    result = eval_app.run(USERS, CASES)

    assert (result.code, result.out) == (1, "")
    assert eval_app.saved.read_text(encoding="utf-8") == "förra mätningen"


def test_a_failed_write_leaves_only_the_last_measurement(
    openai: FakeOpenAI, eval_app: EvalApp, monkeypatch: pytest.MonkeyPatch,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    fill_the_disk_under_reports(monkeypatch)

    with pytest.raises(OSError, match=os.strerror(errno.ENOSPC)):
        eval_app.run(USERS, CASES)

    assert eval_app.saved.read_text(encoding="utf-8") == "förra mätningen"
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
