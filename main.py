import json
import sys
from datetime import date
from pathlib import Path

from models import load_documents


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

                                           
if len(sys.argv) < 2:
    print("Användning: uv run main.py <sökväg till json-fil>", file=sys.stderr)   
    sys.exit(1)

file_path = sys.argv[1]
data = load_json_file(file_path)

if data is None:
    sys.exit(1)

documents = data["documents"]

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
    lines.append("## Synliga dokument per användare")
    for user in data["users"]:
        visible_count = len(visible_documents(documents, user.get("groups", [])))
        lines.append(f"- {user['username']}: {visible_count}")

    return lines


if len(sys.argv) >= 3:
    username = sys.argv[2]
    user = find_user(data["users"], username)

    if user is None:
        print(f"Okänd användare: {username}", file=sys.stderr)
        sys.exit(1)

    visible = visible_documents(documents, user["groups"])
    if len(sys.argv) >= 4:
        results = search_titles(visible, sys.argv[3])
    else:
        results = visible

    if not results:
        print("Inga träffar.")
    else:
        for doc in results:
            print(doc.get("id"))
else:
    lines = build_report(data)
    text = "\n".join(lines)
    print(text)

    Path("reports").mkdir(exist_ok=True)
    with open("reports/report.md", "w", encoding="utf-8") as file:
        file.write(text)

