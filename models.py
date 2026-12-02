from dataclasses import dataclass
from typing import Optional


@dataclass
class Document:
    id: str
    title: str
    department: str
    classification: Optional[str]
    owner: str
    allowed_groups: list[str]
    last_modified: str
    size_kb: int
    text: str


def load_documents(data):
    result = []
    for record in data["documents"]:
        result.append(
            Document(
                id=record.get("id"),
                title=record.get("title"),
                department=record.get("department"),
                classification=record.get("classification"),
                owner=record.get("owner"),
                allowed_groups=record.get("allowed_groups", []),
                last_modified=record.get("last_modified"),
                size_kb=record.get("size_kb"),
                text=record.get("text"),
            )
        )
    return result
