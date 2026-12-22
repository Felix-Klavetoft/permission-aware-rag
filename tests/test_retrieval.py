import math
from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st

from permission_aware_rag.embeddings import cache_key
from permission_aware_rag.models import Chunk
from permission_aware_rag.retrieval import (
    cosine_similarity,
    index_for_user,
    rank_chunks,
    search_chunks,
    search_for_user,
    semantic_search,
    visible_chunks,
)
from tests.conftest import fake_vector


def chunk(chunk_id: str, groups: list[str], text: str = "") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        doc_id=chunk_id.split("-p", maxsplit=1)[0],
        title="Titel",
        classification="Internal",
        allowed_groups=groups,
        index=0,
        text=text or chunk_id,
    )


HR = chunk("DOC-001-p0-c0", ["hr", "ledning"], "Lön NV-01")
IT = chunk("DOC-002-p1-c0", ["it"], "Server lön NV-02")
NOBODY = chunk("DOC-003-p2-c0", [], "Lön NV-03")
GROUPS = ["hr", "hr-gamla", "it", "ledning"]
MAX_TOP_K = 5


@dataclass(frozen=True)
class Corpus:
    user_groups: list[str]
    chunks: list[Chunk]
    visible: list[Chunk]


@st.composite
def corpora(draw: st.DrawFn) -> Corpus:
    user_groups = draw(st.lists(st.sampled_from(GROUPS), unique=True))
    foreign_groups = [group for group in GROUPS if group not in user_groups]
    chunks: list[Chunk] = []
    visible: list[Chunk] = []
    min_size = draw(st.sampled_from([0, MAX_TOP_K]))
    for number in draw(st.lists(st.integers(0, 99), unique=True, min_size=min_size)):
        shared = draw(st.permutations(user_groups))[:draw(st.integers(0, 2))]
        foreign = draw(st.permutations(foreign_groups))[:draw(st.integers(0, 2))]
        allowed_groups = draw(st.permutations(shared + foreign))
        item = chunk(f"DOC-{number:03d}-p{number}-c0", allowed_groups)
        chunks.append(item)
        if shared:
            visible.append(item)
    return Corpus(user_groups, chunks, visible)


def test_visible_chunks_needs_a_shared_group() -> None:
    assert visible_chunks([HR, IT, NOBODY], ["ledning"]) == [HR]
    assert visible_chunks([HR, IT, NOBODY], ["it", "hr"]) == [HR, IT]
    assert visible_chunks([HR, IT, NOBODY], []) == []


@given(corpus=corpora())
def test_visible_chunks_are_those_with_a_shared_group_in_their_order(
    corpus: Corpus,
) -> None:
    assert visible_chunks(corpus.chunks, corpus.user_groups) == corpus.visible


def test_search_folds_case() -> None:
    street = chunk("DOC-004-p3-c0", ["it"], "Storgatan, Straße 1")

    assert search_chunks([HR, IT, NOBODY], "LÖN") == [HR, IT, NOBODY]
    assert search_chunks([HR, IT], "server") == [IT]
    assert search_chunks([street], "STRASSE") == [street]


def test_search_for_user_filters_before_matching() -> None:
    assert search_for_user([HR, IT, NOBODY], ["it"], "lön") == [IT]
    assert search_for_user([HR, IT, NOBODY], ["it"], "") == [IT]


def test_cosine_similarity() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([1.0, 0.0], [0.0, 2.0]) == 0.0
    assert math.isclose(cosine_similarity([1.0, 1.0], [1.0, 0.0]), math.sqrt(0.5))


def test_cosine_similarity_rejects_vectors_of_different_length() -> None:
    with pytest.raises(ValueError, match="zip"):
        cosine_similarity([1.0, 0.0], [1.0])


def test_cosine_similarity_rejects_zero_vector() -> None:
    with pytest.raises(ValueError, match="längd 0"):
        cosine_similarity([0.0, 0.0], [1.0, 0.0])


