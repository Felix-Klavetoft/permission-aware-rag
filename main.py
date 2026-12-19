import argparse
import json
import os
import sys
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any, NoReturn

from dotenv import load_dotenv

from permission_aware_rag.chunking import CHUNK_SIZE, chunk_all
from permission_aware_rag.console import write_line
from permission_aware_rag.embeddings import (
    EMBEDDING_MODEL,
    EmbeddingError,
    embed_query,
    embed_with_cache,
)
from permission_aware_rag.models import load_documents
from permission_aware_rag.retrieval import build_index, search_for_user, semantic_search
lazy from permission_aware_rag.models import Chunk, Document

CACHE_PATH = Path(__file__).parent / ".cache" / "embeddings.json"

RawDocument = Mapping[str, Any]
Data = dict[str, Any]

DEPARTMENT_GROUPS = {
    "HR": "hr",
    "Ekonomi": "ekonomi",
    "IT": "it",
    "Ledning": "ledning",
    "Sälj": "salj",
}


def load_json_file(file_path: str) -> Data | None:
    try:
        with Path(file_path).open(encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        write_line(f"Filen '{file_path}' hittades inte.", sys.stderr)
        return None
    except OSError:
        write_line(f"Filen '{file_path}' kunde inte läsas.", sys.stderr)
        return None
    except (json.JSONDecodeError, UnicodeDecodeError):
        write_line(f"Filen '{file_path}' är inte en giltig JSON-fil.", sys.stderr)
        return None


def count_by(documents: list[RawDocument], field: str) -> dict[Any, int]:
    counts: dict[Any, int] = {}
    for doc in documents:
        value = doc.get(field, "saknas")
        if value is None:
            value = "saknas"
        counts[value] = counts.get(value, 0) + 1
    return counts


def find_shared_with(
    documents: list[RawDocument], classifications: tuple[str, ...], group: str,
) -> list[Any]:
    result: list[Any] = []
    for doc in documents:
        classification = doc.get("classification")
        groups = doc.get("allowed_groups", [])
        if classification in classifications and group in groups:
            result.append(doc.get("id"))
    return result


def find_restricted_department_issues(
    documents: list[RawDocument], department_groups: Mapping[Any, str],
) -> list[tuple[Any, Any, Any]]:
    result: list[tuple[Any, Any, Any]] = []
    for doc in documents:
        if doc.get("classification") != "Restricted":
            continue

        department = doc.get("department")
        department_group = department_groups.get(department)
        result.extend(
            (doc.get("id"), department, group)
            for group in doc.get("allowed_groups", [])
            if group not in (department_group, "ledning")
        )

    return result


def find_classification_issues(
    documents: list[RawDocument], allowed: list[str],
) -> tuple[list[Any], list[Any]]:
    missing: list[Any] = []
    unknown: list[Any] = []

    for doc in documents:
        value = doc.get("classification")
        if not value:
            missing.append(doc.get("id"))
        elif value not in allowed:
            unknown.append(doc.get("id"))
    return missing, unknown


def find_empty_groups(documents: list[RawDocument]) -> list[Any]:
    result: list[Any] = []
    for doc in documents:
        groups = doc.get("allowed_groups", [])
        if not groups:
            result.append(doc.get("id"))
    return result


def find_unknown_groups(
    documents: list[RawDocument], known_groups: list[str],
) -> list[tuple[Any, Any]]:
    result: list[tuple[Any, Any]] = []
    for doc in documents:
        result.extend(
            (doc.get("id"), group)
            for group in doc.get("allowed_groups", [])
            if group not in known_groups
        )
    return result


def find_duplicate_ids(documents: list[RawDocument]) -> list[Any]:
    counts = count_by(documents, "id")
    result: list[Any] = []

    for doc_id, count in counts.items():
        if count > 1:
            result.append(doc_id)

    return result


def find_invalid_dates(documents: list[RawDocument]) -> list[tuple[Any, Any]]:
    return [
        (doc.get("id"), doc.get("last_modified"))
        for doc in documents
        if not _is_iso_date(doc.get("last_modified"))
    ]


def _is_iso_date(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def find_chunk_issues(
    documents: list[Document], chunks: list[Chunk], max_length: int = CHUNK_SIZE,
) -> tuple[list[str], list[tuple[str, int]], list[tuple[str, int, str]]]:
    counts: dict[str, int] = {}
    for chunk in chunks:
        counts[chunk.chunk_id] = counts.get(chunk.chunk_id, 0) + 1
    duplicates = [chunk_id for chunk_id, count in counts.items() if count > 1]

    too_long = [
        (chunk.chunk_id, len(chunk.text))
        for chunk in chunks
        if len(chunk.text) > max_length
    ]

    missing_markers: list[tuple[str, int, str]] = []
    for position, doc in enumerate(documents):
        marker = f"NV-{position + 1:02d}"
        prefix = f"{doc.id}-p{position}-"
        found = any(
            chunk.chunk_id.startswith(prefix) and marker in chunk.text
            for chunk in chunks
        )
        if not found:
            missing_markers.append((doc.id, position, marker))

    return duplicates, too_long, missing_markers


def find_user(users: list[dict[str, Any]], username: str) -> dict[str, Any] | None:
    for user in users:
        if user.get("username") == username:
            return user
    return None


def visible_documents(
    documents: list[RawDocument], user_groups: list[str],
) -> list[RawDocument]:
    result: list[RawDocument] = []
    for doc in documents:
        doc_groups = doc.get("allowed_groups", [])
        if set(user_groups) & set(doc_groups):
            result.append(doc)
    return result


def search_titles(documents: list[RawDocument], query: str) -> list[RawDocument]:
    result: list[RawDocument] = []
    for doc in documents:
        title = doc.get("title", "")
        if query.casefold() in title.casefold():
            result.append(doc)
    return result


def _count_lines(data: Data, documents: list[RawDocument]) -> list[str]:
    lines: list[str] = []
    lines.append("# Rapport")
    lines.append("")
    lines.append(f"**{data['company']}**")
    lines.append(f"Antal dokument: {len(documents)}")
    lines.append("")
    lines.append("## Per klassning")
    for name, count in count_by(documents, "classification").items():
        lines.append(f"- {name}: {count}")

    lines.append("")
    lines.append("## Per avdelning")
    for name, count in count_by(documents, "department").items():
        lines.append(f"- {name}: {count}")
    return lines


def _sharing_lines(documents: list[RawDocument]) -> list[str]:
    lines: list[str] = []
    lines.append("")
    lines.append("## Överdelning: Confidential/Restricted delade med alla-anstallda")
    shared = find_shared_with(
        documents, ("Confidential", "Restricted"), "alla-anstallda",
    )
    lines.extend(f"- {doc_id}" for doc_id in shared or ["Inga"])

    lines.append("")
    lines.append("## Överdelning: Restricted delade med extern-revisor")
    shared = find_shared_with(documents, ("Restricted",), "extern-revisor")
    lines.extend(f"- {doc_id}" for doc_id in shared or ["Inga"])

    department_issues = find_restricted_department_issues(
        documents, DEPARTMENT_GROUPS,
    )
    lines.append("")
    lines.append("## Överdelning: Restricted delade utanför avdelningen och ledning")
    if department_issues:
        lines.extend(
            f"- {doc_id} ({department}): {group}"
            for doc_id, department, group in department_issues
        )
    else:
        lines.append("- Inga")
    return lines


def _quality_lines(data: Data, documents: list[RawDocument]) -> list[str]:
    lines: list[str] = []
    missing, unknown = find_classification_issues(
        documents, data["classifications"],
    )
    lines.append("")
    lines.append("## Klassning saknas")
    lines.extend(f"- {doc_id}" for doc_id in missing or ["Inga"])

    lines.append("")
    lines.append("## Okänd klassning")
    lines.extend(f"- {doc_id}" for doc_id in unknown or ["Inga"])

    empty_groups = find_empty_groups(documents)
    lines.append("")
    lines.append("## Tom behörighetslista")
    lines.extend(f"- {doc_id}" for doc_id in empty_groups or ["Inga"])

    unknown_groups = find_unknown_groups(documents, data["groups"])
    lines.append("")
    lines.append("## Okänd grupp")
    if unknown_groups:
        lines.extend(f"- {doc_id}: {group}" for doc_id, group in unknown_groups)
    else:
        lines.append("- Inga")

    duplicates = find_duplicate_ids(documents)
    lines.append("")
    lines.append("## Dubblerat ID")
    lines.extend(f"- {doc_id}" for doc_id in duplicates or ["Inga"])

    invalid_dates = find_invalid_dates(documents)
    lines.append("")
    lines.append("## Datum saknas eller är ogiltigt")
    lines.extend(
        f"- {doc_id}: {value if value is not None else 'saknas'}"
        for doc_id, value in invalid_dates or [("Inga", None)]
    )
    return lines


def _chunk_lines(data: Data) -> list[str]:
    lines: list[str] = []
    lines.append("")
    lines.append("## Chunkning")
    try:
        loaded = load_documents(data)
    except (ValueError, TypeError) as error:
        lines.append(f"- Dokumenten kunde inte chunkas: {error}")
        return lines
    chunks = chunk_all(loaded)
    duplicates, too_long, missing_markers = find_chunk_issues(loaded, chunks)
    lines.append(f"Antal chunkar: {len(chunks)}")
    lines.append("")
    lines.append("### Dubblerat chunk-id")
    lines.extend(f"- {chunk_id}" for chunk_id in duplicates or ["Inga"])
    lines.append("")
    lines.append(f"### Chunk längre än {CHUNK_SIZE} tecken")
    if too_long:
        lines.extend(
            f"- {chunk_id}: {length} tecken" for chunk_id, length in too_long
        )
    else:
        lines.append("- Inga")
    lines.append("")
    lines.append("### Markör saknas")
    if missing_markers:
        lines.extend(
            f"- {doc_id} (position {position}): {marker}"
            for doc_id, position, marker in missing_markers
        )
    else:
        lines.append("- Inga")
    return lines


def build_report(data: Data) -> list[str]:
    documents: list[RawDocument] = data["documents"]
    lines = _count_lines(data, documents)
    lines.extend(_sharing_lines(documents))
    lines.extend(_quality_lines(data, documents))
    lines.extend(_chunk_lines(data))

    lines.append("")
    lines.append("## Synliga dokument per användare")
    for user in data["users"]:
        visible_count = len(visible_documents(documents, user.get("groups", [])))
        lines.append(f"- {user['username']}: {visible_count}")

    return lines


def _fail(message: str) -> NoReturn:
    write_line(message, sys.stderr)
    sys.exit(1)


def _user_or_exit(data: Data, username: str) -> dict[str, Any]:
    user = find_user(data["users"], username)
    if user is None:
        _fail(f"Okänd användare: {username}")
    return user


def _api_key_or_exit() -> str:
    load_dotenv()
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        _fail("OPENAI_API_KEY saknas i miljön eller .env")
    return api_key


def _chunks_or_exit(data: Data) -> list[Chunk]:
    try:
        return chunk_all(load_documents(data))
    except (ValueError, TypeError) as error:
        _fail(f"Dokumenten kunde inte chunkas: {error}")


def _search(data: Data, username: str, query: str) -> None:
    user = _user_or_exit(data, username)
    chunks = _chunks_or_exit(data)
    results = search_for_user(chunks, user.get("groups", []), query)
    for chunk in results:
        write_line(f"{chunk.chunk_id}")
    write_line(f"{len(results)} träffar")


def _embed(data: Data) -> None:
    api_key = _api_key_or_exit()
    chunks = _chunks_or_exit(data)
    try:
        vectors, stats = embed_with_cache(
            [chunk.text for chunk in chunks], api_key, CACHE_PATH,
        )
    except EmbeddingError as error:
        _fail(f"Embedding misslyckades: {error}")

    dimensions = sorted({len(vector) for vector in vectors})
    write_line(f"Modell: {EMBEDDING_MODEL}")
    write_line(f"Chunkar: {len(chunks)}")
    write_line(f"Träffar i cache: {stats['hits']}")
    write_line(f"Nya embeddings: {stats['misses']}")
    write_line(f"Tokens: {stats['tokens']}")
    write_line(f"Dimensioner: {', '.join(str(d) for d in dimensions)}")
    write_line(f"Cache: {CACHE_PATH}")


def _semantic(data: Data, username: str, query: str, top_k: int) -> None:
    user = _user_or_exit(data, username)
    api_key = _api_key_or_exit()
    chunks = _chunks_or_exit(data)
    try:
        index = build_index(chunks, api_key, CACHE_PATH)
        query_vector = embed_query(query, api_key)
    except EmbeddingError as error:
        _fail(f"Embedding misslyckades: {error}")

    results = semantic_search(
        chunks, index, user.get("groups", []), query_vector, top_k=top_k,
    )
    for score, chunk in results:
        excerpt = " ".join(chunk.text.split())[:80]
        write_line(f"{score:.3f}  {chunk.chunk_id}  {excerpt}")
    write_line(f"{len(results)} träffar")


def _report(data: Data) -> None:
    text = "\n".join(build_report(data))
    write_line(text)

    Path("reports").mkdir(exist_ok=True)
    Path("reports/report.md").write_text(text, encoding="utf-8")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rapport och sökning i dokument.")
    parser.add_argument("file", help="sökväg till json-fil")
    subparsers = parser.add_subparsers(dest="command")
    search_parser = subparsers.add_parser(
        "search", help="sök i chunkar som en användare",
    )
    search_parser.add_argument("--user", required=True, help="användarnamn")
    search_parser.add_argument("--query", required=True, help="sökord")
    subparsers.add_parser("embed", help="bädda in alla chunkar, med cache i .cache/")
    semantic_parser = subparsers.add_parser(
        "semantic", help="vektorsökning bland chunkar som användaren får se",
    )
    semantic_parser.add_argument("--user", required=True, help="användarnamn")
    semantic_parser.add_argument("--query", required=True, help="fråga")
    semantic_parser.add_argument(
        "--top-k", type=int, default=5, help="antal träffar (standard 5)",
    )
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    if args.command == "semantic" and args.top_k < 1:
        parser.error("--top-k måste vara minst 1")

    data = load_json_file(args.file)
    if data is None:
        sys.exit(1)

    if args.command == "search":
        _search(data, args.user, args.query)
    elif args.command == "embed":
        _embed(data)
    elif args.command == "semantic":
        _semantic(data, args.user, args.query, args.top_k)
    else:
        _report(data)


if __name__ == "__main__":
    main()
