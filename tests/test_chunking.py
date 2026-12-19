import pytest

from permission_aware_rag.chunking import (
    CHUNK_SIZE,
    chunk_all,
    chunk_document,
    chunk_text,
)
from permission_aware_rag.models import Chunk, Document


def document(doc_id: str, text: str) -> Document:
    return Document(
        id=doc_id,
        title=f"Titel {doc_id}",
        department="IT",
        classification="Internal",
        owner="per.vall",
        allowed_groups=["it"],
        last_modified=None,
        size_kb=1,
        text=text,
    )


def test_overlapping_windows_cover_the_whole_text() -> None:
    assert chunk_text("abcdefghij", 4, 1) == ["abcd", "defg", "ghij"]


def test_last_window_may_be_short() -> None:
    assert chunk_text("abcdefgh", 4, 1) == ["abcd", "defg", "gh"]


def test_short_text_is_one_chunk() -> None:
    assert chunk_text("abc", 4, 0) == ["abc"]


def test_empty_text_has_no_chunks() -> None:
    assert chunk_text("", 4, 0) == []


@pytest.mark.parametrize(
    ("size", "overlap"),
    [(0, 0), (-1, 0), (4, -1), (4, 4), (4, 5)],
)
def test_rejects_windows_that_cannot_advance(size: int, overlap: int) -> None:
    with pytest.raises(ValueError, match=r"size|overlap"):
        chunk_text("abcdefgh", size, overlap)


def test_chunk_ids_hold_document_position_and_chunk_index() -> None:
    doc = document("DOC-012", "x" * (CHUNK_SIZE + 1))

    chunks = chunk_document(doc, 11)

    assert [chunk.chunk_id for chunk in chunks] == ["DOC-012-p11-c0", "DOC-012-p11-c1"]
    assert chunks[0] == Chunk(
        chunk_id="DOC-012-p11-c0",
        doc_id="DOC-012",
        title="Titel DOC-012",
        classification="Internal",
        allowed_groups=["it"],
        index=0,
        text="x" * CHUNK_SIZE,
    )
    assert chunks[1].text == "x" * 101


def test_chunk_groups_are_a_copy() -> None:
    doc = document("DOC-001", "text")

    [chunk] = chunk_document(doc, 0)
    doc.allowed_groups.append("hr")

    assert chunk.allowed_groups == ["it"]


def test_same_id_at_two_positions_gives_distinct_chunk_ids() -> None:
    chunks = chunk_all([document("DOC-012", "a"), document("DOC-012", "b")])

    assert [chunk.chunk_id for chunk in chunks] == ["DOC-012-p0-c0", "DOC-012-p1-c0"]
