from typing import Any

import pytest

from permission_aware_rag.models import Document, load_documents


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


def test_builds_documents_in_order() -> None:
    documents = load_documents(
        {"documents": [record(), record(id="DOC-002", allowed_groups=["it", "hr"])]},
    )

    assert documents == [
        Document(
            id="DOC-001",
            title="Lönelista",
            department="HR",
            classification="Restricted",
            owner="anna.berg",
            allowed_groups=["hr"],
            last_modified="2026-01-02",
            size_kb=12,
            text="NV-01 text",
        ),
        Document(
            id="DOC-002",
            title="Lönelista",
            department="HR",
            classification="Restricted",
            owner="anna.berg",
            allowed_groups=["it", "hr"],
            last_modified="2026-01-02",
            size_kb=12,
            text="NV-01 text",
        ),
    ]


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
