import math
lazy from pathlib import Path

from permission_aware_rag.embeddings import Vector, embed_with_cache
lazy from permission_aware_rag.models import Chunk

Index = dict[str, Vector]


def visible_chunks(chunks: list[Chunk], user_groups: list[str]) -> list[Chunk]:
    groups = set(user_groups)
    return [chunk for chunk in chunks if groups & set(chunk.allowed_groups)]


def search_chunks(chunks: list[Chunk], query: str) -> list[Chunk]:
    needle = query.casefold()
    return [chunk for chunk in chunks if needle in chunk.text.casefold()]


def search_for_user(
    chunks: list[Chunk], user_groups: list[str], query: str,
) -> list[Chunk]:
    visible = visible_chunks(chunks, user_groups)
    return search_chunks(visible, query)


def cosine_similarity(a: Vector, b: Vector) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        msg = "cosinuslikhet är odefinierad för en vektor med längd 0"
        raise ValueError(msg)
    return dot / (norm_a * norm_b)


def build_index(chunks: list[Chunk], api_key: str, cache_path: Path) -> Index:
    vectors, _stats = embed_with_cache(
        [chunk.text for chunk in chunks], api_key, cache_path,
    )
    index = dict(zip((chunk.chunk_id for chunk in chunks), vectors, strict=True))
    if len(index) != len(chunks):
        msg = f"{len(chunks) - len(index)} dubblerade chunk_id"
        raise ValueError(msg)
    return index


def rank_chunks(
    query_vector: Vector, chunks: list[Chunk], index: Index, top_k: int,
) -> list[tuple[float, Chunk]]:
    if top_k < 1:
        msg = "top_k måste vara minst 1"
        raise ValueError(msg)
    scored = [
        (cosine_similarity(query_vector, index[chunk.chunk_id]), chunk)
        for chunk in chunks
    ]
    return sorted(scored, key=lambda pair: pair[0], reverse=True)[:top_k]


def semantic_search(
    chunks: list[Chunk],
    index: Index,
    user_groups: list[str],
    query_vector: Vector,
    top_k: int = 5,
) -> list[tuple[float, Chunk]]:
    visible = visible_chunks(chunks, user_groups)
    return rank_chunks(query_vector, visible, index, top_k)
