import re
from typing import Any
lazy from collections.abc import Callable

import pytest

from permission_aware_rag.models import (
    Document,
    EvalCase,
    User,
    load_documents,
    load_eval_cases,
    load_users,
)


def record(**overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "DOC-001",
        "title": "Lönelista",
        "department": "HR",
        "classification": "Restricted",
        "owner": "anna.berg",
        "allowed_groups": ["hr"],
        "last_modified": "2026-01-02",
        "size_kb": 12,
        "text": "NV-01 text",
    }
    base.update(overrides)
    return base


def eval_record(**overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "case_id": "network-zones",
        "query": "Hur är nätverket uppdelat?",
        "document_id": "DOC-012",
        "document_position": 1,
    }
    base.update(overrides)
    return base


def documents_with_a_shared_id() -> list[Document]:
    ids = ["DOC-001", "DOC-012", "DOC-012"]
    return load_documents({"documents": [record(id=doc_id) for doc_id in ids]})


def test_builds_documents_in_order() -> None:
    documents = load_documents(
        {"documents": [record(), record(id="DOC-002", allowed_groups=["it", "hr"])]},
    )

    assert documents[0] == Document(
        id="DOC-001",
        title="Lönelista",
        department="HR",
        classification="Restricted",
        owner="anna.berg",
        allowed_groups=["hr"],
        last_modified="2026-01-02",
        size_kb=12,
        text="NV-01 text",
    )
    assert (documents[1].id, documents[1].allowed_groups) == ("DOC-002", ["it", "hr"])


def test_optional_fields_become_none_or_empty() -> None:
    raw = record(classification="", last_modified=None)
    del raw["allowed_groups"]

    [document] = load_documents({"documents": [raw]})

    assert document.classification is None
    assert document.last_modified is None
    assert document.allowed_groups == []


def test_allowed_groups_is_a_copy() -> None:
    groups = ["hr"]
    [document] = load_documents({"documents": [record(allowed_groups=groups)]})

    groups.append("it")

    assert document.allowed_groups == ["hr"]


@pytest.mark.parametrize(
    ("data", "error", "message"),
    [
        ({}, ValueError, "'documents' saknas"),
        ({"documents": {}}, TypeError, "'documents' måste vara en lista"),
        ({"documents": ["x"]}, TypeError, r"^documents\[0\]: posten måste vara"),
        (
            {"documents": [record(), record(id=None)]},
            ValueError,
            r"^documents\[1\]: fältet 'id' saknas$",
        ),
        ({"documents": [record(id="")]}, ValueError, "fältet 'id' saknas"),
        ({"documents": [record(id=7)]}, TypeError, "fältet 'id' måste vara en sträng"),
        (
            {"documents": [record(title="")]},
            ValueError,
            r"^documents\[0\] \(DOC-001\): fältet 'title' saknas$",
        ),
        ({"documents": [record(owner=1)]}, TypeError, "'owner' måste vara en sträng"),
        (
            {"documents": [record(classification=3)]},
            TypeError,
            "'classification' måste vara en sträng",
        ),
        (
            {"documents": [record(allowed_groups="hr")]},
            TypeError,
            "'allowed_groups' måste vara en lista med strängar",
        ),
        (
            {"documents": [record(allowed_groups=["hr", 1])]},
            TypeError,
            "'allowed_groups' måste vara en lista med strängar",
        ),
        ({"documents": [record(size_kb=None)]}, ValueError, "'size_kb' saknas"),
        ({"documents": [record(size_kb=True)]}, TypeError, "'size_kb' måste vara"),
        ({"documents": [record(size_kb=1.5)]}, TypeError, "'size_kb' måste vara"),
        ({"documents": [record(text="")]}, ValueError, "fältet 'text' saknas"),
    ],
)
def test_rejects_invalid_records(
    data: dict[str, Any],
    error: type[Exception],
    message: str,
) -> None:
    with pytest.raises(error, match=message):
        load_documents(data)


def test_builds_users_in_order_and_a_user_without_groups_gets_none() -> None:
    users = load_users(
        {"users": [{"username": "bo.ek", "groups": ["hr"]}, {"username": "eva.lind"}]},
    )

    assert users == [
        User(username="bo.ek", groups=["hr"]),
        User(username="eva.lind", groups=[]),
    ]


