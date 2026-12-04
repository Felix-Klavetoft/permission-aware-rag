import math

from embeddings import embed_with_cache


def visible_chunks(chunks, user_groups):
    groups = set(user_groups)
    result = []
    for chunk in chunks:
        if groups & set(chunk.allowed_groups):
            result.append(chunk)
    return result


def search_chunks(chunks, query):
    needle = query.casefold()
    result = []
    for chunk in chunks:
        if needle in chunk.text.casefold():
            result.append(chunk)
    return result


def search_for_user(chunks, user_groups, query):
    visible = visible_chunks(chunks, user_groups)
    return search_chunks(visible, query)


def cosine_similarity(a, b):
    # strict=True: olika långa vektorer ger ValueError i stället för att zip
    # tyst kapar den längre och ger ett felaktigt värde.
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        raise ValueError("cosinuslikhet är odefinierad för en vektor med längd 0")
    return dot / (norm_a * norm_b)


def build_index(chunks, api_key):
    vectors, _stats = embed_with_cache([chunk.text for chunk in chunks], api_key)
    index = dict(zip((chunk.chunk_id for chunk in chunks), vectors, strict=True))
    # En dict skriver tyst över dubbletter: då skulle en chunk få en annan
    # chunks vektor och kunna rankas på fel text.
    if len(index) != len(chunks):
        raise ValueError(f"{len(chunks) - len(index)} dubblerade chunk_id")
    return index


def rank_chunks(query_vector, chunks, index, top_k):
    if top_k < 1:
        raise ValueError("top_k måste vara minst 1")
    scored = [
        (cosine_similarity(query_vector, index[chunk.chunk_id]), chunk) for chunk in chunks
    ]
    return sorted(scored, key=lambda pair: pair[0], reverse=True)[:top_k]


def semantic_search(chunks, index, user_groups, query_vector, top_k=5):
    # Behörighet före rankning, som i search_for_user: det som rankas är redan
    # filtrerat, så en osynlig chunk kan aldrig ta en plats bland top_k.
    visible = visible_chunks(chunks, user_groups)
    return rank_chunks(query_vector, visible, index, top_k)
