# Decisions

The design choices behind permission-aware-rag. Each section says what was chosen, why, and what was rejected. The program prints Swedish, so its messages are quoted in Swedish.

## Access

### The access filter runs before the search

**Chosen:** `visible_chunks` in `retrieval.py` keeps the chunks that share a group with the user. Text search and vector search both start with it, so a hidden chunk is never searched or ranked.

**Rejected:** ranking first and filtering afterwards, because that gives too few hits. In a test, `revisor.extern` asked for the 10 best hits for "Kvartalsrapport Q3 2026" and got 6, which is every chunk that user may see. With the filter last, hidden chunks took 7 of the 10 places, and 3 hits were left. The result would then depend on documents that the user may not see.

### A document without allowed groups is closed

**Chosen:** a document whose `allowed_groups` is missing or empty is visible to nobody. The report lists it under "Tom behörighetslista".

**Why:** a missing list says nothing about who may read the document, so opening it to everyone was rejected.

### A chunk ID holds the document's position

**Chosen:** a chunk ID is `{document ID}-p{position}-c{index}`, such as `DOC-012-p11-c0`. Both numbers count from 0. A chunk is at most 600 characters, and the next one repeats its last 100.

**Why:** document IDs are not unique in the data. DOC-012 is there twice, at positions 11 and 28, with different access lists. Without the position, a lookup could return the text and the access list of the wrong document. The cost is that the IDs change when the order in the file changes, and that gaps show where documents are hidden.

**Rejected:** renaming or skipping the duplicate, because that hides a fault that the report must show.

## Documents and report

### Faulty documents are reported, not repaired

**Chosen:** the report reads the raw JSON, so it can also describe documents that the search refuses. A missing classification is counted as `saknas` ("missing"), apart from an unknown one. The groups get the same check as in a search, so the report stops when `groups` or `allowed_groups` is not a list of strings.

**Why the groups are stricter:** the report counts who may see what, and the string `"hr"` would be read as the groups `h` and `r`.

**Rejected:** skipping faulty documents, because the report exists to show them.

### Restricted documents belong to their department

**Chosen:** the report flags a Restricted document that is shared with any group other than its department's own group and `ledning` (management). A table in `report.py` maps each department to its group.

**Why:** management may read the Restricted documents of every department. One of the two DOC-012 is also shared with `salj` (sales), and this rule finds it.

**Rejected:** making the group name from the department name in lower case, because `Sälj` does not become `salj`.

### A faulty record stops a search

**Chosen:** `load_documents` and `load_users` check every record. A missing field or a wrong type stops the command with the position of the record and, if it is valid, its ID. Two users with the same username stop it too. They also stop the report when the usernames are strings, but two equal numbers do not.

**Why:** the search relies on the ID and the access list. Two documents without an ID could not be told apart. With two users of the same name, the answer would depend on their order in the file.

**Rejected:** skipping the record, and using `saknas` as its ID.

## Search

### OpenAI makes the vectors

**Chosen:** `text-embedding-3-small`, which gives vectors of 1,536 numbers.

**Why:** it takes up to 8,192 tokens, far more than a chunk of 600 characters. Making the 90 vectors costs a fraction of a cent. The same model is available in Azure OpenAI, so the saved vectors can be kept if the provider changes. The drawback is a second provider next to Anthropic, with its own key and bill.

### Plain Python compares the vectors

**Chosen:** `cosine_similarity` uses the standard library.

**Why:** a question is compared with at most 90 vectors, which takes a few milliseconds.

**Rejected:** numpy and a vector database, because 90 vectors are too few to need them. In a database, the access filter must be a condition in the same query, so that it still runs before the ranking.

### Only `embed` sends documents to OpenAI

**Chosen:** `semantic`, `ask`, `eval` and `check_leaks.py` only read the saved vectors. If a vector for a visible chunk is missing, they stop with `Kör embed först` before any request.

**Rejected:** letting a search fill the cache. The first question from `revisor.extern`, who may see 6 of the 90 chunks, would then send the text of all 90 to OpenAI.

### The cache is sensitive

**Chosen:** the vectors are saved in `.cache/embeddings.json` in the repository, whatever folder the program is started from. Git ignores the folder. The key of a vector is a SHA-256 hash of the model name and the text.

**Why:** a vector can give away parts of its text, and the file has vectors of every document and no access lists. The model name in the key keeps vectors from different models apart.

### Questions are not saved

