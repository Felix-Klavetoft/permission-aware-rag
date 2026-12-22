import json
import os
import sys
from pathlib import Path
from typing import Any, TypedDict

from dotenv import load_dotenv

from permission_aware_rag.chunking import chunk_all
from permission_aware_rag.console import write_line
from permission_aware_rag.embeddings import EmbeddingError, embed_texts, load_cache
from permission_aware_rag.models import load_documents, load_eval_cases
from permission_aware_rag.retrieval import (
    MissingVectorsError,
    index_for_user,
    search_for_user,
    semantic_search,
)
lazy from permission_aware_rag.embeddings import Vector
lazy from permission_aware_rag.models import Chunk, Document
lazy from permission_aware_rag.retrieval import Index

DATA_FILE = Path(__file__).parent / "data" / "documents.json"
EVAL_FILE = Path(__file__).parent / "data" / "eval.json"
CACHE_PATH = Path(__file__).parent / ".cache" / "embeddings.json"
MARKER_COUNT = 30


class VerifiedRule(TypedDict, total=False):
    exact: set[str]
    includes: set[str]
    excludes: set[str]


VERIFIED: dict[str, VerifiedRule] = {
    "ny.anstalld": {"exact": {
        "NV-01", "NV-03", "NV-04", "NV-08", "NV-09", "NV-11", "NV-13",
        "NV-15", "NV-18", "NV-21", "NV-22", "NV-25", "NV-30",
    }},
    "revisor.extern": {"exact": {"NV-07", "NV-10"}},
    "lina.ost": {"includes": {"NV-29"}, "excludes": {"NV-12"}},
    "johan.ny": {"includes": {"NV-12", "NV-29"}},
}


def found_markers(chunks: list[Chunk], user_groups: list[str]) -> set[str]:
    hits = search_for_user(chunks, user_groups, "NV-")
    found: set[str] = set()
    for chunk in hits:
        for n in range(1, MARKER_COUNT + 1):
            marker = f"NV-{n:02d}"
            if marker in chunk.text:
                found.add(marker)
    return found


def expected_markers(documents: list[Document], user_groups: list[str]) -> set[str]:
    groups = set(user_groups)
    expected: set[str] = set()
    for position, doc in enumerate(documents):
        if groups & set(doc.allowed_groups):
            expected.add(f"NV-{position + 1:02d}")
    return expected


def missing_markers(documents: list[Document], chunks: list[Chunk]) -> list[str]:
    missing: list[str] = []
    for position, doc in enumerate(documents):
        marker = f"NV-{position + 1:02d}"
        if not any(
            chunk.chunk_id == f"{doc.id}-p{position}-c{chunk.index}"
            and marker in chunk.text
            for chunk in chunks
        ):
            missing.append(f"{marker} i {doc.id} (position {position})")
    return missing


def allowed_prefixes(documents: list[Document], user_groups: list[str]) -> set[str]:
    groups = set(user_groups)
    return {
        f"{doc.id}-p{position}-"
        for position, doc in enumerate(documents)
        if groups & set(doc.allowed_groups)
    }


