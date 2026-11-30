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

counts = {}
for doc in documents:
    classification = doc.get("classification", "saknas")
    if classification in counts:
        counts[classification] += 1
    else:
        counts[classification] = 1

for classification, count in counts.items():
    print(f"{classification}: {count}")
        