**Chosen:** a question is sent to OpenAI each time and never written to disk.

**Why:** a question is the user's own text. It can be about sick leave or salary, and no access list would protect it in the cache.

### `ask` uses at most 3 chunks above 0.50

**Chosen:** `ask` sends at most 3 chunks to Claude, each with a similarity greater than 0.50. If there is none, it prints `Inget underlag för frågan` and does not call Claude. `semantic` has no limit for the similarity.

**Why:** this pair is the best of the 15 pairs in `reports/eval.md`. The search finds the document in 0.864 of the cases where the user may see it, and finds nothing in 0.897 of the cases where the user may not. The sum is 1.761. With 5 chunks the sum is the same, so the smaller number was chosen. At 0.55 the second share is 1.000, but the first falls to 0.689.

The pair was chosen on the questions that it is measured on, so other documents need a new measurement.

### The questions do not copy the documents

**Chosen:** `data/eval.json` has one question for each of the 30 documents. No question contains a title, or three words in a row from a document. Each question names its document by ID and position, and the program stops if they do not match.

**Why:** people do not ask with the heading of a document, so titles would give too good a result. The position is needed because DOC-012 is there twice.

**Rejected:** a limit of two words in a row, because it would refuse 17 of the 30 questions.

## Answers

### `ask` prints only checked quotes

**Chosen:** Claude returns a list of quotes, each with the ID of its chunk. `ask` prints them only if the whole answer passes this check:

- Claude finished the answer.
- The answer is JSON in the right format, with no extra or repeated fields.
- The list is not empty.
- Every chunk ID belongs to a chunk that was sent.
- Every quote has text and is found, character for character, in the chunk it names.

**Why:** every quote can be traced to a chunk that the user may see. A rejected answer gives one fixed message and exit code 2, and none of its text is shown. The check does not show that a quote answers the question.

**Rejected:** one function that returns either an answer or nothing. `eval` and `check_leaks.py` need to tell a rejected answer from a question without support.

### Claude gets text and chunk IDs, nothing else

**Chosen:** the question and each chunk are sent as separate JSON objects. A chunk has only its ID and its text. The format of the answer is sent as a JSON schema, made from the same class that reads the answer.

**Why:** in JSON, text inside a chunk cannot look like the start of another chunk. Without the schema, Claude can wrap a good answer in other text, and the check would reject it.

### The model is Claude Haiku 5.5

**Chosen:** `claude-haiku-5-5`, with at most 4,096 tokens for an answer.

**Why:** it was the cheapest model in Anthropic's price list on 2026-12-22, and the task is to copy quotes from three short texts. The token limit is an estimate, and an answer that is cut off is rejected.

### Each API has its own client

**Chosen:** `embeddings.py` and `llm.py` call the APIs with httpx. Both try at most three times and wait 1 and then 2 seconds between the attempts. They retry network errors, status 429 and status 500 or higher. A spend limit or an empty account is not retried.

The client for Claude also follows the headers `x-should-retry` and `retry-after`. It reads the status before the body, because a broken body must not hide a status that forbids a new attempt. It unpacks gzip itself, because httpx gives no error for a gzip body that is cut short.

The client for OpenAI checks that each text got exactly one vector. Otherwise a vector could be saved under the wrong text.

**Rejected:** one shared client. The two APIs have different codes for spend limits and different rules for retries.

### Keys stay out of the output and the log

**Chosen:** three rules keep the keys secret:

- A key with anything but visible ASCII characters is refused before the request. Otherwise httpcore can write the whole key in its debug log.
- An error shows the status and fixed text, never the body. OpenAI's error code is shown only if it looks like one, such as `invalid_api_key`. Any other code becomes `dold` ("hidden").
- A filter in `__init__.py` drops every log record from httpx and httpcore about the answer. Records about the request pass.

**Why:** OpenAI repeats a wrong key in its error message, and a server can repeat it in the status line or a header. When httpx cannot use a proxy setting, only the name of the error is shown, because the address can hold a password.

**Rejected:** replacing the key in the text, because a part of the key would not be found. Raising the log level was also rejected, because anyone who turns the log on would get the key back.

## Checks

### The leak check has its own answer key

**Chosen:** `check_leaks.py` works out what each user may see from the documents, and compares that with what the search returns. It does this for the text search and for all 30 questions in the vector search. For four users, there is also a handwritten list of what they must or must not see.

