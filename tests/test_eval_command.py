import errno
import json
import math
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
lazy from collections.abc import Callable, Iterator

import httpx
import pytest

from permission_aware_rag.answer import THRESHOLD, TOP_K
from permission_aware_rag.embeddings import cache_key
from tests.conftest import (
    ANTHROPIC_KEY,
    API_KEY,
    FAKE_DIMENSIONS,
    OCCUPANTS,
    ROOT,
    answered,
    draw_the_same_digits_each_time,
    excerpts_text,
    fill_the_disk,
    folder_that_puts_a_file_at_the_path_limit,
    hide_attributes_of_folders,
    key_fragments_in,
    look_at,
    no_write_permission_in_new_folders,
    overlap_the_next_saves,
    quote_the_first_chunk,
    refuse_to_replace,
    remove_write_permission,
    sent_parts,
    text_block,
)
lazy from tests.conftest import FakeAnthropic, FakeOpenAI, Run, ScriptRunner

pytestmark = pytest.mark.usefixtures("anthropic")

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
SIMILARITIES_TO_EACH_OF_FIVE_QUESTIONS = [
    [0.62, 0.00, 0.62, 0.00, 0.00],
    [0.00, 0.57, 0.00, 0.00, 0.00],
    [0.00, 0.00, 0.57, 0.00, 0.00],
    [0.00, 0.62, 0.00, 0.62, 0.00],
    [0.00, 0.00, 0.00, 0.00, 0.47],
]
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
FIVE_QUESTIONS = [
    "Hur blir jag ledig?",
    "Vad kostar resan?",
    "Vem byter servern?",
    "Var står bilen?",
    "När stänger lagret?",
]
FIVE_CASES: Records = [
    {
        "case_id": f"case-{position}",
        "query": question,
        "document_id": DOCUMENTS[position]["id"],
        "document_position": position,
    }
    for position, question in enumerate(FIVE_QUESTIONS)
]
QUESTIONS = FIVE_QUESTIONS[:3]
CASES = FIVE_CASES[:3]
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
ANSWERS_SECTION = """## Svar

- Svarsmodell: claude-haiku-5-5
- Embeddingsmodell: text-embedding-3-small
- top_k: 3
- Tröskel: 0.50
- Frågor: 5
- Användare: 2
- Fall med synligt måldokument: 6
- Fall med osynligt måldokument: 4

| Mått | Andel |
| --- | ---: |
| Godkända svar när måldokumentet är synligt | 0.667 |
| Godkända svar som citerar måldokumentet när det är synligt | 0.333 |
| "Inget underlag för frågan" när måldokumentet är osynligt | 0.750 |"""
ONE_SIDED = (
    "Frågorna i data/eval.json ger inte både synliga och osynliga måldokument.\n"
)
UNREADABLE = "Filen 'reports/eval.md' kunde inte läsas.\n"
UNWRITABLE = "Filen 'reports/eval.md' kunde inte skrivas.\n"
UNSENDABLE = "Ett dokument har tecken som inte går att skicka\n"
TITLE = "# Mätning"
LAST_RETRIEVAL_SECTION = "## Hämtning\n\nförra hämtningen"
LAST_ANSWERS_SECTION = "## Svar\n\nförra svaren"
OWN_TEXT = "# Egna anteckningar\n\negen rad"
LAST_SAVED = f"{TITLE}\n\n{LAST_RETRIEVAL_SECTION}"
RETRIEVAL: list[str] = []
ANSWERS = ["--answers"]
MODES = {"retrieval": RETRIEVAL, "answers": ANSWERS}
in_both_modes = pytest.mark.parametrize("options", MODES.values(), ids=MODES)


def vector(similarities: list[float]) -> list[float]:
    rest = math.sqrt(1 - math.sumprod(similarities, similarities))
    padding = [0.0] * (FAKE_DIMENSIONS - len(similarities) - 1)
    return [*similarities, rest, *padding]


