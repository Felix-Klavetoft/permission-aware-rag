import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, cast
lazy from pathlib import Path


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


@dataclass(slots=True, kw_only=True)
class User:
    username: str
    groups: list[str]


@dataclass(slots=True, kw_only=True)
class EvalCase:
    case_id: str
    query: str
    document_id: str
    document_position: int


class EvalCasesError(Exception):
    pass


Record = Mapping[str, object]


def _required_object(raw: object, what: str) -> Record:
    if not isinstance(raw, Mapping):
        msg = f"{what} måste vara ett objekt"
        raise TypeError(msg)
    return cast("Record", raw)


def _required_list(record: Record, key: str) -> list[object]:
    value = record.get(key)
    if value is None:
        msg = f"'{key}' saknas"
        raise ValueError(msg)
    if not isinstance(value, list):
        msg = f"'{key}' måste vara en lista"
        raise TypeError(msg)
    return cast("list[object]", value)


def _required_str(record: Record, key: str, where: str) -> str:
    value = record.get(key)
    if value is None or value == "":
        msg = f"{where}: fältet '{key}' saknas"
        raise ValueError(msg)
    if not isinstance(value, str):
        msg = f"{where}: fältet '{key}' måste vara en sträng"
        raise TypeError(msg)
    return value


def _required_int(record: Record, key: str, where: str) -> int:
    value = record.get(key)
    if value is None:
        msg = f"{where}: fältet '{key}' saknas"
        raise ValueError(msg)
    if not isinstance(value, int) or isinstance(value, bool):
        msg = f"{where}: fältet '{key}' måste vara ett heltal"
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


def _groups(record: Record, key: str, where: str) -> list[str]:
    groups = record.get(key, [])
    if not isinstance(groups, list) or not all(
        isinstance(group, str) for group in cast("list[object]", groups)
    ):
        msg = f"{where}: fältet '{key}' måste vara en lista med strängar"
        raise TypeError(msg)
    return list(cast("list[str]", groups))


def _document_from_record(raw: object, position: int) -> Document:
    where = f"documents[{position}]"
    record = _required_object(raw, f"{where}: posten")

    doc_id = _required_str(record, "id", where)
    where = f"{where} ({doc_id})"

    allowed_groups = _groups(record, "allowed_groups", where)
    size_kb = _required_int(record, "size_kb", where)

    return Document(
        id=doc_id,
        title=_required_str(record, "title", where),
        department=_required_str(record, "department", where),
        classification=_optional_str(record, "classification", where),
        owner=_required_str(record, "owner", where),
        allowed_groups=allowed_groups,
        last_modified=_optional_str(record, "last_modified", where),
        size_kb=size_kb,
        text=_required_str(record, "text", where),
    )


def load_documents(data: Mapping[str, Any]) -> list[Document]:
    return [
        _document_from_record(record, position)
        for position, record in enumerate(_required_list(data, "documents"))
    ]


def _user_from_record(raw: object, position: int) -> User:
    where = f"users[{position}]"
    record = _required_object(raw, f"{where}: posten")
    username = _required_str(record, "username", where)
    return User(
        username=username, groups=_groups(record, "groups", f"{where} ({username})"),
    )


def load_users(data: Mapping[str, Any]) -> list[User]:
    return [
        _user_from_record(record, position)
        for position, record in enumerate(_required_list(data, "users"))
    ]


def _eval_case_from_record(
    raw: object, number: int, documents: list[Document],
) -> EvalCase:
    where = f"cases[{number}]"
    record = _required_object(raw, f"{where}: posten")

    case_id = _required_str(record, "case_id", where)
    where = f"{where} ({case_id})"

    query = _required_str(record, "query", where)
    try:
        query.encode()
    except UnicodeEncodeError:
        msg = f"{where}: fältet 'query' går inte att skriva som UTF-8"
        raise ValueError(msg) from None
    document_id = _required_str(record, "document_id", where)
    position = _required_int(record, "document_position", where)
    if not 0 <= position < len(documents):
        msg = f"{where}: det finns inget dokument på position {position}"
        raise ValueError(msg)
    found_id = documents[position].id
    if found_id != document_id:
        msg = (
            f"{where}: dokumentet på position {position} är {found_id}, "
            f"inte {document_id}"
        )
        raise ValueError(msg)

    return EvalCase(
        case_id=case_id,
        query=query,
        document_id=document_id,
        document_position=position,
    )


def load_eval_cases(data: object, documents: list[Document]) -> list[EvalCase]:
    records = _required_list(_required_object(data, "toppnivån"), "cases")
    if not records:
        msg = "'cases' måste innehålla minst ett fall"
        raise ValueError(msg)

    cases: list[EvalCase] = []
    case_ids: set[str] = set()
    for number, record in enumerate(records):
        case = _eval_case_from_record(record, number, documents)
        if case.case_id in case_ids:
            msg = f"cases[{number}] ({case.case_id}): fältet 'case_id' måste vara unikt"
            raise ValueError(msg)
        case_ids.add(case.case_id)
        cases.append(case)
    return cases


def read_eval_cases(path: Path, documents: list[Document]) -> list[EvalCase]:
    try:
        return load_eval_cases(json.loads(path.read_text(encoding="utf-8")), documents)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        reason = str(error).encode(errors="backslashreplace").decode()
        raise EvalCasesError(reason) from error
