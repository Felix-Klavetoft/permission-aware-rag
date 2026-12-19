from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, cast


@dataclass(slots=True, kw_only=True)
class Document:
    id: str
    title: str
    department: str
    classification: str | None
    owner: str
    allowed_groups: list[str] = field(default_factory=list[str])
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


Record = Mapping[str, object]


def _required_str(record: Record, key: str, where: str) -> str:
    value = record.get(key)
    if value is None or value == "":
        msg = f"{where}: fältet '{key}' saknas"
        raise ValueError(msg)
    if not isinstance(value, str):
        msg = f"{where}: fältet '{key}' måste vara en sträng"
        raise TypeError(msg)
    return value


def _optional_str(record: Record, key: str, where: str) -> str | None:
    value = record.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        msg = f"{where}: fältet '{key}' måste vara en sträng"
        raise TypeError(msg)
    return value


def _document_from_record(raw: object, position: int) -> Document:
    where = f"documents[{position}]"
    if not isinstance(raw, Mapping):
        msg = f"{where}: posten måste vara ett objekt"
        raise TypeError(msg)
    record = cast("Record", raw)

    doc_id = _required_str(record, "id", where)
    where = f"{where} ({doc_id})"

    allowed_groups = record.get("allowed_groups", [])
    if not isinstance(allowed_groups, list) or not all(
        isinstance(group, str) for group in cast("list[object]", allowed_groups)
    ):
        msg = f"{where}: fältet 'allowed_groups' måste vara en lista med strängar"
        raise TypeError(msg)

    size_kb = record.get("size_kb")
    if size_kb is None:
        msg = f"{where}: fältet 'size_kb' saknas"
        raise ValueError(msg)
    if not isinstance(size_kb, int) or isinstance(size_kb, bool):
        msg = f"{where}: fältet 'size_kb' måste vara ett heltal"
        raise TypeError(msg)

    return Document(
        id=doc_id,
        title=_required_str(record, "title", where),
        department=_required_str(record, "department", where),
        classification=_optional_str(record, "classification", where),
        owner=_required_str(record, "owner", where),
        allowed_groups=list(cast("list[str]", allowed_groups)),
        last_modified=_optional_str(record, "last_modified", where),
        size_kb=size_kb,
        text=_required_str(record, "text", where),
    )


def load_documents(data: Mapping[str, Any]) -> list[Document]:
    records = data.get("documents")
    if records is None:
        msg = "'documents' saknas"
        raise ValueError(msg)
    if not isinstance(records, list):
        msg = "'documents' måste vara en lista"
        raise TypeError(msg)
    return [
        _document_from_record(record, position)
        for position, record in enumerate(cast("list[object]", records))
    ]