def question_vectors(count: int = 3) -> httpx.Response:
    data = [
        {
            "index": index,
            "embedding": vector([float(axis == index) for axis in range(count)]),
        }
        for index in range(count)
    ]
    usage = {"prompt_tokens": 3, "total_tokens": 3}
    return httpx.Response(200, json={"data": data, "usage": usage})


@dataclass
class EvalApp:
    folder: Path
    saved: Path
    run_script: ScriptRunner

    def write_cache(
        self, similarities: list[list[float]] = SIMILARITIES_TO_EACH_QUESTION,
    ) -> None:
        cache = {
            cache_key(document["text"]): vector(row)
            for document, row in zip(DOCUMENTS, similarities, strict=True)
        }
        path = self.folder / ".cache" / "embeddings.json"
        path.parent.mkdir()
        path.write_text(json.dumps(cache), encoding="utf-8")

    def run(
        self,
        users: Records,
        cases: Records,
        *options: str,
        documents: Records = DOCUMENTS,
    ) -> Run:
        documents_file = self.folder / "data" / "documents.json"
        documents_file.write_text(
            json.dumps({"users": users, "documents": documents}), encoding="utf-8",
        )
        (self.folder / "data" / "eval.json").write_text(
            json.dumps({"cases": cases}), encoding="utf-8",
        )
        return self.run_script(
            str(self.folder / "main.py"), str(documents_file), "eval", *options,
        )


@pytest.fixture
def eval_app(tmp_path: Path, run_script: ScriptRunner) -> Iterator[EvalApp]:
    folder = tmp_path / "app"
    (folder / "data").mkdir(parents=True)
    shutil.copy(ROOT / "main.py", folder)
    saved = folder / "reports" / "eval.md"
    saved.parent.mkdir()
    saved.write_text(LAST_SAVED, encoding="utf-8")
    yield EvalApp(folder, saved, run_script)
    for own_folder in (folder, saved.parent):
        if own_folder.exists():
            own_folder.chmod(0o700)