**Why:** if the answer key came from `visible_chunks`, a fault there would be on both sides, and the check would pass. The handwritten lists catch a fault that the search and the answer key share. With the filter turned off, the text search shows 17 hidden documents to `ny.anstalld` and 28 to `revisor.extern`, and the check fails.

Each document has a marker, `NV-01` to `NV-30`, and the check fails if one is missing. No user may see DOC-019 and DOC-027, so nothing else would show that their markers are gone.

The check cannot tell whether an access list is right. That is the report's task.

**Rejected:** a handwritten list for every user, because each one must be updated when the data changes.

### The leak check can also test Claude's answers

**Chosen:** `check_leaks.py --answers --live` asks Claude about documents that the user may not see. A marker or a chunk ID of a hidden document in the answer is a leak, also when `ask` would reject the answer. Both options are needed, because the calls cost money.

**Why:** the limit of 0.50 stops most of these questions before they reach Claude. One question per user is therefore asked again without the limit, so that Claude always gets the most similar visible chunk. An empty list passes, because it is the right answer when the chunk is about something else.

On 2026-12-23, 96 of the 107 questions were stopped, 11 reached Claude, and 7 more were asked without the limit. There was no leak. 17 of the 18 answers were empty lists, so the run says little about answers with quotes.

The check reads answers, not requests. [`tests/test_ask_command.py`](../tests/test_ask_command.py) checks what is sent to Claude.

### `eval --answers` measures the answers

**Chosen:** the 30 questions are asked as each of the 7 users, through the same code as `ask`. That gives 103 cases where the user may see the document and 107 where the user may not. The run on 2026-12-23 made 100 calls to Claude:

| Result | The user may see the document | The user may not |
| --- | ---: | ---: |
| Accepted, quotes the document | 85 | 0 |
| Accepted, quotes only other documents | 2 | 1 |
| Rejected, empty list | 0 | 10 |
| Rejected, a quote failed the check | 2 | 0 |
| No support, Claude not called | 14 | 96 |
| Total | 103 | 107 |

**Why:** the counts give the shares in `reports/eval.md`: 87 of 103 accepted (0.845), 85 of 103 with a quote from the document (0.825), and 96 of 107 without support (0.897). One case changes a share by about 0.01. An empty list counts as rejected, also when it is the right answer.

Of the 30 documents, 13 are open to `alla-anstallda` (all employees). Six of the seven users are in that group, all but the external auditor, so these documents make up 78 of the 103 cases.

## The program

### The package has layers

**Chosen:** two contracts in `pyproject.toml` say which modules may import which, and import-linter checks them.

**Why:** `evaluation.py` works out who may see a document by itself. It is beside `retrieval.py` in the layers, and modules in the same layer may not import each other. A fault in the search therefore cannot end up in the measurement of the search. The same holds for the report.

**Rejected:** placing the measurement above the search, because it could then use the search as its answer key.

### Wrong input stops before a paid call

**Chosen:** a command checks the question, the keys, the documents and the cache before its first request. Wrong input gives one short line and exit code 1. `embed` and `eval` also check that they can save their result. When the user may see no chunk, `semantic` and `ask` answer without a request.

A question may have at most 8,192 bytes. The model takes 8,192 tokens, and a token is at least one byte, so such a question always fits. `eval` and `check_leaks.py` accept only whole option names, so that a shortened one cannot start a run that costs money.

**Why:** a later error can come after paid calls whose result is lost.

**Rejected:** counting tokens, because it needs one more dependency.

### A save replaces the whole file

**Chosen:** the cache and the reports are written to a new file, which then replaces the old one in one step. The reports are always saved in `reports/` in the repository. `eval` replaces only its own section in `reports/eval.md` and leaves the rest as it is.

**Why:** an interrupted run leaves the old file whole, and two runs at the same time do not write to the same unfinished file. The check before the paid calls makes and removes a file in the same way as the real save. It cannot see that a disk will be full later. `embed` then keeps the vectors that it has already saved.

One gap remains in `eval`. If another run saves in the moment between the last read and the replacement, its section is lost.

**Rejected:** a file lock for that gap, because it works differently on Windows and Unix.

### One module prints

**Chosen:** only `console.py` writes to stdout and stderr. `write_line` writes a line break in a value as an escape, such as `\n`.

**Why:** a document ID or a username with a line break could otherwise look like a line of its own in the leak check. `test_only_console_writes_to_stdout_and_stderr` looks for every other way to print, because the Ruff rule against `print` misses some of them.
