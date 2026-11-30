import json
import sys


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
        if value is not None:
            counts[value] = counts.get(value, 0) + 1
    return counts
count_by(documents, "classification")
count_by(documents, "department")

print("Per klassning:")
for name, count in count_by(documents, "classification").items():
    print(f"  {name}: {count}")

print("Per avdelning:")
for name, count in count_by(documents, "department").items():
    print(f"  {name}: {count}")