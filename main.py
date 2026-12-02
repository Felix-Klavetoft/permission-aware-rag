import json
import sys
from datetime import date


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

print(data["company"])

documents = data["documents"]
print(f"Antal dokument: {len(documents)}")

def count_by(documents, field):
    counts = {}
    for doc in documents:
        value = doc.get(field, "saknas")
        if value is None:
            value = "saknas"
        counts[value] = counts.get(value, 0) + 1
    return counts


print("Per klassning:")
for name, count in count_by(documents, "classification").items():
    print(f"  {name}: {count}")

print("Per avdelning:")
for name, count in count_by(documents, "department").items():
    print(f"  {name}: {count}")


def find_shared_with(documents, classifications, group):
    result = []
    for doc in documents:
        classification = doc.get("classification")
        groups = doc.get("allowed_groups", [])
        if classification in classifications and group in groups:
            result.append(doc.get("id"))
    return result


print("Överdelning (Confidential/Restricted delade med alla-anstallda):")
for doc_id in find_shared_with(documents, ("Confidential", "Restricted"), "alla-anstallda"):
    print(f"  {doc_id}")
print("Överdelning (Restricted delade med extern-revisor):")
for doc_id in find_shared_with(documents, ("Restricted",), "extern-revisor"):
    print(f"  {doc_id}")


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

allowed_classifications = data["classifications"]

missing, unknown = find_classification_issues(documents, allowed_classifications)
print("Klassning saknas:")
for doc_id in missing:
    print(f"  {doc_id}")

print("Okänd klassning:")
for doc_id in unknown:
    print(f"  {doc_id}")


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

known_groups = data["groups"]

print("Tom behörighetslista:")
for doc_id in find_empty_groups(documents):
    print(f"  {doc_id}")

print("Okänd grupp:")
for doc_id, group in find_unknown_groups(documents, known_groups):
    print(f"  {doc_id}: {group}")


def find_duplicate_ids(documents):
    counts = count_by(documents, "id")
    result = []

    for doc_id, count in counts.items():
        if count > 1:
            result.append(doc_id)

    return result

duplicates = find_duplicate_ids(documents)

print("Dubblerat ID:")
for doc_id in duplicates:
    print(f"  {doc_id}")


def find_invalid_dates(documents):
    result = []
    for doc in documents:
        value = doc.get("last_modified")
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError):
            result.append((doc.get("id"), value))
    return result

invalid_dates = find_invalid_dates(documents)

print("Datum finns inte:")
for doc_id, date_value in invalid_dates:
    print(f"  {doc_id}: ({date_value})")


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

if len(sys.argv) >= 3:
    username = sys.argv[2]
    user = find_user(data["users"], username)

    if user is None:
        print(f"Okänd användare: {username}", file=sys.stderr)
        sys.exit(1)

    visible = visible_documents(documents, user["groups"])

    if len(sys.argv) >= 4:
        query = sys.argv[3]
        results = search_titles(visible, query)
    else:
        results = visible

    if not results:
        print("Inga träffar.")
    else:
        for doc in results:
            print(doc.get("id"))