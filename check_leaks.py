import json
import sys
from pathlib import Path

from chunking import chunk_all
from models import load_documents
from retrieval import search_for_user

DATA_FILE = Path(__file__).parent / "data" / "documents.json"
MARKER_COUNT = 30

# Mänskligt verifierat facit, oberoende av koden. Fångar fel som finns både i
# expected_markers och i chunk-flödet, eftersom de då ändå stämmer överens.
# "exact": precis dessa markörer. "includes"/"excludes": måste/får inte finnas.
VERIFIED = {
    "ny.anstalld": {"exact": {
        "NV-01", "NV-03", "NV-04", "NV-08", "NV-09", "NV-11", "NV-13",
        "NV-15", "NV-18", "NV-21", "NV-22", "NV-25", "NV-30",
    }},
    "revisor.extern": {"exact": {"NV-07", "NV-10"}},
    "lina.ost": {"includes": {"NV-29"}, "excludes": {"NV-12"}},
    "johan.ny": {"includes": {"NV-12", "NV-29"}},
}


def found_markers(chunks, user_groups):
    """Markörer som användaren faktiskt hittar via samma sökflöde som CLI:t."""
    hits = search_for_user(chunks, user_groups, "NV-")
    found = set()
    for chunk in hits:
        for n in range(1, MARKER_COUNT + 1):
            marker = f"NV-{n:02d}"
            if marker in chunk.text:
                found.add(marker)
    return found


def expected_markers(documents, user_groups):
    """Markörer som användaren borde hitta, räknat direkt från dokumenten."""
    groups = set(user_groups)
    expected = set()
    for position, doc in enumerate(documents):
        if groups & set(doc.allowed_groups):
            expected.add(f"NV-{position + 1:02d}")
    return expected


def verified_errors(username, found):
    """Jämför det faktiskt hittade mot det hårdkodade facit."""
    rule = VERIFIED.get(username)
    if rule is None:
        return []
    errors = []
    if "exact" in rule:
        extra = sorted(found - rule["exact"])
        absent = sorted(rule["exact"] - found)
        if extra:
            errors.append(f"facit: ser för mycket: {', '.join(extra)}")
        if absent:
            errors.append(f"facit: ser för lite:   {', '.join(absent)}")
    absent = sorted(rule.get("includes", set()) - found)
    if absent:
        errors.append(f"facit: saknar:         {', '.join(absent)}")
    forbidden = sorted(rule.get("excludes", set()) & found)
    if forbidden:
        errors.append(f"facit: får inte se:    {', '.join(forbidden)}")
    return errors


def main():
    with open(DATA_FILE, encoding="utf-8") as file:
        data = json.load(file)
    documents = load_documents(data)
    chunks = chunk_all(documents)

    any_error = False
    for user in data["users"]:
        username = user["username"]
        groups = user.get("groups", [])
        found = found_markers(chunks, groups)
        expected = expected_markers(documents, groups)
        leaked = sorted(found - expected)
        missing = sorted(expected - found)

        facit = verified_errors(username, found)

        if leaked or missing or facit:
            any_error = True
            print(f"FEL {username}")
            if leaked:
                print(f"  ser för mycket: {', '.join(leaked)}")
            if missing:
                print(f"  ser för lite:   {', '.join(missing)}")
            for line in facit:
                print(f"  {line}")
        else:
            print(f"OK  {username} ({len(found)} markörer)")

    unknown = sorted(set(VERIFIED) - {user["username"] for user in data["users"]})
    if unknown:
        any_error = True
        print(f"FEL facit nämner okända användare: {', '.join(unknown)}")

    if any_error:
        sys.exit(1)


if __name__ == "__main__":
    main()