def test_rank_chunks_orders_by_similarity_and_cuts_at_top_k() -> None:
    index = {
        HR.chunk_id: [1.0, 0.0],
        IT.chunk_id: [1.0, 1.0],
        NOBODY.chunk_id: [0.0, 1.0],
    }

    ranked = rank_chunks([1.0, 0.0], [NOBODY, IT, HR], index, 2)

    assert [(round(score, 3), item.chunk_id) for score, item in ranked] == [
        (1.0, HR.chunk_id),
        (0.707, IT.chunk_id),
    ]


def test_rank_chunks_keeps_input_order_for_equal_scores() -> None:
    index = {IT.chunk_id: [1.0, 0.0], HR.chunk_id: [1.0, 0.0]}

    for chunks in ([IT, HR], [HR, IT]):
        ranked = rank_chunks([1.0, 0.0], chunks, index, top_k=2)

        assert [chunk for _score, chunk in ranked] == chunks


def test_rank_chunks_rejects_top_k_below_one() -> None:
    with pytest.raises(ValueError, match="top_k"):
        rank_chunks([1.0], [HR], {HR.chunk_id: [1.0]}, 0)


def test_semantic_search_never_ranks_an_invisible_chunk() -> None:
    index = {
        HR.chunk_id: [0.0, 1.0],
        IT.chunk_id: [1.0, 0.0],
        NOBODY.chunk_id: [1.0, 0.0],
    }

    results = semantic_search([HR, IT, NOBODY], index, ["hr"], [1.0, 0.0], top_k=1)

    assert [item.chunk_id for _score, item in results] == [HR.chunk_id]


@given(
    corpus=corpora(),
    dimension=st.integers(1, 3),
    top_k=st.integers(1, MAX_TOP_K),
    data=st.data(),
)
def test_hidden_chunks_do_not_change_the_hits_of_semantic_search(
    corpus: Corpus, dimension: int, top_k: int, data: st.DataObject,
) -> None:
    values = st.integers(-10, 10).map(float)
    nonzero_vectors = st.lists(
        values, min_size=dimension, max_size=dimension,
    ).filter(any)
    query = data.draw(nonzero_vectors)
    index = {item.chunk_id: data.draw(nonzero_vectors) for item in corpus.chunks}
    visible_index = {item.chunk_id: index[item.chunk_id] for item in corpus.visible}
    groups = corpus.user_groups

    hits = semantic_search(corpus.chunks, index, groups, query, top_k)

    assert len(hits) == min(top_k, len(corpus.visible))
    assert hits == semantic_search(corpus.visible, visible_index, groups, query, top_k)


@pytest.mark.parametrize(
    ("groups", "scores"),
    [
        (["it"], {"DOC-012-p28-c0": 1.0}),
        (["hr", "it"], {"DOC-012-p28-c0": 1.0, "DOC-012-p11-c0": -1.0}),
    ],
    ids=["first-is-hidden", "both-are-visible"],
)
def test_two_documents_with_the_same_id_keep_their_own_vectors(
    groups: list[str], scores: dict[str, float],
) -> None:
    first = chunk("DOC-012-p11-c0", ["hr"])
    second = chunk("DOC-012-p28-c0", ["it"])
    cache = {cache_key(first.text): [-1.0], cache_key(second.text): [1.0]}
    index = index_for_user([first, second], ["hr", "it"], cache)

    hits = semantic_search([first, second], index, groups, [1.0])

    assert {item.chunk_id: score for score, item in hits} == scores


def test_semantic_search_default_top_k_is_five() -> None:
    chunks = [chunk(f"DOC-{n:03d}-p{n}-c0", ["it"]) for n in range(7)]
    index = {item.chunk_id: [1.0, float(n)] for n, item in enumerate(chunks)}

    assert len(semantic_search(chunks, index, ["it"], [1.0, 0.0])) == 5


@given(corpus=corpora())
def test_index_for_user_has_a_vector_for_exactly_the_visible_chunks(
    corpus: Corpus,
) -> None:
    cache = {cache_key(item.text): fake_vector(item.text) for item in corpus.chunks}

    index = index_for_user(corpus.chunks, corpus.user_groups, cache)

    assert index == {item.chunk_id: fake_vector(item.text) for item in corpus.visible}
