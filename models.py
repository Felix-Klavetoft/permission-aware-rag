from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True, kw_only=True)
class Document:
    id: str
    title: str
    department: str
    classification: str | None
    owner: str
    allowed_groups: list[str] = field(default_factory=list)
    last_modified: str | None
    size_kb: int
    text: str


@dataclass(slots=True, kw_only=True)
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    classification: str | None
    allowed_groups: list[str]
    index: int
    text: str


def _required_str(record: Mapping[str, Any], key: str, where: str) -> str:
    value = record.get(key)
    if value is None or value == "":
        raise ValueError(f"{where}: fältet '{key}' saknas")
    if not isinstance(value, str):
        raise TypeError(f"{where}: fältet '{key}' måste vara en sträng")
    return value


def _optional_str(record: Mapping[str, Any], key: str, where: str) -> str | None:
    value = record.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise TypeError(f"{where}: fältet '{key}' måste vara en sträng")
    return value


def _document_from_record(record: object, position: int) -> Document:
    where = f"documents[{position}]"
    if not isinstance(record, Mapping):
        raise TypeError(f"{where}: posten måste vara ett objekt")

    # id kontrolleras först så att övriga fel kan peka ut dokumentet.
    doc_id = _required_str(record, "id", where)
    where = f"{where} ({doc_id})"

    allowed_groups = record.get("allowed_groups", [])
    if not isinstance(allowed_groups, list) or not all(
        isinstance(group, str) for group in allowed_groups
    ):
        raise TypeError(
            f"{where}: fältet 'allowed_groups' måste vara en lista med strängar"
        )

    size_kb = record.get("size_kb")
    if size_kb is None:
        raise ValueError(f"{where}: fältet 'size_kb' saknas")
    if not isinstance(size_kb, int) or isinstance(size_kb, bool):
        raise TypeError(f"{where}: fältet 'size_kb' måste vara ett heltal")

    return Document(
        id=doc_id,
        title=_required_str(record, "title", where),
        department=_required_str(record, "department", where),
        classification=_optional_str(record, "classification", where),
        owner=_required_str(record, "owner", where),
        allowed_groups=list(allowed_groups),
        last_modified=_optional_str(record, "last_modified", where),
        size_kb=size_kb,
        text=_required_str(record, "text", where),
    )


def load_documents(data: Mapping[str, Any]) -> list[Document]:
    """Bygg Document-objekt från rådata.

    Kastar ValueError om ett obligatoriskt fält (t.ex. `id`) saknas och
    TypeError om ett fält har fel typ, i stället för att skapa ett Document
    med None i ett fält som är typat som str.
    """
    records = data.get("documents")
    if records is None:
        raise ValueError("'documents' saknas")
    if not isinstance(records, list):
        raise TypeError("'documents' måste vara en lista")
    return [
        _document_from_record(record, position)
        for position, record in enumerate(records)
    ]
