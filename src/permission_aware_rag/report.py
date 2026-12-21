from collections.abc import Mapping
from datetime import date
from typing import Any

from permission_aware_rag.chunking import CHUNK_SIZE, chunk_all
from permission_aware_rag.models import load_documents
lazy from permission_aware_rag.models import Chunk, Document

RawDocument = Mapping[str, Any]
Data = dict[str, Any]

DEPARTMENT_GROUPS = {
    "HR": "hr",
    "Ekonomi": "ekonomi",
    "IT": "it",
    "Ledning": "ledning",
    "Sälj": "salj",
}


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


def visible_documents(
    documents: list[RawDocument], user_groups: list[str],
) -> list[RawDocument]:
    result: list[RawDocument] = []
    for doc in documents:
        doc_groups = doc.get("allowed_groups", [])
        if set(user_groups) & set(doc_groups):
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
