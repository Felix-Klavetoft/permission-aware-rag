import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from chunking import CHUNK_SIZE, chunk_all
from embeddings import (
    CACHE_PATH,
    EMBEDDING_MODEL,
    EmbeddingError,
    embed_query,
    embed_with_cache,
)
from models import load_documents
from retrieval import build_index, search_for_user, semantic_search


def load_json_file(file_path):
    try:                                   
        with open(file_path, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data
    except FileNotFoundError:
        print(f"Filen '{file_path}' hittades inte.", file=sys.stderr)   
        return None
    except json.JSONDecodeError:
        print(f"Filen '{file_path}' är inte en giltig JSON-fil.", file=sys.stderr)   
        return None


def count_by(documents, field):
    counts = {}
    for doc in documents:
        value = doc.get(field, "saknas")
        if value is None:
            value = "saknas"
        counts[value] = counts.get(value, 0) + 1
    return counts


def find_shared_with(documents, classifications, group):
    result = []
    for doc in documents:
        classification = doc.get("classification")
        groups = doc.get("allowed_groups", [])
        if classification in classifications and group in groups:
            result.append(doc.get("id"))
    return result


def find_restricted_department_issues(documents, department_groups):
    result = []
    for doc in documents:
        if doc.get("classification") != "Restricted":
            continue

        department = doc.get("department")
        department_group = department_groups.get(department)
        for group in doc.get("allowed_groups", []):
            if group != department_group and group != "ledning":
                result.append((doc.get("id"), department, group))

    return result


def find_classification_issues(documents, allowed):
    missing = []
    unknown = []
    
    for doc in documents:
        value = doc.get("classification")
        if not value:
            missing.append(doc.get("id"))
        elif value not in allowed:
            unknown.append(doc.get("id"))
    return missing, unknown


def find_empty_groups(documents):
    result = []
    for doc in documents:
        groups = doc.get("allowed_groups", [])
        if not groups:
            result.append(doc.get("id"))
    return result


def find_unknown_groups(documents, known_groups):
    result = []
    for doc in documents:
        for group in doc.get("allowed_groups", []):
            if group not in known_groups:
                result.append((doc.get("id"), group))
    return result


def find_duplicate_ids(documents):
    counts = count_by(documents, "id")
    result = []

    for doc_id, count in counts.items():
        if count > 1:
            result.append(doc_id)

    return result

def find_invalid_dates(documents):
    result = []
    for doc in documents:
        value = doc.get("last_modified")
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError):
            result.append((doc.get("id"), value))
    return result


def find_chunk_issues(documents, chunks, max_length=CHUNK_SIZE):
    counts = {}
    for chunk in chunks:
        counts[chunk.chunk_id] = counts.get(chunk.chunk_id, 0) + 1
    duplicates = [chunk_id for chunk_id, count in counts.items() if count > 1]

    too_long = [
        (chunk.chunk_id, len(chunk.text))
        for chunk in chunks
        if len(chunk.text) > max_length
    ]

    missing_markers = []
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


def find_user(users, username):
    for user in users:
        if user.get("username") == username:
            return user
    return None


def visible_documents(documents, user_groups):
    result = []
    for doc in documents:
        doc_groups = doc.get("allowed_groups", [])
        if set(user_groups) & set(doc_groups):
            result.append(doc)
    return result


def search_titles(documents, query):
    result = []
    for doc in documents:
        title = doc.get("title", "")
        if query.casefold() in title.casefold():
            result.append(doc)
    return result