@pytest.mark.parametrize(
    ("data", "error", "message"),
    [
        ({}, ValueError, "^'users' saknas$"),
        ({"users": {"bo.ek": ["hr"]}}, TypeError, "^'users' måste vara en lista$"),
        ({"users": ["bo.ek"]}, TypeError, r"^users\[0\]: posten måste vara"),
        (
            {"users": [{"username": "bo.ek"}, {"groups": ["hr"]}]},
            ValueError,
            r"^users\[1\]: fältet 'username' saknas$",
        ),
        (
            {"users": [{"username": name} for name in ("bo.ek", "eva.lind", "bo.ek")]},
            ValueError,
            r"^users\[2\] \(bo\.ek\): fältet 'username' är samma som i users\[0\]$",
        ),
        *[
            (
                {"users": [{"username": "bo.ek", "groups": groups}]},
                TypeError,
                r"^users\[0\] \(bo\.ek\): fältet 'groups' måste vara en lista med",
            )
            for groups in (None, "hr", ["hr", 1])
        ],
    ],
)
def test_rejects_invalid_users(
    data: dict[str, Any], error: type[Exception], message: str,
) -> None:
    with pytest.raises(error, match=message):
        load_users(data)


def test_builds_eval_cases_in_order_for_two_documents_with_the_same_id() -> None:
    changes = eval_record(
        case_id="network-changes", query="Vad ska ändras?", document_position=2,
    )

    cases = load_eval_cases(
        {"cases": [changes, eval_record()]}, documents_with_a_shared_id(),
    )

    assert cases == [
        EvalCase(
            case_id="network-changes",
            query="Vad ska ändras?",
            document_id="DOC-012",
            document_position=2,
        ),
        EvalCase(
            case_id="network-zones",
            query="Hur är nätverket uppdelat?",
            document_id="DOC-012",
            document_position=1,
        ),
    ]


@pytest.mark.parametrize(
    ("data", "error", "message"),
    [
        ([], TypeError, "toppnivån måste vara ett objekt"),
        ({}, ValueError, "'cases' saknas"),
        ({"cases": {}}, TypeError, "'cases' måste vara en lista"),
        ({"cases": []}, ValueError, "'cases' måste innehålla minst ett fall"),
        ({"cases": ["x"]}, TypeError, "cases[0]: posten måste vara ett objekt"),
        (
            {"cases": [eval_record(), eval_record(case_id=None)]},
            ValueError,
            "cases[1]: fältet 'case_id' saknas",
        ),
        (
            {"cases": [eval_record(case_id="")]},
            ValueError,
            "cases[0]: fältet 'case_id' saknas",
        ),
        (
            {"cases": [eval_record(case_id=7)]},
            TypeError,
            "cases[0]: fältet 'case_id' måste vara en sträng",
        ),
        (
            {"cases": [eval_record(query="")]},
            ValueError,
            "cases[0] (network-zones): fältet 'query' saknas",
        ),
        (
            {"cases": [eval_record(query=["x"])]},
            TypeError,
            "cases[0] (network-zones): fältet 'query' måste vara en sträng",
        ),
        (
            {"cases": [eval_record(query="Vad är \ud800?")]},
            ValueError,
            "cases[0] (network-zones): fältet 'query' går inte att skriva som UTF-8",
        ),
        (
            {"cases": [eval_record(query=" \n")]},
            ValueError,
            "cases[0] (network-zones): fältet 'query' saknar text",
        ),
        (
            {"cases": [eval_record(query="å" * 4097)]},
            ValueError,
            "cases[0] (network-zones): fältet 'query' är längre än 8192 byte",
        ),
        (
            {"cases": [eval_record(document_id="")]},
            ValueError,
            "cases[0] (network-zones): fältet 'document_id' saknas",
        ),
        (
            {"cases": [eval_record(document_id=12)]},
            TypeError,
            "cases[0] (network-zones): fältet 'document_id' måste vara en sträng",
        ),
        (
            {"cases": [eval_record(document_position=None)]},
            ValueError,
            "cases[0] (network-zones): fältet 'document_position' saknas",
        ),
        (
            {"cases": [eval_record(document_position="1")]},
            TypeError,
            (
                "cases[0] (network-zones): "
                "fältet 'document_position' måste vara ett heltal"
            ),
        ),
        (
            {"cases": [eval_record(document_position=True)]},
            TypeError,
            (
                "cases[0] (network-zones): "
                "fältet 'document_position' måste vara ett heltal"
            ),
        ),
        (
            {"cases": [eval_record(), eval_record(document_position=2)]},
            ValueError,
            "cases[1] (network-zones): fältet 'case_id' måste vara unikt",
        ),
        (
            {"cases": [eval_record(document_position=-1)]},
            ValueError,
            "cases[0] (network-zones): det finns inget dokument på position -1",
        ),
        (
            {"cases": [eval_record(document_position=3)]},
            ValueError,
            "cases[0] (network-zones): det finns inget dokument på position 3",
        ),
        (
            {"cases": [eval_record(document_position=10**60)]},
            ValueError,
            (
                "cases[0] (network-zones): "
                f"det finns inget dokument på position 1{'0' * 59}..."
            ),
        ),
        (
            {"cases": [eval_record(document_position=0)]},
            ValueError,
            (
                "cases[0] (network-zones): "
                "dokumentet på position 0 är DOC-001, inte DOC-012"
            ),
        ),
    ],
)
def test_rejects_invalid_eval_cases(
    data: object,
    error: type[Exception],
    message: str,
) -> None:
    with pytest.raises(error, match=f"^{re.escape(message)}$"):
        load_eval_cases(data, documents_with_a_shared_id())


