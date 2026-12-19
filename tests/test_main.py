from typing import cast

from main import find_restricted_department_issues
lazy from main import RawDocument


def test_restricted_groups_are_matched_by_membership() -> None:
    not_a_number = float("nan")
    documents: list[RawDocument] = [
        {
            "id": "DOC-1",
            "classification": "Restricted",
            "department": "X",
            "allowed_groups": [not_a_number, "ledning", "hr"],
        },
    ]
    groups = cast("dict[str, str]", {"X": not_a_number})

    issues = find_restricted_department_issues(documents, groups)

    assert issues == [("DOC-1", "X", "hr")]