def test_eval_prints_the_measurement_and_saves_it_in_the_repository(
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


@in_both_modes
def test_a_failed_embedding_leaves_the_last_measurement_as_it_was(
    openai: FakeOpenAI, eval_app: EvalApp, options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses.append(httpx.Response(401, json={}))

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out) == (1, "")
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED


@in_both_modes
def test_a_failed_write_leaves_only_the_last_measurement(
    openai: FakeOpenAI,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    fill_the_disk(monkeypatch, eval_app.saved.parent)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.err) == (1, UNWRITABLE)
    assert result.out.startswith(f"{TITLE}\n\n## ")
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


def test_a_failed_write_leaves_the_measurement_of_a_run_at_the_same_time(
    openai: FakeOpenAI, eval_app: EvalApp, monkeypatch: pytest.MonkeyPatch,
) -> None:
    eval_app.write_cache()
    openai.responses += [question_vectors(), question_vectors()]
    others: list[Run] = []

    def other_run() -> None:
        fill_the_disk(monkeypatch, eval_app.saved.parent)
        others.append(eval_app.run(USERS, CASES))

    overlap_the_next_saves(monkeypatch, eval_app.saved.parent, other_run)
    result = eval_app.run(USERS, CASES)

    assert result.code == 0
    assert [(run.code, run.err) for run in others] == [(1, UNWRITABLE)]
    assert eval_app.saved.read_text(encoding="utf-8") == MEASUREMENT
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


def saved_text(*sections: str) -> str:
    return "\n\n".join([TITLE, *sections])


def section_in(output: str) -> str:
    return output.removeprefix(f"{TITLE}\n\n").removesuffix("\n")


@pytest.mark.parametrize(
    ("options", "own"),
    [(RETRIEVAL, LAST_RETRIEVAL_SECTION), (ANSWERS, LAST_ANSWERS_SECTION)],
    ids=MODES,
)
@pytest.mark.parametrize(
    "before",
    [
        saved_text(LAST_RETRIEVAL_SECTION, LAST_ANSWERS_SECTION),
        saved_text(LAST_ANSWERS_SECTION, LAST_RETRIEVAL_SECTION),
        saved_text(LAST_RETRIEVAL_SECTION, OWN_TEXT, LAST_ANSWERS_SECTION, OWN_TEXT),
    ],
    ids=["retrieval-first", "answers-first", "text-of-your-own-after-each"],
)
def test_each_mode_replaces_only_its_own_section(
    openai: FakeOpenAI, eval_app: EvalApp, options: list[str], own: str, before: str,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    eval_app.saved.write_text(before, encoding="utf-8")

    result = eval_app.run(USERS, CASES, *options)

    assert result.code == 0
    after = before.replace(own, section_in(result.out))
    assert after != before
    assert eval_app.saved.read_text(encoding="utf-8") == after


@in_both_modes
def test_the_saved_file_is_the_printed_text_when_there_was_no_file(
    openai: FakeOpenAI, eval_app: EvalApp, options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    eval_app.saved.unlink()
    eval_app.saved.parent.rmdir()

    result = eval_app.run(USERS, CASES, *options)

    assert result.code == 0
    printed = result.out.removesuffix("\n")
    assert eval_app.saved.read_bytes() == printed.replace("\n", os.linesep).encode()


@pytest.mark.parametrize(
    ("options", "other_options"),
    [(RETRIEVAL, ANSWERS), (ANSWERS, RETRIEVAL)],
    ids=MODES,
)
def test_what_the_other_mode_saves_before_the_replacement_is_kept(
    openai: FakeOpenAI,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
    other_options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses += [question_vectors(count) for count in (3, 3, 3, 2, 3)]
    retrieval, answers = [
        section_in(eval_app.run(USERS, CASES, *mode).out) for mode in MODES.values()
    ]
    eval_app.saved.write_text(LAST_SAVED, encoding="utf-8")

    def first_other_run() -> None:
        eval_app.run(USERS, CASES[:2], *other_options)

    def second_other_run() -> None:
        eval_app.run(USERS, CASES, *other_options)

    overlap_the_next_saves(
        monkeypatch, eval_app.saved.parent, first_other_run, second_other_run,
    )
    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, openai.responses) == (0, [])
    saved = eval_app.saved.read_text(encoding="utf-8")
    assert saved == saved_text(retrieval, answers)
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


def put_a_folder_in_its_place(saved: Path) -> None:
    saved.unlink()
    saved.mkdir()


def write_bytes_that_are_not_utf_8(saved: Path) -> None:
    saved.write_bytes(b"# M\xe4tning")


@in_both_modes
@pytest.mark.parametrize(
    "spoil", [put_a_folder_in_its_place, write_bytes_that_are_not_utf_8],
)
def test_a_saved_file_that_cannot_be_read_stops_eval_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    options: list[str],
    spoil: Callable[[Path], None],
) -> None:
    eval_app.write_cache()
    spoil(eval_app.saved)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out, result.err) == (1, "", UNREADABLE)
    assert (openai.requests, anthropic.requests) == ([], [])


def link_reports_to_a_missing_folder(saved: Path) -> None:
    shutil.rmtree(saved.parent)
    missing = saved.parent.with_name("missing")
    saved.parent.symlink_to(missing, target_is_directory=True)


def remove_write_permission_from_reports(saved: Path) -> None:
    remove_write_permission(saved.parent)


def leave_no_way_to_make_reports(saved: Path) -> None:
    shutil.rmtree(saved.parent)
    remove_write_permission(saved.parent.parent)


@in_both_modes
@pytest.mark.parametrize(
    "spoil",
    [
        link_reports_to_a_missing_folder,
        remove_write_permission_from_reports,
        leave_no_way_to_make_reports,
    ],
)
def test_a_measurement_that_cannot_be_saved_stops_eval_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    options: list[str],
    spoil: Callable[[Path], None],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    spoil(eval_app.saved)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out, result.err) == (1, "", UNWRITABLE)
    assert (openai.requests, anthropic.requests) == ([], [])