def load_a_document(value: str) -> None:
    load_documents({"documents": [record(id=value, text="")]})


def load_a_user(value: str) -> None:
    load_users({"users": [{"username": value, "groups": None}]})


def load_a_user_twice(value: str) -> None:
    load_users({"users": [{"username": value}] * 2})


def load_a_case(value: str) -> None:
    load_eval_cases({"cases": [eval_record(case_id=value, query="")]}, [])


def load_a_case_twice(value: str) -> None:
    cases = [eval_record(case_id=value)] * 2
    load_eval_cases({"cases": cases}, documents_with_a_shared_id())


def load_a_case_for_a_document_with_the_id(value: str) -> None:
    documents = load_documents({"documents": [record(id=value)]})
    load_eval_cases({"cases": [eval_record(document_position=0)]}, documents)


def load_a_case_that_names_the_document(value: str) -> None:
    case = eval_record(document_id=value)
    load_eval_cases({"cases": [case]}, documents_with_a_shared_id())


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("Åsa \\ Öberg", "Åsa \\ Öberg"),
        ("anna\nberg", "anna\\nberg"),
        ("anna\u2028berg\x1b[2J", "anna\\u2028berg\\x1b[2J"),
        ("anna\ud800berg", "anna\\ud800berg"),
        ("å" * 60, "å" * 60),
        ("å" * 61, "å" * 60 + "..."),
        ("rad\n" * 1000, "rad\\n" * 12 + "..."),
    ],
    ids=[
        "ordinary",
        "a-line-break",
        "a-line-separator-and-an-escape-code",
        "not-utf-8",
        "60-characters",
        "61-characters",
        "1000-lines",
    ],
)
@pytest.mark.parametrize(
    ("load", "message"),
    [
        (load_a_document, "documents[0] ({}): fältet 'text' saknas"),
        (
            load_a_user,
            "users[0] ({}): fältet 'groups' måste vara en lista med strängar",
        ),
        (
            load_a_user_twice,
            "users[1] ({}): fältet 'username' är samma som i users[0]",
        ),
        (load_a_case, "cases[0] ({}): fältet 'query' saknas"),
        (load_a_case_twice, "cases[1] ({}): fältet 'case_id' måste vara unikt"),
        (
            load_a_case_for_a_document_with_the_id,
            (
                "cases[0] (network-zones): "
                "dokumentet på position 0 är {}, inte DOC-012"
            ),
        ),
        (
            load_a_case_that_names_the_document,
            (
                "cases[0] (network-zones): "
                "dokumentet på position 1 är DOC-012, inte {}"
            ),
        ),
    ],
    ids=[
        "id",
        "username",
        "username-twice",
        "case-id",
        "case-id-twice",
        "found-id",
        "document-id",
    ],
)
def test_an_error_quotes_a_value_on_one_short_line(
    load: Callable[[str], None], message: str, value: str, shown: str,
) -> None:
    expected = re.escape(message.format(shown))
    with pytest.raises((TypeError, ValueError), match=f"^{expected}$"):
        load(value)
