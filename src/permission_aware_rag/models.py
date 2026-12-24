import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast
lazy from collections.abc import Iterable
lazy from pathlib import Path

MAX_QUESTION_BYTES = 8192
MAX_QUOTED_CHARACTERS = 60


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


class QuestionError(Exception):
    pass


Record = Mapping[str, object]


def _quoted(value: str | int) -> str:
    text = str(value)
    if not text.isprintable():
        text = repr(text)[1:-1]
    if len(text) > MAX_QUOTED_CHARACTERS:
        return f"{text[:MAX_QUOTED_CHARACTERS]}..."
    return text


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
    where = f"{where} ({_quoted(doc_id)})"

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


def _records(data: object, key: str) -> list[object]:
    return _required_list(_required_object(data, "toppnivån"), key)


def load_documents(data: object) -> list[Document]:
    return [
        _document_from_record(record, position)
        for position, record in enumerate(_records(data, "documents"))
    ]


def _user_from_record(raw: object, position: int) -> User:
    where = f"users[{position}]"
    record = _required_object(raw, f"{where}: posten")
    username = _required_str(record, "username", where)
    where = f"{where} ({_quoted(username)})"
    return User(username=username, groups=_groups(record, "groups", where))


def _check_usernames_differ(usernames: Iterable[object]) -> None:
    positions: dict[str, int] = {}
    for position, username in enumerate(usernames):
        if not isinstance(username, str):
            continue
        first = positions.setdefault(username, position)
        if first != position:
            where = f"users[{position}] ({_quoted(username)})"
            msg = f"{where}: fältet 'username' är samma som i users[{first}]"
            raise ValueError(msg)


def load_users(data: object) -> list[User]:
    users = [
        _user_from_record(record, position)
        for position, record in enumerate(_records(data, "users"))
    ]
    _check_usernames_differ(user.username for user in users)
    return users


def check_report_data(data: Record) -> None:
    if "company" not in data:
        msg = "'company' saknas"
        raise ValueError(msg)
    for key in ("groups", "classifications"):
        _required_list(data, key)
    for position, raw in enumerate(_required_list(data, "documents")):
        where = f"documents[{position}]"
        document = _required_object(raw, f"{where}: posten")
        for key in ("id", "department", "classification"):
            if isinstance(document.get(key), (list, dict)):
                msg = f"{where}: fältet '{key}' måste vara en sträng"
                raise TypeError(msg)
        _groups(document, "allowed_groups", where)
    usernames: list[object] = []
    for position, raw in enumerate(_required_list(data, "users")):
        where = f"users[{position}]"
        user = _required_object(raw, f"{where}: posten")
        if "username" not in user:
            msg = f"{where}: fältet 'username' saknas"
            raise ValueError(msg)
        _groups(user, "groups", where)
        usernames.append(user["username"])
    _check_usernames_differ(usernames)


def check_question(question: str) -> None:
    if not question.strip():
        msg = "saknar text"
        raise QuestionError(msg)
    if len(question.encode()) > MAX_QUESTION_BYTES:
        msg = f"är längre än {MAX_QUESTION_BYTES} byte"
        raise QuestionError(msg)


def _eval_case_from_record(
    raw: object, number: int, documents: list[Document],
) -> EvalCase:
    where = f"cases[{number}]"
    record = _required_object(raw, f"{where}: posten")

    case_id = _required_str(record, "case_id", where)
    where = f"{where} ({_quoted(case_id)})"

    query = _required_str(record, "query", where)
    try:
        check_question(query)
    except UnicodeEncodeError:
        msg = f"{where}: fältet 'query' går inte att skriva som UTF-8"
        raise ValueError(msg) from None
    except QuestionError as error:
        msg = f"{where}: fältet 'query' {error}"
        raise ValueError(msg) from None
    document_id = _required_str(record, "document_id", where)
    position = _required_int(record, "document_position", where)
    if not 0 <= position < len(documents):
        msg = f"{where}: det finns inget dokument på position {_quoted(position)}"
        raise ValueError(msg)
    found_id = documents[position].id
    if found_id != document_id:
        msg = (
            f"{where}: dokumentet på position {position} är {_quoted(found_id)}, "
            f"inte {_quoted(document_id)}"
        )
        raise ValueError(msg)

    return EvalCase(
        case_id=case_id,
        query=query,
        document_id=document_id,
        document_position=position,
    )


def load_eval_cases(data: object, documents: list[Document]) -> list[EvalCase]:
    records = _records(data, "cases")
    if not records:
        msg = "'cases' måste innehålla minst ett fall"
        raise ValueError(msg)

    cases: list[EvalCase] = []
    case_ids: set[str] = set()
    for number, record in enumerate(records):
        case = _eval_case_from_record(record, number, documents)
        if case.case_id in case_ids:
            where = f"cases[{number}] ({_quoted(case.case_id)})"
            msg = f"{where}: fältet 'case_id' måste vara unikt"
            raise ValueError(msg)
        case_ids.add(case.case_id)
        cases.append(case)
    return cases


def read_eval_cases(path: Path, documents: list[Document]) -> list[EvalCase]:
    try:
        return load_eval_cases(json.loads(path.read_text(encoding="utf-8")), documents)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        raise EvalCasesError(str(error)) from error
