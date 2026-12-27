# permission-aware-rag

permission-aware-rag answers questions from a set of documents, and uses only the documents that the person asking may see. It is a command-line program in Python. An answer is a list of verbatim quotes, each with the ID of the text it comes from.

RAG stands for retrieval-augmented generation. The program first searches the documents, and then a language model answers from what the search found. Here the search uses OpenAI, and the model is Claude from Anthropic.

The documents, the users, and their groups are in one JSON file. The repository comes with sample data, 30 documents and 7 users at a fictional logistics company, in Swedish. You can also [use your own documents](#use-your-own-documents).

Know this before you use it:

- **There is no sign-in.** You choose who asks with `--user`, so anyone who can run the program can choose any user. The program does not protect documents from somebody who can run it or read its files.
- **Nothing checks that the access lists are right.** The program follows the lists in the file.
- **The documents and the questions go to OpenAI.** A question and the chunks that match it also go to Anthropic. The report and the text search send nothing.
- **The program's output is in Swedish.** This page translates what you need.

Here is the same text search in the sample data as two users:

```console
$ uv run python main.py data/documents.json search --user per.vall --query budget
DOC-006-p5-c0
DOC-006-p5-c1
DOC-006-p5-c2
DOC-017-p16-c1
4 träffar
$ uv run python main.py data/documents.json search --user ny.anstalld --query budget
0 träffar
```

`träffar` means hits. `per.vall` is in the management group and may see the budget draft and the board minutes. `ny.anstalld` is a new employee and may see neither.

## How a question is answered

1. The program splits each document into chunks of at most 600 characters. Each chunk keeps its document's list of allowed groups.
2. It drops every chunk that shares no group with the user.
3. It sends the question to OpenAI and gets a vector back, a list of numbers that stands for the meaning of the text. It compares that vector with the vectors of the chunks that are left, and keeps at most 3 with a similarity above 0.50.
4. If no chunk is left, it prints `Inget underlag för frågan` ("No support for the question") and does not call Claude.
5. Otherwise it sends the question and those chunks to Claude, which picks quotes that answer the question.
6. It checks that each quote is verbatim in the chunk that Claude names. If one check fails, it rejects the whole answer.

## Why access is checked before the search

- **Claude never gets text from a document that the user may not see.** The program does not have to trust a prompt to keep the text secret. [`tests/test_ask_command.py`](tests/test_ask_command.py) reads the requests that would go to Claude and compares them with the access lists.
- **Hidden documents do not take the place of visible ones.** If the filter ran last, hidden chunks would fill places among the best hits and then be removed. The number of hits would depend on documents that the user may not see. In a test, the external auditor asked for the 10 best hits for "Kvartalsrapport Q3 2026" ("Quarterly report Q3 2026"). With the filter first, the auditor got 6 hits, which is every chunk they may see. With the filter last, hidden chunks took 7 of the 10 places, and 3 hits were left.
- **A document without allowed groups is closed.** No user can find DOC-019, which has an empty list.

The filter is `visible_chunks` in [`retrieval.py`](src/permission_aware_rag/retrieval.py). Text search and vector search both start with it.

## What a user can tell about hidden documents

`search`, `semantic`, and `ask` do not print the title or the text of a hidden document. A user can still tell that hidden documents exist:

- **The IDs have gaps.** The numbers in `DOC-001` and `DOC-003`, and the `p` part of a chunk ID, skip the hidden documents. `search --user ny.anstalld --query NV-` gives 13 hits, and the highest position is 29. Positions count from 0, so 17 of those 30 documents are hidden.
- **An error can name a hidden document.** If a document in the data file is malformed, the command stops with its position and, if the ID is valid, its ID, also when the user may not see it. The message is meant for the administrator, the person who looks after the data file.

## Install

You need git and [uv](https://docs.astral.sh/uv/). uv downloads Python 3.15 if you do not have it.

```bash
git clone https://github.com/Felix-Klavetoft/permission-aware-rag.git
cd permission-aware-rag
uv sync --locked
```

The report and `search` work without an API key. For the other commands, make a file for your keys:

```bash
cp .env.example .env
```

Then write your own `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` in `.env`. Git ignores that file. Both APIs charge your account.

## Commands

Run every command from the root of the repository. `search`, `semantic`, and `ask` act as the user you name. The other commands are for the administrator, and are not limited to what one user may see. The questions that `eval` asks are written for the sample data, and `check_leaks.py` works only with that data.

In the table, `search`, `embed`, `semantic`, `ask`, and `eval` stand for `uv run python main.py data/documents.json` followed by that word. The sections below have the full commands.

| Command | What it does | Calls |
| --- | --- | --- |
| no word | reports faults in the documents and their access lists | nothing |
| `search` | finds a text in the chunks that a user may see | nothing |
| `embed` | makes a vector of every chunk, for the commands below | OpenAI |
| `semantic` | ranks the chunks that a user may see by similarity to a question | OpenAI |
| `ask` | answers a question with checked quotes | OpenAI, Claude |
| `eval` | measures the search | OpenAI |
| `eval --answers` | measures the answers | OpenAI, Claude |
| `check_leaks.py` | checks that no user finds a hidden document | OpenAI |
| `check_leaks.py --answers --live` | also checks Claude's answers | OpenAI, Claude |

These are the users in the sample data, `data/documents.json`:

| User | Groups | Documents they may see |
| --- | --- | ---: |
| `anna.berg` | all employees, HR | 16 |
| `erik.sand` | all employees, finance | 16 |
| `johan.ny` | all employees, IT | 17 |
| `per.vall` | all employees, management | 22 |
| `lina.ost` | all employees, sales | 17 |
| `ny.anstalld` | all employees | 13 |
| `revisor.extern` | external auditor | 2 |

### Report faults in the documents

```bash
uv run python main.py data/documents.json
```

The report lists documents that are shared too widely, classifications that are missing or unknown, access lists that are empty or name an unknown group, duplicate IDs, and invalid dates. It does not list unknown groups that a user has. It stops with an error if a list of groups is not a list of strings, or if two users have the same string as username. Two equal numbers do not stop it. It also counts the documents that each user may see. The program prints it and saves it in [`reports/report.md`](reports/report.md). The report is in Swedish. The sample data has such faults on purpose.

The report is for the administrator. It also names documents that no user may see, such as DOC-019 and DOC-027.

### Search for a text

```bash
uv run python main.py data/documents.json search --user per.vall --query budget
```

The output is one chunk ID per line and then the number of hits. In `DOC-006-p5-c0`, `p5` is the document's position in the file and `c0` is the chunk's position in the document. Both count from 0. An empty `--query` matches every chunk that the user may see, but `semantic` and `ask` refuse an empty question.

### Make the vectors

`embed` sends the text of every document to OpenAI, also the ones that no user may see. Do not run it on documents that OpenAI must not get.

```bash
uv run python main.py data/documents.json embed
```

Run it once before the commands below. Without it, they stop with `Kör embed först` ("Run embed first"). It saves the vectors, 90 for the sample data, in `.cache/embeddings.json`, and a second run on the same documents sends nothing. It saves after each batch of 32 chunks, so a run that fails halfway keeps what it has. Git ignores `.cache/`. Do not share the file, because it holds vectors of every document and no access lists.

### Rank by similarity

```bash
uv run python main.py data/documents.json semantic --user per.vall --query "Vad räknar bolaget med att lägga på bränsle nästa år?" --top-k 3
```

The question means "What does the company expect to spend on fuel next year?" Each line has the similarity, the chunk ID, and the start of the chunk. The last line is the number of hits. `--top-k` is the highest number of hits, and the default is 5. `semantic` does not use the limit of 0.50.

### Ask a question

```bash
uv run python main.py data/documents.json ask --user lina.ost --query "När måste jag säga till om vilka veckor jag vill vara ledig i sommar?"
```

The question means "When do I have to say which weeks I want off this summer?" An answer has this form, with one or more quotes:

```text
<quote> [<chunk ID>]
Tokens: <number> in, <number> ut
```

Ask the same question as `--user revisor.extern`, who may not see the document about holidays, and the output is `Inget underlag för frågan`.

If the output is `Svaret från modellen avvisades` ("The answer from the model was rejected") and a list of possible reasons, Claude's answer did not pass the check. That also happens when the chunks are similar to the question but Claude finds no quote that answers it.

`ask` exits with 0 for an answer and for `Inget underlag för frågan`. It exits with 2 for a rejected answer and for a missing or unknown argument, and with 1 for other errors, such as an unknown user or a missing key.

### Measure the search and the answers

```bash
uv run python main.py data/documents.json eval
uv run python main.py data/documents.json eval --answers
```

Both ask the 30 questions in [`data/eval.json`](data/eval.json) as each of the 7 users. Each replaces its own section in [`reports/eval.md`](reports/eval.md), which is in Swedish. The run of `eval --answers` that is saved there called Claude 100 times.

### Check for leaks

```bash
uv run python check_leaks.py
uv run python check_leaks.py --answers --live
```

The first command compares what each user finds with the access lists, and prints one line per user, `OK` or `FEL` ("fault").

The second does the same first. If all is well, it asks Claude about documents that the user may not see, and prints one more line per user. It asks in two ways:

- It asks every such question the way `ask` does. On 2026-12-23 that gave 11 calls to Claude, because the limit of 0.50 stopped the other 96 questions.
- It asks one question per user without the limit, so that Claude always gets the most similar chunk that the user may see. That gave 7 more calls.

A leak is a chunk ID or a marker of a hidden document in Claude's answer. Each document in the sample data has its own marker, `NV-01` to `NV-30`.

Both commands exit with 0 only when every check passes.

`check_leaks.py` tests the functions in the package and does not run `main.py`. It does not notice a fault in `main.py` itself. The first command also does not notice a filter that runs after the ranking, which gives fewer hits but no hidden text. [`tests/test_retrieval.py`](tests/test_retrieval.py), [`tests/test_ask_command.py`](tests/test_ask_command.py), and [`tests/test_cli.py`](tests/test_cli.py) test for those faults.

### Run the commands without API keys

Two scripts stand in for the APIs, so you can try `embed`, `semantic`, `ask`, `eval`, and `check_leaks.py` without keys and without cost. Start the command through them, in a separate bash shell. The stubs need all three variables:

```bash
export OPENAI_API_KEY=made-up ANTHROPIC_API_KEY=made-up REQUESTS_FILE=/tmp/requests.txt
uv run python scripts/openai_stub.py main.py data/documents.json embed
uv run python scripts/openai_stub.py scripts/anthropic_stub.py main.py data/documents.json ask --user per.vall --query budget
```

The vectors come from a hash of the text, so they rank the chunks at random, and the output can differ from the examples above. The stub for Claude quotes the first line with text in each chunk, and skips a chunk without any. `REQUESTS_FILE` gets one line per request that would have been sent. `eval` replaces the measurements in `reports/eval.md`. If you had no changes of your own in that file, restore it with `git restore reports/eval.md`.

The made-up vectors are saved in the same `.cache/embeddings.json` as real ones. Run `embed` again when you change between the stubs and the real API.

## Use your own documents

The data file is the first argument of `main.py`, so the report, `search`, `embed`, `semantic`, and `ask` also work on a file of your own. `eval` and `check_leaks.py` work only with the sample data.

Make a folder for the file with `mkdir -p scratch`. Git ignores `scratch/`, so your documents are not committed. This is a whole file, `scratch/documents.json`, with two users and two documents:

```json
{
  "company": "Harbour Bikes",
  "groups": ["staff", "managers"],
  "classifications": ["Internal", "Confidential"],
  "users": [
    {"username": "sam", "groups": ["staff"]},
    {"username": "kim", "groups": ["staff", "managers"]}
  ],
  "documents": [
    {
      "id": "HB-1",
      "title": "Opening hours",
      "department": "Shop",
      "classification": "Internal",
      "owner": "kim",
      "allowed_groups": ["staff"],
      "last_modified": "2026-11-02",
      "size_kb": 1,
      "text": "The shop is open from 9 to 18 on weekdays and from 10 to 15 on Saturdays."
    },
    {
      "id": "HB-2",
      "title": "Budget 2027",
      "department": "Finance",
      "classification": "Confidential",
      "owner": "kim",
      "allowed_groups": ["managers"],
      "last_modified": "2026-12-01",
      "size_kb": 1,
      "text": "The budget for 2027 has room for one more mechanic from March."
    }
  ]
}
```

| Field | What to write |
| --- | --- |
| `company` | a name for the top of the report |
| `groups`, `classifications` | the names that you use. The report lists documents with any other name |
| `users` | a unique `username` and a list of `groups` for each user |
| `allowed_groups` | the groups that may see the document. A user needs one of them. If the list is empty or missing, nobody sees the document |
| `id`, `title`, `department`, `owner`, `text` | text that is not empty. Only `text` is searched |
| `size_kb` | a whole number |
| `classification`, `last_modified` | can be missing, and the report then says so. The date has the form `2026-12-01` |

Run the report first. It shows faults in the file and how many documents each user may see:

```bash
uv run python main.py scratch/documents.json
```

Then search as each user:

```console
$ uv run python main.py scratch/documents.json search --user sam --query budget
0 träffar
$ uv run python main.py scratch/documents.json search --user kim --query budget
HB-2-p1-c0
1 träff
```

These commands need API keys. You can also try them [without keys](#run-the-commands-without-api-keys), with your file in place of `data/documents.json`:

```bash
uv run python main.py scratch/documents.json embed
uv run python main.py scratch/documents.json semantic --user kim --query "What does the budget have room for?"
uv run python main.py scratch/documents.json ask --user kim --query "What does the budget have room for?"
```

Keep this in mind with your own documents:

- **They leave your computer.** `embed` sends the text of every document to OpenAI, and `ask` sends the chunks that it finds to Anthropic.
- **Three rules in the report use names from the sample data.** The rules about documents that are shared too widely look for the groups `alla-anstallda`, `extern-revisor`, and `ledning`, the classifications `Confidential` and `Restricted`, and the Swedish department names. With other group names, the first two rules find nothing, and the third one lists every group on a `Restricted` document. `Inga` ("None") under those headings does not show that your access lists are right.
- **The limit of 0.50 was chosen for the sample data.** Nobody has measured how well it fits other documents or languages.
- **The report replaces [`reports/report.md`](reports/report.md)**, which Git tracks. Get the old one back with `git restore reports/report.md`.
- **Vectors of documents that you remove stay in `.cache/embeddings.json`.** Delete the file to get rid of them, and run `embed` again.

## Measured results

These are measurements on the sample data.

The 30 questions asked as 7 users give 210 cases. Each question is about one document. In 103 cases the user may see that document, and in 107 they may not. The model for the vectors is `text-embedding-3-small`, and the model for the answers is `claude-haiku-5-5`.

| Case | What was measured | Share |
| --- | --- | ---: |
| The user may see the document | the search finds it, with at most 3 chunks above 0.50 | 0.864 |
| The user may see the document | Claude's answer passes the check of the quotes | 0.845 |
| The user may see the document | the answer passes and quotes that document | 0.825 |
| The user may not see the document | `ask` says `Inget underlag för frågan` | 0.897 |

The shares in the first three rows are of all 103 cases. In 14 of them the search found nothing above 0.50, so Claude was not called. Of Claude's 89 answers, 87 passed the check and 85 also quoted the document.

`check_leaks.py` finds no leak for any of the 7 users. The run with `--answers --live` on 2026-12-23 found none in Claude's 18 answers.

The limit of 0.50 is a trade-off. This is what `eval` gives for at most 3 chunks. The last column is not about leaks. When the user may not see the document, a hit is another document, one that the user may see.

| Similarity above | Finds the document when the user may see it | Finds nothing when the user may not |
| ---: | ---: | ---: |
| 0.40 | 1.000 | 0.196 |
| 0.45 | 1.000 | 0.523 |
| 0.50 | 0.864 | 0.897 |
| 0.55 | 0.689 | 1.000 |
| 0.60 | 0.311 | 1.000 |

### What the results do not show

- **Whether an answer is right.** The check shows that a quote is in the document. Nobody has measured how often the quotes answer the question.
- **How it works on other questions or documents.** The limits of 3 chunks and 0.50 were chosen on the same 30 questions that they are measured on. The documents are short, made up, and in Swedish.
- **How it works for documents that few may see.** 13 of the 30 documents are open to all employees. They make up 78 of the 103 cases where the user may see the document.
- **How much Claude's answers vary.** The answers were measured once. One case changes a share by about 0.01.
- **That Claude never leaks when it quotes.** 17 of the 18 answers in the leak check were empty lists, so the run says little about answers with quotes. The check also misses hidden text without a marker or a chunk ID in an answer that `ask` would reject. `ask` never prints such an answer.
- **The same numbers every time.** The vectors can differ a little each time OpenAI makes them. Of 12 new runs of `eval` on 2026-12-23, 11 gave the same table. One gave 0.514 instead of 0.523 for 0.45, which is one case.

## What it does not do

- **Sign-in.** Anyone who can run the program can choose any user.
- **Check that the access lists are right.** The program follows them, and the report points out the ones that look wrong.
- **Read from another system, such as SharePoint.** The documents are in one JSON file.
- **Show a web page, keep a chat with several turns, or stream answers.**
- **Use a vector database.** The vectors are in one JSON file, and plain Python compares them.
- **Save questions or answers.** A question is the user's own text, and no access list protects it.

[`docs/decisions.md`](docs/decisions.md) has the reasons for the design choices.

## Development

GitHub Actions runs these checks on Linux and Windows:

```bash
uv run ruff check
uv run pyright
uv run lint-imports
uv run pytest
```

`lint-imports` checks the order of the layers in the package. The tests never call OpenAI or Claude, and [`tests/no_network.py`](tests/no_network.py) stops a test that tries to reach another machine. `uvx pre-commit install` adds a hook that looks for secrets and runs Ruff before each commit.

## License

permission-aware-rag has the [MIT license](LICENSE).
