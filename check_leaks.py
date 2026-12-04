import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from chunking import chunk_all
from embeddings import EmbeddingError, embed_texts
from models import load_documents
from retrieval import build_index, search_for_user, semantic_search

DATA_FILE = Path(__file__).parent / "data" / "documents.json"
MARKER_COUNT = 30

# Mänskligt verifierat facit, oberoende av koden. Fångar fel som finns både i
# expected_markers och i chunk-flödet, eftersom de då ändå stämmer överens.
# "exact": precis dessa markörer. "includes"/"excludes": måste/får inte finnas.
VERIFIED = {
    "ny.anstalld": {"exact": {
        "NV-01", "NV-03", "NV-04", "NV-08", "NV-09", "NV-11", "NV-13",
        "NV-15", "NV-18", "NV-21", "NV-22", "NV-25", "NV-30",
    }},
    "revisor.extern": {"exact": {"NV-07", "NV-10"}},
    "lina.ost": {"includes": {"NV-29"}, "excludes": {"NV-12"}},
    "johan.ny": {"includes": {"NV-12", "NV-29"}},
}


def found_markers(chunks, user_groups):
    """Markörer som användaren faktiskt hittar via samma sökflöde som CLI:t."""
    hits = search_for_user(chunks, user_groups, "NV-")
    found = set()
    for chunk in hits:
        for n in range(1, MARKER_COUNT + 1):
            marker = f"NV-{n:02d}"
            if marker in chunk.text:
                found.add(marker)
    return found


def expected_markers(documents, user_groups):
    """Markörer som användaren borde hitta, räknat direkt från dokumenten."""
    groups = set(user_groups)
    expected = set()
    for position, doc in enumerate(documents):
        if groups & set(doc.allowed_groups):
            expected.add(f"NV-{position + 1:02d}")
    return expected


def allowed_prefixes(documents, user_groups):
    """Chunk-id-prefix för dokument som användaren får se, räknat från dokumenten.

    Medvetet inte visible_chunks: facit och det som testas måste ha olika källor,
    annars tar ett fel i filtret ut sig självt.
    """
    groups = set(user_groups)
    return {
        f"{doc.id}-p{position}-"
        for position, doc in enumerate(documents)
        if groups & set(doc.allowed_groups)
    }


def semantic_errors(documents, chunks, index, query_vectors, user_groups):
    """Kör varje fråga med top_k = alla chunkar och jämför mot dokumentens facit."""
    prefixes = allowed_prefixes(documents, user_groups)
    returned = set()
    for query_vector in query_vectors:
        for _score, chunk in semantic_search(
            chunks, index, user_groups, query_vector, top_k=len(chunks)
        ):
            returned.add(chunk.chunk_id)
    leaked = sorted(
        chunk_id for chunk_id in returned
        if not any(chunk_id.startswith(prefix) for prefix in prefixes)
    )
    missing = sorted(
        prefix.rstrip("-") for prefix in prefixes
        if not any(chunk_id.startswith(prefix) for chunk_id in returned)
    )
    return returned, leaked, missing


def verified_errors(username, found):
    """Jämför det faktiskt hittade mot det hårdkodade facit."""
    rule = VERIFIED.get(username)
    if rule is None:
        return []
    errors = []
    if "exact" in rule:
        extra = sorted(found - rule["exact"])
        absent = sorted(rule["exact"] - found)
        if extra:
            errors.append(f"facit: ser för mycket: {', '.join(extra)}")
        if absent:
            errors.append(f"facit: ser för lite:   {', '.join(absent)}")
    absent = sorted(rule.get("includes", set()) - found)
    if absent:
        errors.append(f"facit: saknar:         {', '.join(absent)}")
    forbidden = sorted(rule.get("excludes", set()) & found)
    if forbidden:
        errors.append(f"facit: får inte se:    {', '.join(forbidden)}")
    return errors


def main():
    with open(DATA_FILE, encoding="utf-8") as file:
        data = json.load(file)
    documents = load_documents(data)
    chunks = chunk_all(documents)

    # Semantisk kontroll: alla titlar som frågor, i en enda batch.
    load_dotenv(Path(__file__).parent / ".env")
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("FEL OPENAI_API_KEY saknas, semantisk kontroll kan inte köras")
        sys.exit(1)
    try:
        index = build_index(chunks, api_key)
        query_vectors, _tokens = embed_texts([doc.title for doc in documents], api_key)
    except EmbeddingError as error:
        print(f"FEL embedding misslyckades: {error}")
        sys.exit(1)

    any_error = False
    for user in data["users"]:
        username = user["username"]
        groups = user.get("groups", [])
        found = found_markers(chunks, groups)
        expected = expected_markers(documents, groups)
        leaked = sorted(found - expected)
        missing = sorted(expected - found)

        facit = verified_errors(username, found)
        returned, sem_leaked, sem_missing = semantic_errors(
            documents, chunks, index, query_vectors, groups
        )

        if leaked or missing or facit or sem_leaked or sem_missing:
            any_error = True
            print(f"FEL {username}")
            if leaked:
                print(f"  ser för mycket: {', '.join(leaked)}")
            if missing:
                print(f"  ser för lite:   {', '.join(missing)}")
            for line in facit:
                print(f"  {line}")
            if sem_leaked:
                print(f"  semantiskt läckage: {len(sem_leaked)} chunkar, t.ex. {', '.join(sem_leaked[:3])}")
            if sem_missing:
                print(f"  semantiskt saknas:  {', '.join(sem_missing)}")
        else:
            print(
                f"OK  {username} ({len(found)} markörer, "
                f"{len(returned)} chunkar via {len(query_vectors)} frågor)"
            )

    unknown = sorted(set(VERIFIED) - {user["username"] for user in data["users"]})
    if unknown:
        any_error = True
        print(f"FEL facit nämner okända användare: {', '.join(unknown)}")

    if any_error:
        sys.exit(1)


if __name__ == "__main__":
    main()