@in_both_modes
def test_a_measurement_the_system_refuses_to_replace_stops_eval_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    refuse_to_replace(monkeypatch, eval_app.saved)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out, result.err) == (1, "", UNWRITABLE)
    assert (openai.requests, anthropic.requests) == ([], [])
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


@in_both_modes
def test_a_folder_that_takes_files_but_no_folders_stops_eval_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    eval_app.write_cache()
    mkdir = os.mkdir

    def refuse(path: str, mode: int = 0o777) -> None:
        if eval_app.saved.parent in Path(path).absolute().parents:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        mkdir(path, mode)

    monkeypatch.setattr(os, "mkdir", refuse)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out, result.err) == (1, "", UNWRITABLE)
    assert (openai.requests, anthropic.requests) == ([], [])


@in_both_modes
def test_a_folder_that_takes_folders_but_no_files_stops_eval_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    eval_app.write_cache()

    def refuse(_self: Path, *_args: object, **_options: object) -> None:
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

    monkeypatch.setattr(Path, "hardlink_to", refuse)
    monkeypatch.setattr(Path, "touch", refuse)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out, result.err) == (1, "", UNWRITABLE)
    assert (openai.requests, anthropic.requests) == ([], [])


@in_both_modes
def test_a_new_folder_that_takes_no_files_stops_eval_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    tmp_path: Path,
    options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())

    with no_write_permission_in_new_folders(tmp_path / "probe"):
        result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out, result.err) == (1, "", UNWRITABLE)
    assert (openai.requests, anthropic.requests) == ([], [])


@in_both_modes
def test_a_new_reports_folder_that_hides_its_attributes_does_not_stop_eval(
    openai: FakeOpenAI,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    shutil.rmtree(eval_app.saved.parent)
    hide_attributes_of_folders(monkeypatch)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.err) == (0, "")
    assert eval_app.saved.read_text(encoding="utf-8") + "\n" == result.out


@in_both_modes
@pytest.mark.parametrize("occupy", OCCUPANTS.values(), ids=OCCUPANTS)
def test_the_check_of_eval_leaves_a_file_that_was_there(
    openai: FakeOpenAI,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
    occupy: Callable[[Path], object],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    digits = draw_the_same_digits_each_time(monkeypatch)
    someone_elses = eval_app.folder / "someone-elses"
    someone_elses.write_text("a note", encoding="utf-8")
    occupy(eval_app.saved.with_name(digits[: len(eval_app.saved.name)]))
    before = look_at(eval_app.saved.parent)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.err) == (0, "")
    assert section_in(result.out) in eval_app.saved.read_text(encoding="utf-8")
    after = look_at(eval_app.saved.parent)
    assert after | {"eval.md": before["eval.md"]} == before
    assert someone_elses.read_text(encoding="utf-8") == "a note"


@in_both_modes
def test_eval_stops_before_any_request_when_every_name_it_draws_is_taken(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    eval_app.write_cache()
    digits = draw_the_same_digits_each_time(monkeypatch)
    notes = [
        eval_app.saved.with_name(digits[:length])
        for length in range(len(eval_app.saved.name), len(digits) + 1)
    ]
    for note in notes:
        note.write_text("a note", encoding="utf-8")

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.out, result.err) == (1, "", UNWRITABLE)
    assert (openai.requests, anthropic.requests) == ([], [])
    assert {note.read_text(encoding="utf-8") for note in notes} == {"a note"}


