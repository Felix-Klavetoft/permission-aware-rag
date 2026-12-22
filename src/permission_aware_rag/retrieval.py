import math

from permission_aware_rag.embeddings import Vector, cache_key
lazy from permission_aware_rag.embeddings import Cache
lazy from permission_aware_rag.models import Chunk

Index = dict[str, Vector]


class MissingVectorsError(Exception):
    pass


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


def index_for_user(
    chunks: list[Chunk], user_groups: list[str], cache: Cache,
) -> Index:
    visible = visible_chunks(chunks, user_groups)
    index = {
        chunk.chunk_id: cache[key]
        for chunk in visible
        if (key := cache_key(chunk.text)) in cache
    }
    missing = len(visible) - len(index)
    if missing:
        msg = (
            f"{missing} av {len(visible)} synliga chunkar saknar en giltig vektor "
            "i cachen. Kör embed först."
        )
        raise MissingVectorsError(msg)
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