def semantic_errors(
    documents: list[Document],
    chunks: list[Chunk],
    index: Index,
    query_vectors: list[Vector],
    user_groups: list[str],
) -> tuple[set[str], list[str], list[str]]:
    prefixes = allowed_prefixes(documents, user_groups)
    returned: set[str] = set()
    for query_vector in query_vectors:
        for _score, chunk in semantic_search(
            chunks, index, user_groups, query_vector, top_k=len(chunks),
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


def verified_errors(username: str, found: set[str]) -> list[str]:
    rule = VERIFIED.get(username)
    if rule is None:
        return []
    errors: list[str] = []
    if "exact" in rule:
        extra = sorted(found - rule["exact"])
        absent = sorted(rule["exact"] - found)
        if extra:
            errors.append(f"facit: ser för mycket: {', '.join(extra)}")
        if absent:
            errors.append(f"facit: ser för lite:   {', '.join(absent)}")
    absent = sorted(rule.get("includes", set[str]()) - found)
    if absent:
        errors.append(f"facit: saknar:         {', '.join(absent)}")
    forbidden = sorted(rule.get("excludes", set[str]()) & found)
    if forbidden:
        errors.append(f"facit: får inte se:    {', '.join(forbidden)}")
    return errors


def _queries_or_exit(documents: list[Document]) -> list[str]:
    try:
        data = json.loads(EVAL_FILE.read_text(encoding="utf-8"))
        cases = load_eval_cases(data, documents)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        reason = str(error).encode(errors="backslashreplace").decode()
        write_line(f"FEL frågorna i data/eval.json kunde inte läsas: {reason}")
        sys.exit(1)
    return [case.query for case in cases]


def _indexes_and_query_vectors(
    users: list[dict[str, Any]], chunks: list[Chunk], queries: list[str],
) -> tuple[list[Index], list[Vector]]:
    load_dotenv(Path(__file__).parent / ".env")
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        write_line("FEL OPENAI_API_KEY saknas, semantisk kontroll kan inte köras")
        sys.exit(1)
    try:
        cache = load_cache(CACHE_PATH)
        indexes = [
            index_for_user(chunks, user.get("groups", []), cache) for user in users
        ]
        query_vectors, _tokens = embed_texts(queries, api_key)
    except MissingVectorsError as error:
        write_line(f"FEL {error}")
        sys.exit(1)
    except EmbeddingError as error:
        write_line(f"FEL embedding misslyckades: {error}")
        sys.exit(1)
    return indexes, query_vectors


def _check_user(
    user: dict[str, Any],
    documents: list[Document],
    chunks: list[Chunk],
    index: Index,
    query_vectors: list[Vector],
) -> bool:
    username = user["username"]
    groups = user.get("groups", [])
    found = found_markers(chunks, groups)
    expected = expected_markers(documents, groups)
    leaked = sorted(found - expected)
    missing = sorted(expected - found)

    verified_failures = verified_errors(username, found)
    returned, sem_leaked, sem_missing = semantic_errors(
        documents, chunks, index, query_vectors, groups,
    )

    if not (leaked or missing or verified_failures or sem_leaked or sem_missing):
        write_line(
            f"OK  {username} ({len(found)} markörer, "
            f"{len(returned)} chunkar via {len(query_vectors)} frågor)",
        )
        return False
    write_line(f"FEL {username}")
    if leaked:
        write_line(f"  ser för mycket: {', '.join(leaked)}")
    if missing:
        write_line(f"  ser för lite:   {', '.join(missing)}")
    for line in verified_failures:
        write_line(f"  {line}")
    if sem_leaked:
        write_line(
            f"  semantiskt läckage: {len(sem_leaked)} chunkar, "
            f"t.ex. {', '.join(sem_leaked[:3])}",
        )
    if sem_missing:
        write_line(f"  semantiskt saknas:  {', '.join(sem_missing)}")
    return True


def main() -> None:
    with DATA_FILE.open(encoding="utf-8") as file:
        data: dict[str, Any] = json.load(file)
    documents = load_documents(data)
    queries = _queries_or_exit(documents)
    chunks = chunk_all(documents)
    indexes, query_vectors = _indexes_and_query_vectors(
        data["users"], chunks, queries,
    )

    any_error = False
    for user, index in zip(data["users"], indexes, strict=True):
        if _check_user(user, documents, chunks, index, query_vectors):
            any_error = True

    missing = missing_markers(documents, chunks)
    if missing:
        any_error = True
        write_line(f"FEL markör saknas: {', '.join(missing)}")

    unknown = sorted(set(VERIFIED) - {user["username"] for user in data["users"]})
    if unknown:
        any_error = True
        write_line(f"FEL facit nämner okända användare: {', '.join(unknown)}")

    if any_error:
        sys.exit(1)


if __name__ == "__main__":
    main()
