import re
import unicodedata
from typing import Any

import pytest

from permission_aware_rag.models import load_documents, load_eval_cases
from tests.conftest import load_data, load_eval_data

EXCERPT_WORDS = 3
DOCUMENTS: list[dict[str, Any]] = load_data()["documents"]
CASES: list[dict[str, Any]] = load_eval_data()["cases"]


def words_in(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def word_runs(text: str, length: int) -> set[str]:
    words = words_in(text)
    return {
        " ".join(words[start : start + length])
        for start in range(len(words) - length + 1)
    }


def borrowed_from_documents(query: str) -> set[str]:
    borrowed: set[str] = set()
    for document in DOCUMENTS:
        title, text = document["title"], document["text"]
        title_length = len(words_in(title))
        borrowed |= word_runs(query, title_length) & word_runs(title, title_length)
        borrowed |= word_runs(query, EXCERPT_WORDS) & (
            word_runs(title, EXCERPT_WORDS) | word_runs(text, EXCERPT_WORDS)
        )
    return borrowed


def test_every_document_position_has_a_valid_case() -> None:
    cases = load_eval_cases(load_eval_data(), load_documents(load_data()))

    assert {case.document_position for case in cases} == set(range(len(DOCUMENTS)))


@pytest.mark.parametrize(
    "groups",
    [user["groups"] for user in load_data()["users"]],
    ids=[user["username"] for user in load_data()["users"]],
)
def test_every_user_has_a_case_to_see_and_a_case_not_to_see(groups: list[str]) -> None:
    positions: list[int] = [case["document_position"] for case in CASES]

    visible = {
        bool(set(groups) & set(DOCUMENTS[position]["allowed_groups"]))
        for position in positions
    }

    assert visible == {True, False}


@pytest.mark.parametrize(
    "query", [case["query"] for case in CASES], ids=[case["case_id"] for case in CASES],
)
def test_no_question_borrows_a_title_or_an_excerpt(query: str) -> None:
    assert borrowed_from_documents(query) == set()


@pytest.mark.parametrize(
    ("query", "borrowed"),
    [
        ("Var hittar jag OFFERTMALL?", {"offertmall"}),
        ("Finns det en nätverksdiagram-kopia?", {"nätverksdiagram kopia"}),
        ("Gäller det alla 238 anställda?", {"alla 238 anställda"}),
        ("Vad är _Förvärvsanalys Kustfrakt_?", {"förvärvsanalys kustfrakt"}),
        ("Nämns _32 miljoner kronor_?", {"32 miljoner kronor"}),
        (
            unicodedata.normalize("NFD", "Vad är Förvärvsanalys Kustfrakt?"),
            {"förvärvsanalys kustfrakt"},
        ),
    ],
    ids=[
        "a-title-of-one-word",
        "a-title-of-two-words",
        "an-excerpt-of-a-text",
        "a-title-in-markdown-italics",
        "an-excerpt-in-markdown-italics",
        "a-title-in-decomposed-unicode",
    ],
)
def test_a_borrowed_title_or_excerpt_is_found(query: str, borrowed: set[str]) -> None:
    assert borrowed_from_documents(query) == borrowed