def build_report(data):
    documents = data["documents"]
    lines = []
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

    lines.append("")
    lines.append("## Överdelning: Confidential/Restricted delade med alla-anstallda")
    shared = find_shared_with(
        documents, ("Confidential", "Restricted"), "alla-anstallda"
    )
    lines.extend(f"- {doc_id}" for doc_id in shared or ["Inga"])

    lines.append("")
    lines.append("## Överdelning: Restricted delade med extern-revisor")
    shared = find_shared_with(documents, ("Restricted",), "extern-revisor")
    lines.extend(f"- {doc_id}" for doc_id in shared or ["Inga"])

    department_groups = {
        "HR": "hr",
        "Ekonomi": "ekonomi",
        "IT": "it",
        "Ledning": "ledning",
        "Sälj": "salj",
    }
    department_issues = find_restricted_department_issues(
        documents, department_groups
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

    missing, unknown = find_classification_issues(
        documents, data["classifications"]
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

    lines.append("")
    lines.append("## Chunkning")
    try:
        loaded = load_documents(data)
    except (ValueError, TypeError) as error:
        lines.append(f"- Dokumenten kunde inte chunkas: {error}")
    else:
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

    lines.append("")
    lines.append("## Synliga dokument per användare")
    for user in data["users"]:
        visible_count = len(visible_documents(documents, user.get("groups", [])))
        lines.append(f"- {user['username']}: {visible_count}")

    return lines


parser = argparse.ArgumentParser(description="Rapport och sökning i dokument.")
parser.add_argument("file", help="sökväg till json-fil")
subparsers = parser.add_subparsers(dest="command")
search_parser = subparsers.add_parser("search", help="sök i chunkar som en användare")
search_parser.add_argument("--user", required=True, help="användarnamn")
search_parser.add_argument("--query", required=True, help="sökord")
subparsers.add_parser("embed", help="bädda in alla chunkar, med cache i .cache/")
semantic_parser = subparsers.add_parser(
    "semantic", help="vektorsökning bland chunkar som användaren får se"
)
semantic_parser.add_argument("--user", required=True, help="användarnamn")
semantic_parser.add_argument("--query", required=True, help="fråga")
semantic_parser.add_argument("--top-k", type=int, default=5, help="antal träffar (standard 5)")
args = parser.parse_args()
if args.command == "semantic" and args.top_k < 1:
    parser.error("--top-k måste vara minst 1")

data = load_json_file(args.file)
if data is None:
    sys.exit(1)

if args.command == "search":
    user = find_user(data["users"], args.user)
    if user is None:
        print(f"Okänd användare: {args.user}", file=sys.stderr)
        sys.exit(1)

    try:
        chunks = chunk_all(load_documents(data))
    except (ValueError, TypeError) as error:
        print(f"Dokumenten kunde inte chunkas: {error}", file=sys.stderr)
        sys.exit(1)

    results = search_for_user(chunks, user.get("groups", []), args.query)
    for chunk in results:
        print(chunk.chunk_id)
    print(f"{len(results)} träffar")
elif args.command == "embed":
    load_dotenv()
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("OPENAI_API_KEY saknas i miljön eller .env", file=sys.stderr)
        sys.exit(1)

    try:
        chunks = chunk_all(load_documents(data))
    except (ValueError, TypeError) as error:
        print(f"Dokumenten kunde inte chunkas: {error}", file=sys.stderr)
        sys.exit(1)

    try:
        vectors, stats = embed_with_cache([chunk.text for chunk in chunks], api_key)
    except EmbeddingError as error:
        print(f"Embedding misslyckades: {error}", file=sys.stderr)
        sys.exit(1)

    dimensions = sorted({len(vector) for vector in vectors})
    print(f"Modell: {EMBEDDING_MODEL}")
    print(f"Chunkar: {len(chunks)}")
    print(f"Träffar i cache: {stats['hits']}")
    print(f"Nya embeddings: {stats['misses']}")
    print(f"Tokens: {stats['tokens']}")
    print(f"Dimensioner: {', '.join(str(d) for d in dimensions)}")
    print(f"Cache: {CACHE_PATH}")
elif args.command == "semantic":
    # Användaren kontrolleras före nyckel och API-anrop, som i search.
    user = find_user(data["users"], args.user)
    if user is None:
        print(f"Okänd användare: {args.user}", file=sys.stderr)
        sys.exit(1)

    load_dotenv()
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("OPENAI_API_KEY saknas i miljön eller .env", file=sys.stderr)
        sys.exit(1)

    try:
        chunks = chunk_all(load_documents(data))
    except (ValueError, TypeError) as error:
        print(f"Dokumenten kunde inte chunkas: {error}", file=sys.stderr)
        sys.exit(1)

    try:
        index = build_index(chunks, api_key)
        query_vector = embed_query(args.query, api_key)
    except EmbeddingError as error:
        print(f"Embedding misslyckades: {error}", file=sys.stderr)
        sys.exit(1)

    results = semantic_search(
        chunks, index, user.get("groups", []), query_vector, top_k=args.top_k
    )
    for score, chunk in results:
        excerpt = " ".join(chunk.text.split())[:80]
        print(f"{score:.3f}  {chunk.chunk_id}  {excerpt}")
    print(f"{len(results)} träffar")
else:
    lines = build_report(data)
    text = "\n".join(lines)
    print(text)

    Path("reports").mkdir(exist_ok=True)
    with open("reports/report.md", "w", encoding="utf-8") as file:
        file.write(text)