@in_both_modes
def test_eval_leaves_other_files_where_the_file_system_has_no_hard_links(
    openai: FakeOpenAI,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    digits = draw_the_same_digits_each_time(monkeypatch)
    note = eval_app.saved.with_name(digits[: len(eval_app.saved.name)])
    note.write_text("a note", encoding="utf-8")

    def no_hard_links(_self: Path, _target: Path) -> None:
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))

    monkeypatch.setattr(Path, "hardlink_to", no_hard_links)

    result = eval_app.run(USERS, CASES, *options)

    assert (result.code, result.err) == (0, "")
    assert note.read_text(encoding="utf-8") == "a note"
    assert set(eval_app.saved.parent.iterdir()) == {eval_app.saved, note}


@in_both_modes
def test_the_longest_path_that_a_save_of_eval_can_use_does_not_stop_eval(
    openai: FakeOpenAI, eval_app: EvalApp, tmp_path: Path, options: list[str],
) -> None:
    folder = folder_that_puts_a_file_at_the_path_limit(
        tmp_path, Path("reports") / "tmp12345678" / "eval.md",
    )
    shutil.copytree(eval_app.folder, folder)
    deep_app = EvalApp(folder, folder / "reports" / "eval.md", eval_app.run_script)
    deep_app.write_cache()
    openai.responses.append(question_vectors())

    result = deep_app.run(USERS, CASES, *options)

    assert (result.code, result.err) == (0, "")
    assert section_in(result.out) in deep_app.saved.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("options", "own"),
    [(RETRIEVAL, LAST_RETRIEVAL_SECTION), (ANSWERS, LAST_ANSWERS_SECTION)],
    ids=MODES,
)
@pytest.mark.parametrize("line_break", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_the_bytes_outside_its_own_section_stay_in_the_saved_file(
    openai: FakeOpenAI,
    eval_app: EvalApp,
    options: list[str],
    own: str,
    line_break: str,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    before = f"\n{TITLE}\n\n\n{own}\n\n\n{OWN_TEXT}\n\n".replace("\n", line_break)
    eval_app.saved.write_bytes(before.encode())

    result = eval_app.run(USERS, CASES, *options)

    assert result.code == 0
    after = before.replace(
        own.replace("\n", line_break),
        section_in(result.out).replace("\n", line_break),
    )
    assert after != before
    assert eval_app.saved.read_bytes() == after.encode()


@in_both_modes
def test_a_visible_document_that_cannot_be_sent_stops_eval_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    options: list[str],
) -> None:
    eval_app.write_cache()
    documents = [*DOCUMENTS[:-1], DOCUMENTS[-1] | {"text": "\ud800"}]

    result = eval_app.run(USERS, CASES, *options, documents=documents)

    assert (result.code, result.out, result.err) == (1, "", UNSENDABLE)
    assert (openai.requests, anthropic.requests) == ([], [])
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED


def test_a_document_that_cannot_be_sent_and_nobody_may_see_changes_nothing(
    openai: FakeOpenAI, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    hidden = DOCUMENTS[-1] | {"allowed_groups": ["ledning"], "text": "\ud800"}

    result = eval_app.run(USERS, CASES, documents=[*DOCUMENTS, hidden])

    assert (result.code, result.out, result.err) == (0, MEASUREMENT + "\n", "")


@pytest.mark.parametrize("doc_id", ["\ud800", "DOC-\udc80-1"])
def test_a_visible_document_id_that_cannot_be_sent_stops_only_the_answers(
    openai: FakeOpenAI, anthropic: FakeAnthropic, eval_app: EvalApp, doc_id: str,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    documents = [*DOCUMENTS[:-1], DOCUMENTS[-1] | {"id": doc_id}]

    stopped = eval_app.run(USERS, CASES, *ANSWERS, documents=documents)

    assert (stopped.code, stopped.out, stopped.err) == (1, "", UNSENDABLE)
    assert (openai.requests, anthropic.requests) == ([], [])
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED

    assert eval_app.run(USERS, CASES, documents=documents).out == MEASUREMENT + "\n"


@pytest.mark.usefixtures("openai")
def test_a_document_id_that_cannot_be_sent_and_nobody_may_see_changes_no_answer(
    eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    hidden = DOCUMENTS[-1] | {"allowed_groups": ["ledning"], "id": "\ud800"}

    usual = eval_app.run(USERS, CASES, *ANSWERS)
    result = eval_app.run(USERS, CASES, *ANSWERS, documents=[*DOCUMENTS, hidden])

    assert (result.code, result.out) == (0, usual.out)


def reject_the_fourth_question(request: httpx.Request) -> httpx.Response:
    if sent_parts(request)[0] == {"question": FIVE_QUESTIONS[3]}:
        return answered(content=[text_block(excerpts_text())])
    return quote_the_first_chunk(request)


def question_and_chunk_ids(request: httpx.Request) -> tuple[str, list[str]]:
    question, *chunks = sent_parts(request)
    return question["question"], [chunk["chunk_id"] for chunk in chunks]


def test_the_answers_are_measured_with_one_call_for_each_question_with_support(
    openai: FakeOpenAI, anthropic: FakeAnthropic, eval_app: EvalApp,
) -> None:
    eval_app.write_cache(SIMILARITIES_TO_EACH_OF_FIVE_QUESTIONS)
    openai.responses.append(question_vectors(5))
    anthropic.reply = reject_the_fourth_question

    result = eval_app.run(USERS[:2], FIVE_CASES, *ANSWERS)

    assert (result.code, result.out, result.err) == (
        0, f"{TITLE}\n\n{ANSWERS_SECTION}\n", "",
    )
    saved = eval_app.saved.read_text(encoding="utf-8")
    assert saved == f"{LAST_SAVED}\n\n{ANSWERS_SECTION}"
    assert [request["json"]["input"] for request in openai.requests] == [FIVE_QUESTIONS]
    assert [question_and_chunk_ids(request) for request in anthropic.requests] == [
        (FIVE_QUESTIONS[0], ["DOC-001-p0-c0"]),
        (FIVE_QUESTIONS[1], ["DOC-004-p3-c0", "DOC-002-p1-c0"]),
        (FIVE_QUESTIONS[2], ["DOC-001-p0-c0"]),
        (FIVE_QUESTIONS[3], ["DOC-004-p3-c0"]),
        (FIVE_QUESTIONS[0], ["DOC-001-p0-c0"]),
        (FIVE_QUESTIONS[2], ["DOC-001-p0-c0", "DOC-003-p2-c0"]),
    ]


def answer_with_an_empty_list(_request: httpx.Request) -> httpx.Response:
    return answered(content=[text_block(excerpts_text())])


def test_a_rejected_answer_is_neither_approved_nor_without_support(
    openai: FakeOpenAI, anthropic: FakeAnthropic, eval_app: EvalApp,
) -> None:
    eval_app.write_cache(SIMILARITIES_TO_EACH_OF_FIVE_QUESTIONS)
    openai.responses.append(question_vectors(5))
    anthropic.reply = answer_with_an_empty_list

    result = eval_app.run(USERS[:2], FIVE_CASES, *ANSWERS)

    shares = re.findall(r"(\d\.\d{3}) \|$", result.out, flags=re.MULTILINE)
    assert (result.code, shares) == (0, ["0.000", "0.000", "0.750"])


def quote_every_chunk(request: httpx.Request) -> httpx.Response:
    _question, *chunks = sent_parts(request)
    text = excerpts_text(*[(chunk["chunk_id"], chunk["text"]) for chunk in chunks])
    return answered(content=[text_block(text)])


def test_answers_that_quote_every_sent_chunk_give_the_shares_of_the_retrieval(
    openai: FakeOpenAI, anthropic: FakeAnthropic, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    openai.responses += [question_vectors(), question_vectors()]
    anthropic.reply = quote_every_chunk

    retrieval, answers = [
        eval_app.run(USERS, CASES, *mode).out for mode in MODES.values()
    ]

    [shares] = re.findall(
        rf"^\| {TOP_K} \| {THRESHOLD:.2f} \| (\S+) \| (\S+) \|",
        retrieval,
        flags=re.MULTILINE,
    )
    _approved, *answer_shares = re.findall(r"(0\.\d{3}) \|$", answers, re.MULTILINE)
    assert tuple(answer_shares) == shares


def test_a_failed_call_to_claude_halfway_leaves_the_last_measurement_as_it_was(
    openai: FakeOpenAI, anthropic: FakeAnthropic, eval_app: EvalApp,
) -> None:
    eval_app.write_cache(SIMILARITIES_TO_EACH_OF_FIVE_QUESTIONS)
    openai.responses.append(question_vectors(5))

    def fail_the_third_call(request: httpx.Request) -> httpx.Response:
        if len(anthropic.requests) == 3:
            return httpx.Response(401, json={})
        return quote_the_first_chunk(request)

    anthropic.reply = fail_the_third_call

    result = eval_app.run(USERS[:2], FIVE_CASES, *ANSWERS)

    assert (result.code, result.out, result.err) == (
        1, "", "Anropet till Claude misslyckades: status 401\n",
    )
    assert len(anthropic.requests) == 3
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED
    assert list(eval_app.saved.parent.iterdir()) == [eval_app.saved]


@pytest.mark.usefixtures("no_dotenv")
def test_only_the_answers_need_the_key_for_claude(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    eval_app: EvalApp,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eval_app.write_cache()
    openai.responses.append(question_vectors())
    monkeypatch.delenv("ANTHROPIC_API_KEY")

    stopped = eval_app.run(USERS, CASES, *ANSWERS)

    assert (stopped.code, stopped.out, stopped.err) == (
        1, "", "ANTHROPIC_API_KEY saknas i miljön eller .env\n",
    )
    assert openai.requests == []

    assert eval_app.run(USERS, CASES).out == MEASUREMENT + "\n"
    assert anthropic.requests == []


@pytest.mark.parametrize("option", ["--a", "--answer"])
def test_a_shortened_answers_option_stops_eval_before_any_request(
    openai: FakeOpenAI, anthropic: FakeAnthropic, eval_app: EvalApp, option: str,
) -> None:
    eval_app.write_cache()

    result = eval_app.run(USERS, CASES, option)

    assert (result.code, result.out) == (2, "")
    assert result.err.endswith(f"error: unrecognized arguments: {option}\n")
    assert (openai.requests, anthropic.requests) == ([], [])
    assert eval_app.saved.read_text(encoding="utf-8") == LAST_SAVED


def test_each_key_goes_only_to_its_own_host_and_is_neither_shown_nor_saved(
    openai: FakeOpenAI, anthropic: FakeAnthropic, eval_app: EvalApp,
) -> None:
    eval_app.write_cache()
    both_keys = f"{API_KEY} {ANTHROPIC_KEY}"
    failure = httpx.Response(500, json={"error": {"code": both_keys}})
    openai.responses += [failure, question_vectors()]
    anthropic.answers.append(failure)

    result = eval_app.run(USERS, CASES, *ANSWERS)

    assert result.code == 0
    assert {
        (request["url"], request["headers"]["Authorization"])
        for request in openai.requests
    } == {("https://api.openai.com/v1/embeddings", f"Bearer {API_KEY}")}
    assert {
        (str(request.url), request.headers["authorization"])
        for request in anthropic.requests
    } == {("https://api.anthropic.com/v1/messages", f"Bearer {ANTHROPIC_KEY}")}
    sent_to_claude = [
        f"{request.headers.multi_items()} {request.content.decode()}"
        for request in anthropic.requests
    ]
    assert key_fragments_in(json.dumps(openai.requests), ANTHROPIC_KEY) == []
    assert key_fragments_in("".join(sent_to_claude), API_KEY) == []
    shown_or_saved = result.shown + eval_app.saved.read_text(encoding="utf-8")
    for key in (API_KEY, ANTHROPIC_KEY):
        assert key_fragments_in(shown_or_saved, key) == []
