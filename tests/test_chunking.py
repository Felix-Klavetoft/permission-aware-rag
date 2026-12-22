from itertools import pairwise

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from permission_aware_rag.chunking import (
    CHUNK_SIZE,
    chunk_all,
    chunk_document,
    chunk_text,
)
from permission_aware_rag.models import Chunk, Document

LONG_TEXTS = st.text(min_size=10)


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


@pytest.mark.parametrize(
    ("text", "overlap", "windows"),
    [
        ("abcdefghij", 1, ["abcd", "defg", "ghij"]),
        ("abcdefgh", 1, ["abcd", "defg", "gh"]),
        ("abc", 0, ["abc"]),
        ("", 0, []),
    ],
)
def test_overlapping_windows_of_four_cover_the_whole_text(
    text: str, overlap: int, windows: list[str],
) -> None:
    assert chunk_text(text, 4, overlap) == windows


@given(
    text=st.text() | LONG_TEXTS,
    overlap=st.integers(0, 10),
    step=st.integers(1, 10),
)
@example(text="", overlap=0, step=1)
@example(text="abcdefgh", overlap=1, step=3)
@example(text=" \r\n \r", overlap=1, step=1)
def test_windows_cover_the_text_and_follow_size_and_overlap(
    text: str, overlap: int, step: int,
) -> None:
    size = overlap + step

    windows = chunk_text(text, size, overlap)

    assert all(0 < len(window) <= size for window in windows)
    assert all(len(window) == size for window in windows[:-1])
    for previous, window in pairwise(windows):
        assert window[:overlap] == previous[step:]
        assert len(window) > overlap
    new_parts = windows[:1] + [window[overlap:] for window in windows[1:]]
    assert "".join(new_parts) == text


def test_windows_start_one_step_apart_at_each_size_and_at_each_overlap() -> None:
    text = "".join(map(chr, range(2 * CHUNK_SIZE)))
    each_size = [(size, size // 6) for size in range(1, CHUNK_SIZE + 1)]
    each_overlap = [(CHUNK_SIZE, overlap) for overlap in range(CHUNK_SIZE)]

    for size, overlap in each_size + each_overlap:
        starts = range(0, len(text) - overlap, size - overlap)
        windows = [text[start : start + size] for start in starts]
        assert chunk_text(text, size, overlap) == windows, (size, overlap)


@given(text=st.text(), size=st.integers(), overlap=st.integers())
@example(text="abcdefgh", size=0, overlap=0)
@example(text="abcdefgh", size=-1, overlap=0)
@example(text="abcdefgh", size=4, overlap=-1)
@example(text="abcdefgh", size=4, overlap=4)
@example(text="abcdefgh", size=4, overlap=5)
def test_rejects_every_invalid_size_and_overlap(
    text: str, size: int, overlap: int,
) -> None:
    assume(not 0 <= overlap < size)

    with pytest.raises(ValueError, match=r"size|overlap"):
        chunk_text(text, size, overlap)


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
