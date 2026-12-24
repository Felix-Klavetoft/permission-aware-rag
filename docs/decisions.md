# Decisions

The design choices behind permission-aware-rag, oldest first. Each entry says what was decided, why, and what was rejected. An entry describes the program on its date. When a later change makes it outdated, a line that starts with "Later" or "Move" says so.

The program prints Swedish, so messages and file contents are quoted in Swedish.

## 2026-11-30: Missing classification

**Decision:** A missing classification counts as `"saknas"`. Both an empty string (`""`) and `None` are treated as a missing value, not as an unknown classification.

**Why:** The faults must show in the report without being confused with classifications that are not in the list of allowed values.

**Alternative:** Skip the document. Rejected, because faulty records would then be hidden.

## 2026-12-01: Restricted documents shared with the external auditor

**Decision:** Rule 2 flags Restricted documents that are shared with `extern-revisor`. DOC-007 is not flagged by rule 2, because it is classified as Confidential, even though it is shared with `extern-revisor`.

**Why:** The rule is limited to Restricted documents, so DOC-007 does not match the classification condition.

**Alternative:** Change the classification condition in rule 2 so that Confidential documents are flagged too. Rejected, to keep the rule limited to Restricted.

## 2026-12-02: Missing fields and counting

**Classification:** A missing `classification` key gets the default value `"saknas"`. `None` and `""` are also treated as missing.

**Access groups:** If `allowed_groups` is missing, `[]` is used, the same value as for an empty access list.

**ID and `count_by`:** `count_by` uses `"saknas"` as the default value when the requested field is missing, `None` or `""`. `find_duplicate_ids` counts the documents without an ID apart from those with the ID `saknas`, and lists `"saknas"` if more than one document has no ID. A single missing ID gets no entry of its own in the report.

**Modified date:** A missing `last_modified` is treated as invalid, because the date parsing fails and the check catches it. The report writes `saknas` for a date that is missing, `null` or an empty string.

## 2026-12-02: Report mode and search mode

**Decision:** Without a username, the report is built, printed and saved in `reports/report.md`. With a username, only the search runs, and the report is neither printed nor saved.

**Why:** The search results must be clear and follow the user's access rights.

**Later:** `search` requires `--query`. At first, a search without a search term showed all documents the user may see.

## 2026-12-02: Restricted documents and department groups

**Rule:** For Restricted documents, the department's own group is the right group (`HR` → `hr`, `Ekonomi` → `ekonomi`, `IT` → `it`, `Ledning` → `ledning`, `Sälj` → `salj`). `ledning` is also an allowed exception for all departments.

**Check:** DOC-002 (HR) allows `hr` and `ledning`, so the exception for management is needed. The copy of DOC-012 (IT) also allows `salj`, which means that `lina.ost` can see it. The group `salj` belongs to Sales, not IT. The new report rule also flags other deviating groups, which the report's other checks may already catch.

**Data quality risk:** The copy of DOC-012 has the same ID as the original but a different access list. The report shows the ID of the duplicate, not two unique records, and therefore cannot tell the two DOC-012 apart. A system that looks up documents by ID alone can also let the copy shadow the original, or the other way around. A duplicated ID and faulty sharing thus make each other worse.

**Scope:** The rule applies only to `Restricted`. The groups are compared through the explicit mapping above, not by normalizing department names with `lower()`.

## 2026-12-02: Validation of chunk parameters

**Decision:** `size` must be greater than 0 and `overlap` must not be negative. `overlap` must also be less than `size`.

**Why:** A size of zero or less gives invalid windows. A negative overlap makes the step larger than the window and leaves out text between chunks. An overlap equal to or larger than the size gives a zero or negative step, which can keep the loop from ever ending.


## 2026-12-02: Missing id in load_documents

**Decision:** `load_documents` raises `ValueError` if a record has no `id` (or has `None` or an empty string) and `TypeError` if a field has the wrong type. The error gives the position of the record, for example `documents[3]`. The same applies to the other required fields (`title`, `department`, `owner`, `size_kb`, `text`). `classification` and `last_modified` may be `None` (an empty string becomes `None`). `allowed_groups` becomes `[]` if it is missing.

**Why:** `Document.id` is typed as `str` and used as `doc_id` in chunks. A `None` there would break the promise of the type, and several documents without an ID could not be told apart.

**Alternative:** Skip the record (hides faults), or use `"saknas"` as the id (several documents would get the same id). Both were rejected. The report in `main.py` still works on raw data and counts missing IDs as `"saknas"`, according to the decision above.

**Move:** since 2026-12-21 the report is in `src/permission_aware_rag/report.py`, see "The report is in the package" below.

## 2026-12-02: Chunk ID

**Decision:** `chunk_id` is built as `{doc.id}-p{position}-c{index}`, for example `DOC-012-p11-c0`. `position` is the document's place in the file (from 0) and `index` is the chunk's place in the document (from 0).

**Why:** Document IDs are not unique in the data: DOC-012 is there twice, at positions 11 and 28, with different access lists. With only `{doc.id}-c{index}`, the chunks from the two documents would get the same ID, and a lookup by chunk ID could return the wrong document's text and access rights. The position makes the ID unique even when the document ID is duplicated.

**Alternative:** Rename the duplicate, or skip it during chunking. Rejected, because the fault would then be hidden. The duplicate is instead flagged in the report under "Dubblerat ID". The position changes if the order in the file changes, so chunk IDs are stable only as long as the file is not reordered.

**Check:** The report checks that all chunk IDs are unique, that no chunk is longer than 600 characters and that the marker `NV-{position+1:02d}` is in one of the chunks for each position.

**Limitation:** The marker check is tied to the test data, where every text contains `MARKÖR NV-xx`. With real documents it would always report that the marker is missing. It is to be moved to `check_leaks.py`. The limit 600 is the constant `CHUNK_SIZE` in `chunking.py` and is used as the default value in `chunk_document` and `find_chunk_issues`, and in the report heading.

**Verified alarm:** With `max_length=599` the check raises an alarm for 60 chunks (30 documents × 2 full chunks of 600 characters; the last chunk is 324–511 characters), which matches the prediction.

**Later:** since 2026-12-22 `check_leaks.py` checks the markers instead of the report, see "The marker check is in the leak check" below.

**Move:** since 2026-12-19 `chunking.py` is in `src/permission_aware_rag/`, see "The layers are in the package and checked by import-linter" below.

## 2026-12-02: Access and search in chunks

**Empty access list:** A chunk with an empty `allowed_groups` is invisible to everyone, because the set intersection with the user's groups is empty. This is a security decision, not a side effect: a document without stated access rights must be closed, not opened. DOC-019 has an empty list and is therefore not visible to anyone, not even to a user with all groups. It is still flagged in the report under "Tom behörighetslista".

**Access before search:** Filtering by access happens before the search, through `search_for_user` in `retrieval.py`. `search_chunks` must never be called directly with all chunks when a user searches. `search_for_user` is the only place the CLI calls. The order is thus built into the code and is not something anyone has to remember.

**The title search is replaced:** The old title search in `main.py` (`search_titles`) is replaced by chunk search in the CLI. The function may stay unused for now.

**Later:** `search_titles` is removed. No code called it.

**Move:** since 2026-12-19 `retrieval.py` is in `src/permission_aware_rag/`, see "The layers are in the package and checked by import-linter" below.

## 2026-12-03: Leak check (check_leaks.py)

**Decision:** `expected_markers` computes the answer key from the documents (`doc.allowed_groups` and the position in the file), not from the chunks. `found_markers` searches for `"NV-"` through `search_for_user`, the same entry point as the CLI.

**Why the documents:** The answer key and the thing under test must have different sources. If the answer key were computed from the chunks, a fault in the chunk flow, for example a chunk that gets the wrong `allowed_groups` or a chunk that is lost, would be on both sides and cancel itself out. The documents are the source the chunks are built from, so they are the independent answer key that chunking, filtering and search must match.

**Hard-coded answer key:** `VERIFIED` contains human-verified expectations for four users. `expected_markers` is also code and can have the same fault as the search flow, for example wrong handling of groups. The two then agree, and the first check sees nothing. The hard-coded answer key does not depend on any code and catches such shared faults.

**Why these four:** They cover the cases where faults do the most harm or show most clearly:
- `ny.anstalld` (only `alla-anstallda`): exact list, NV-01, 03, 04, 08, 09, 11, 13, 15, 18, 21, 22, 25, 30. This is the basic level that all users have.
- `revisor.extern`: exact list, NV-07 and NV-10. This is an external user, where every extra hit is a leak outside the organization.
- `lina.ost`: sees NV-29 but not NV-12. This locks that the two DOC-012 are kept apart: the copy is shared with `salj`, the original is not.
- `johan.ny`: sees both NV-12 and NV-29. IT must see both copies.

An answer key with the whole list for every user was rejected, because each list has to be verified by hand and maintained when the data changes.

**Check:** If the answer key names a user who is not in the data, the result is FEL, so that a misspelled name does not make the check get skipped silently.

**Verified alarm:**
- With `visible_chunks` temporarily changed to return all chunks, 17 markers leaked for `ny.anstalld` (30 − 13) and 28 for `revisor.extern` (30 − 2), which matches the prediction. All users got FEL and the script ended with exit 1.
- When all users were temporarily given the group `it`, both in the search and in `expected_markers`, the first check saw no fault. The answer key raised an alarm for `lina.ost`, `ny.anstalld` and `revisor.extern`.

**Limitation:** The answer key protects only those four users. In the test with the group `it`, `anna.berg`, `erik.sand` and `per.vall` got OK despite the leak. The test also checks that the code follows the access rights in the data, not that the access rights are set correctly. `lina.ost` therefore gets OK although the copy of DOC-012 is shared with `salj` by mistake. That fault is flagged in the report and has to be corrected in the source system.

## 2026-12-03: Embeddings provider

**Decision:** Embeddings are made with OpenAI `text-embedding-3-small` through `POST https://api.openai.com/v1/embeddings`. The key is in `.env` as `OPENAI_API_KEY`.

**Why:**
- **Price:** USD 0.02 per million tokens. Embedding all the test data (30 documents) costs a fraction of one öre.
- **Same model later:** the same model family is available in Azure OpenAI. The dimension is the same there, so stored vectors do not have to be rebuilt if the provider changes.
- **Dimension and length:** each embedding has 1,536 dimensions, and the input may be up to 8,192 tokens. Our chunks are at most 600 characters and far below the limit.

**Drawback:** one more provider to keep track of, with its own key, its own billing and its own error format, besides Anthropic for the LLM calls.

**Protection against costs:** the key is created in a separate OpenAI project where only `text-embedding-3-small` is allowed and the request rate is limited to 100 RPM. A leaked key or a runaway loop therefore cannot use more expensive models. The project also has a hard spend limit ("Enforce a hard limit"). Without that setting OpenAI only sends warnings and stops no calls. The block does not take effect at once, so usage can go somewhat over the limit before the calls are stopped.

**Check:** a test request sent two strings and got status 200, two elements in `data` and 1,536 floats per embedding, which matched the prediction. With an invalid key the response was 401 with `code: invalid_api_key`. The error message repeats the key (`Incorrect API key provided: ...`), so the error body must not be logged as it is.

## 2026-12-04: Embedding client (embeddings.py)

**Retries:** `embed_texts` retries on `httpx.TransportError` (network errors and timeouts, because `TimeoutException` inherits from it), status 429 and status 500 or higher. These errors are temporary: the server is overloaded, down or limiting the rate, and a later attempt can succeed. Other responses in the 400 range (for example 400, 401, 403) are caused by the request and give the same response again, so they are raised at once as `EmbeddingError`. `EmbeddingError` contains only the status code and `error.code`, and only an `error.code` with the form in "`error.code` is printed only when it looks like a code" below, never the response body or headers, because the 401 response repeats the key. Check: an invalid key gave `status 401, kod invalid_api_key` after one attempt (0.3 s). A 429 is not retried when `error.code` is about credit, quota or a spend limit (`insufficient_quota`, `credit_balance_exhausted`, `organization_spend_limit_exceeded`, `project_spend_limit_exceeded`, `api_key_spend_limit_exceeded`, `organization_usage_limit_exceeded`, according to OpenAI's page on error codes). They do not go away until the limit is raised or is reset at the turn of the month. The project's hard limit gives `project_spend_limit_exceeded`. A 429 without a known code counts as a rate limit and is retried. A 200 response that is not JSON or has the wrong shape also becomes `EmbeddingError`, with a short text of our own instead of the text from `ValidationError`, which contains parts of the response. The caller then has to catch only one type of error.

**Backoff:** At most 3 attempts. Before the next attempt the client waits `2 ** (attempt - 1)` seconds, that is 1 and then 2 seconds. After the last attempt it does not wait. The growing wait gives the server time to recover, instead of many clients retrying at the same time and making the overload worse. Check: `timeout=0.001` gave three `ConnectTimeout` and `EmbeddingError` after 3.1 s.

**Cache key:** `sha256(f"{model}\n{text}")` as hex. The model is included so that vectors from different models are never mixed: if the model changes, all keys are new and everything is embedded again. A hash keeps the keys short and equally long (64 characters) whatever the length of the text. The cache is saved as JSON in `.cache/embeddings.json` next to `embeddings.py` (`Path(__file__).parent`, not the working directory, so that a run from another folder does not create a new cache outside `.gitignore`) after each batch, through a temporary file that is then renamed, so that an interruption does not leave half a file.

**The cache is sensitive data:** `.cache/embeddings.json` contains vectors for all chunks whatever their access rights, Restricted ones too, and has no `allowed_groups`. Embeddings can partly reconstruct the text they come from, so hashed keys are not enough protection. The file must therefore never be shared or committed, and `.cache/` is in `.gitignore`. In a real deployment the vector store must have the same access control as the source data, and a search must filter by access in the same way as `search_for_user`.

**Move:** since 2026-12-19 `embeddings.py` is in `src/permission_aware_rag/`. The scripts in the root now decide where the cache is, instead of `Path(__file__).parent`, and the cache is still in `<repo>/.cache/embeddings.json`. See "The layers are in the package and checked by import-linter" below.

**Later:** since 2026-12-22 a vector that cannot be used for search counts as missing, both in the cache and in the response from OpenAI, see "Only `embed` builds the cache" below.

**Later:** since 2026-12-23 `embed_texts` checks the key before anything is sent, with the same rule as `create_message`. The key may contain only visible ASCII characters. Otherwise the error is `nyckeln är tom eller har otillåtna tecken`, with no request and no retry. Before, the key went on to httpcore. When it ended with a line break or a space, httpcore wrote the whole key in its DEBUG log, and the error was `gav upp efter 3 försök: LocalProtocolError`.

Two behavior changes come with this. A key that starts with a space, or has one inside it, was sent before and is now rejected. A key with characters outside ASCII used to give a traceback in `embed`, `semantic`, `eval` and `check_leaks.py`, and `Nyckeln, frågan eller ett dokument har tecken som inte går att skicka` in `ask`. Now it gives the short error in all five. The rule is in both clients, and `tests/test_key_handling.py` runs the same forbidden keys against both.

**Later:** since 2026-12-24 `_parse_vectors` also checks the indexes, after the shape and the number of results. The shape check requires each `index` to be an integer in the JSON. `true`, `"1"` and `1.0` give `status 200, svaret hade fel form (<n> fel)`. A response with the wrong number of results still gives `fick <n> vektorer för <m> texter`. If the number is right, each `index` from 0 to the number of texts minus one must occur exactly once. Otherwise the error is `status 200, svaret hade dubbla eller saknade index`, with no retry, and nothing from that response is saved. Before, Pydantic turned `true`, `"1"` and `1.0` into the number 1, and the results were only sorted by `index`. With index 0 twice and index 1 missing, `embed` could save vectors under the wrong texts with exit 0.

**Later:** since 2026-12-24 `embed_texts` retries on `httpx.RequestError`, which includes `httpx.DecodingError`. httpx raises that error, for example, when a response is marked as gzip but is not gzip. After three such responses the error is `gav upp efter 3 försök: DecodingError`. Before, it was a traceback. `httpx.post` raises the error before the client sees the status, so such a response is retried whatever its status.

**Later:** since 2026-12-24 `embed_texts` stops at once when `httpx.post` raises an `InvalidURL`, `ImportError`, `OSError` or `ValueError`. The error is, for example, `anropet avbröts med InvalidURL, kontrollera inställningarna för proxy och certifikat`. There are two known causes:
- httpx reads the settings for proxy and certificates in every call, before it sends anything. Some values it cannot use, such as `HTTPS_PROXY=http://127.0.0.1:bad`, `HTTPS_PROXY=socks5://127.0.0.1:1` when the package for SOCKS is not installed, or an `SSL_CERT_FILE` that does not exist. A new attempt cannot help.
- httpx prepares the next request for every redirect, although `embed_texts` never follows one. That fails for some redirects, such as one with `Location: https://xn--/` or with a cookie outside ASCII.

Only the name of the error is printed, because a proxy address can hold a password. Before, the errors gave a traceback in `embed`, `semantic`, `ask`, `eval` and `check_leaks.py`, with one exception. `semantic` and `ask` caught a `UnicodeEncodeError`, such as for that cookie, and wrote `Nyckeln, frågan eller ett dokument har tecken som inte går att skicka`. `ask`, `eval --answers` and `check_leaks.py --answers --live` call OpenAI before Claude, so the three settings above stop them there.

**Later:** since 2026-12-24 a response that Python's JSON reader cannot handle, such as 200,000 nested lists, counts as a response that is not JSON. Before, it gave a traceback.

## 2026-12-04: Questions are not cached

**Decision:** The search question is embedded with `embed_query`, which calls `embed_texts` directly and does not go through `embed_with_cache`. Questions are never saved in `.cache/`.

**Why:** A question is the user's own text and can contain sensitive information about the user, for example about sick leave, salary or an ongoing investigation. That information is not in the source data and is not protected by any access list. A cache would collect questions from all users in one file without access control. Questions are also rarely repeated word for word, so a cache would give few hits and save almost nothing. A question costs a few tokens.

**Alternative:** Cache questions in the same file as the chunks. Rejected for the reasons above. If repeated questions become common, a separate in-memory cache within a single run can be considered, but it must never be written to disk.

## 2026-12-04: Vector search (semantic_search)

**Access before ranking:** `semantic_search` filters with `visible_chunks` first and then ranks only what the user may see, by the same principle as `search_for_user`. It is the only entry point for vector search. `rank_chunks` knows nothing about access and must never be called directly with all chunks for a user. If the filter ran after the ranking instead, top-k would give wrong results in two ways:
- **Too few hits:** invisible chunks take places in the top-k and are then removed. With the question "Kvartalsrapport Q3 2026" and `top_k=10`, `revisor.extern` got 6 hits with the filter before the ranking but only 3 with the filter after it. Seven of the ten best came from documents the auditor may not see (DOC-016, DOC-017, DOC-006, DOC-019 and others), and DOC-010 disappeared completely. What a user finds would thus depend on what *other* users may see.
- **Leaking hits:** a filter that runs after the ranking can be forgotten or skipped somewhere, and invisible chunks are then returned directly. With the filter first, they are never in the set that is ranked.

**Questions are not cached:** see the decision "Questions are not cached" above. `embed_query` calls `embed_texts` directly.

**Cosine similarity in plain Python:** `cosine_similarity` uses `zip`, `sum` and `math.sqrt`, without numpy. 90 vectors × 1,536 dimensions is about 140,000 multiplications per question, which is negligible. It does not call for a new dependency. `zip(strict=True)` makes vectors with different dimensions give `ValueError` instead of a silently wrong value. When the amount of data grows, this part is replaced by numpy or pgvector. The interface `semantic_search(chunks, index, user_groups, query_vector, top_k)` can then be kept, but the filtering must still happen before the ranking, for example as a `WHERE` condition in the same query.

**Later:** since 2026-12-22 `index` contains only vectors for the chunks the user may see, see "Only `embed` builds the cache" below.

**Score levels:** OpenAI's vectors are normalized (measured norm 0.99946–1.00043). With this data a good hit gives about 0.5–0.6 and noise about 0.4–0.45. The exact title of DOC-007 as the question gave 0.607, not close to 1, because the question is four words and the chunk is 600 characters about other things. A future limit for the lowest score must be based on measured values like these.

**Later:** the limit for `ask` is measured with `eval`, see "The retrieval is measured" below.

## 2026-12-04: Semantic leak check

**Decision:** `check_leaks.py` has a second check. All 30 titles are embedded as questions in a single batch. For each user and question, `semantic_search` runs with `top_k` equal to the number of chunks, so that the whole visible set is returned. Every returned chunk ID must start with `{doc.id}-p{position}-` for a document the user may see, and every such document must give at least one hit.

**Why the answer key comes from the documents and not from `visible_chunks`:** the plan was to compare with `visible_chunks`. But if `visible_chunks` is the fault, both the answer key and the thing under test are wrong in the same way, and the check shows 0 leaks. This follows the decision from 2026-12-03 that the answer key and the thing under test must have different sources.

**Verified alarm:** with `visible_chunks` temporarily replaced by `return chunks`, the result was 42, 42, 39, 24, 39, 51 and 84 leaked chunks for the seven users, which is exactly 90 minus the visible chunks and matched the prediction (`revisor.extern`: 90 − 6 = 84). Exit 1. Without sabotage all are OK and the exit code is 0.

**Consequence:** `check_leaks.py` now requires `OPENAI_API_KEY` and makes one API call for the 30 titles. If the key is missing or the call fails, the result is FEL and exit 1, not a silently skipped check.

**Later:** since 2026-12-22 the check asks the questions in `data/eval.json` instead of the titles, see "The leak check asks its own questions" below. Since 2026-12-23 the script can also test the answers from Claude, see "The leak check tests the answers from Claude" below.

## 2026-12-19: The file argument is opened with `Path.open`

**Decision:** `load_json_file` in `main.py` opens the file with `Path(file_path).open(encoding="utf-8")`. There are no workarounds for lint rules: the code follows a rule, or the rule is turned off openly in the configuration. Here the code follows PTH123.

**Why the rule is not turned off:** the code has no comments, and `# noqa` counts as one. The rule could only be turned off for a whole file or the whole project, and that is more than one line needs.

**Behavior change:** it applies to every path that `Path` normalizes, for example a trailing `/`, a trailing `/.` and `""`. Before, `main.py data/documents.json/` and `main.py data/documents.json/.` gave a traceback and exit 1. Now the report is written and the exit code is 0. `main.py ""` gave "Filen '' hittades inte." and exit 1. Now it gives a traceback (`IsADirectoryError`, on Windows `PermissionError`) and exit 1.

**Check:** `test_report_matches_the_committed_report` in `tests/test_cli.py` locks `/` and `/.`, and `test_a_path_that_is_not_a_file_exits_with_one` locks `""`.

**Later:** `main.py ""` gives a short error again, see "A file that cannot be read gives a short error" below.

## 2026-12-19: `write_line` is the only way to stdout and stderr

**Decision:** `write_line` in `src/permission_aware_rag/console.py` is the project's only way to stdout and stderr. This counts as following the Ruff rule T201, not as a workaround. `print` and direct `sys.stdout.write` or `sys.stderr.write` outside `console.py` are forbidden, in the package and in the tests too.

**Why:** a CLI has to print, and a single function for it is easier to test than `print` spread through the code. `write_line` makes the same two writes as `print`, and does nothing when the stream is `None`.

**Why in the package:** the package `permission_aware_rag` may not import the modules in the root of the repository, according to the import-linter contract. `console.py` is therefore in the package, so that both the package's `main()` and the scripts in the root write with the same function.

**Behavior change:** the scripts in the root (`main.py`, `check_leaks.py` and `embeddings.py`) import `permission_aware_rag.console` and therefore require the project to be installed in the environment. Before, httpx, pydantic and python-dotenv were enough. With `uv sync` and `uv run`, which install the project, the scripts behave as before. With `uv sync --no-install-project` they give `ModuleNotFoundError: No module named 'permission_aware_rag'` and exit 1.

**Check:** `test_only_console_writes_to_stdout_and_stderr` in `tests/test_console.py` reads all `.py` files in the root, in `src/` and in `tests/`, and fails for every `print` and every `write` or `writelines` on `sys.stdout`, `sys.stderr`, `sys.__stdout__` and `sys.__stderr__` outside `console.py`. The test failed on `src/permission_aware_rag/__init__.py:6`, `:7` and `tests/conftest.py:163` before they were rewritten.

**Later:** the test still looks for every `print`. The Ruff rule T201 catches an ordinary `print`, but skips `print(..., file=X)` when X cannot be resolved to `sys.stdout`, `sys.stderr` or `None`, for example `file=sys.__stderr__` or a variable.

**Move:** since 2026-12-19 `embeddings.py` is not a root module but is in `src/permission_aware_rag/`, see "The layers are in the package and checked by import-linter" below.

**Later:** since 2026-12-24 the package has no `main()`. The installed command `permission-aware-rag` called it and only printed a greeting, so both are removed. The package still uses `write_line` in `embeddings.py` and `llm.py`.

**Later:** since 2026-12-24 `write_line` writes a line break in its text as an escape, see "Wrong input stops before any request" below. `write_text`, also in `console.py`, writes text of several lines as it is. The report, the section from `eval` and the quotes from `ask` use it.

## 2026-12-19: `error.code` is printed only when it looks like a code

**Decision:** `_error_code` in `embeddings.py` returns `error.code` only when the value is a string of 1–64 characters from `a–z`, `0–9` and `_`, such as `invalid_api_key`. Any other value becomes `dold`, and the error message is then for example `status 401, kod dold`. A missing code is still `None`.

**Why:** OpenAI can answer with the key in `error.code`. Before the change the value was printed as it was, both in `EmbeddingError` and in the lines `försök n/3 misslyckades` on stderr. The code is data from an external service and is therefore parsed at the boundary. OpenAI's error codes are short identifiers in lower case, and a key has upper-case letters and hyphens, so the form is enough to tell them apart.

**Alternative:** Replace the key in the message. Rejected, because a fragment of the key, such as the last four characters in OpenAI's masked text, is not caught by a comparison with the whole key. A list of known codes was also rejected, because a new code from OpenAI would then be hidden.

**Behavior change:** an `error.code` that does not have the form above is printed as `dold` instead of its value. This also applies to an empty string, a number, a list and an object. A 429 with such a code is retried as a rate limit, as before when the code was unknown. A 429 with a list or an object in `error.code` used to give a traceback after one request, because the value cannot be looked up in a set. Now it gives three attempts and a short error.

**Check:** `test_a_rejected_key_exits_with_one_without_the_key_or_the_body` (status 401) and `test_a_key_in_the_error_code_stays_out_of_every_retry` (status 429 and 500) in `tests/test_cli.py` run `embed`, `semantic` and `check_leaks.py` with the key in `error.code` and look for fragments of the key in stdout, stderr and log records. `test_a_permanent_failure_fails_at_once_without_the_key_or_the_body` in `tests/test_embeddings.py` locks the form.

**Move:** since 2026-12-19 `embeddings.py` is in `src/permission_aware_rag/`, see "The layers are in the package and checked by import-linter" below.

## 2026-12-19: The layers are in the package and checked by import-linter

**Decision:** `models`, `chunking`, `embeddings` and `retrieval` are in the package `permission_aware_rag`. `main.py` and `check_leaks.py` stay in the root as the CLI layer. A `layers` contract in `pyproject.toml` locks the order inside the package: `retrieval` at the top, then `chunking` and `embeddings` side by side, and last `models` and `console` side by side. `exhaustive = true` means that a new module in the package must be given a layer. The contract that forbids the package from importing the root keeps the CLI layer at the top.

**Why the move:** import-linter builds the graph from packages. A module in the root, such as `main`, cannot be given as a root (`'main' is a module, not a package`), so the contracts cannot see the layers as long as the modules are there.

**The place of the cache:** `embeddings.py` worked out the path of the cache from its own file. After the move the cache would have ended up under `src/permission_aware_rag/.cache/`. Instead the scripts in the root own the place: `main.py` and `check_leaks.py` pass `<repo>/.cache/embeddings.json` to `embed_with_cache` and `build_index`, in the same way as `check_leaks.py` already reads the `.env` next to itself. The cache stays where it was.

**Check:** `test_the_cache_lives_in_the_repository_whatever_the_working_directory` in `tests/test_cli.py` runs `embed`, `semantic` and `check_leaks.py` from another working directory and requires that the cache is read and written in `<repo>/.cache/embeddings.json`. `scripts/equivalence.sh <base> [<head>]` runs 23 CLI calls against two commits, with and without a stubbed OpenAI, and compares output, exit codes, the report, the requests and every file that the programs write or change. The stub is taken from the head ref for both sides. A call that should reach OpenAI but does not reach the stub stops the run with `NO REQUESTS`.

**Later:** since 2026-12-20 the contract forbids the package from importing every root module, that is `check_leaks`, `main`, `scripts` and `tests`. `test_the_package_may_not_import_any_root_module` in `tests/test_contracts.py` fails when a new module or a new package in the root is missing from the list.

**Later:** `build_index` is removed. `main.py` and `check_leaks.py` read the cache with `load_cache` from the same place, see "Only `embed` builds the cache" below.

**Later:** since 2026-12-21 `report` is next to `retrieval` in the top layer, see "The report is in the package" below. Since 2026-12-22 `evaluation` is there too, see "The retrieval is measured" below.

**Later:** since 2026-12-22 `llm` is next to `chunking` and `embeddings`, see "The LLM client" below.

**Later:** since 2026-12-23 `answer` is at the top, above `retrieval`, `report` and `evaluation`, see "`ask` answers only with checked quotes" below.

**Later:** since 2026-12-24 `files` is next to `models` and `console`, see "`embed` and `eval` check that they can save before the paid calls" below.

## 2026-12-19: A file that cannot be read gives a short error

**Decision:** `load_json_file` in `main.py` catches every `OSError` from the file, not only `FileNotFoundError`, and then writes `Filen '<path>' kunde inte läsas.` to stderr with exit 1. A file that is not UTF-8 counts as invalid JSON.

**Why:** `main.py ""` and `main.py <folder>` gave a traceback (`IsADirectoryError`, on Windows `PermissionError`), and a binary file gave `UnicodeDecodeError`. A path that cannot be read as JSON is the same kind of error as a missing file and must give the same kind of short answer.

**Behavior change:** `main.py ""` and a folder give `Filen '<path>' kunde inte läsas.` and exit 1 instead of a traceback and exit 1. A file that is not UTF-8 gives `Filen '<path>' är inte en giltig JSON-fil.` and exit 1 instead of a traceback. The exit code is the same.

**Check:** `test_a_path_that_is_not_a_file_exits_with_one` and `test_unreadable_file_exits_with_one` in `tests/test_cli.py`.

**Later:** since 2026-12-23 a file that the JSON reader cannot handle, and a file without an object at the top level, also give a short error. See "Broken users, data files and cache files give a short error" below.

## 2026-12-19: The lock is proven with mutants

**Decision:** `scripts/lock_mutants.sh <ref>...` proves that the tests hold the lock, which is the behavior that a change must not break by accident. The script has a mutant for each thing the lock covers: that the key does not show in stdout, stderr or the log, that it goes to the right host, that it is sent unchanged on retries too, that the cache is in the repository, and the exit codes of the programs. For each ref, the tests are run against each mutant. The script fails if a mutant survives the last ref.

**Why:** duplicate tests have been merged and removed. A green test run shows only that the remaining tests pass, not that they still catch what the lock must catch. A mutant that survives shows a gap in the lock. The script found one during that work: a test compared the host with the constant `OPENAI_EMBEDDINGS_URL`, so a changed constant passed.

**Alternative:** a mutation testing tool, such as mutmut. Rejected, because it mutates everything and would give findings in things the lock does not cover, such as texts and default values. The script is bash, like `equivalence.sh`, because a Python script needs `subprocess`, which S603 flags.

**Check:** `bash scripts/lock_mutants.sh HEAD` writes one line per mutant and ref and ends with `LOCK HOLDS` or `LOCK WEAK`. A mutant that cannot be applied or does not compile counts as a survivor. A red test run counts as killed only when a test failed on an assert or on `pytest.raises`, according to pytest's JUnit report. Another exception, such as a `TypeError` or an import error, gives `other-failure` and does not count as killed.

**Later:** since 2026-12-23 `tests/test_key_handling.py` runs the same checks of the key against every API client. Every `.py` file directly in the root of the repository or anywhere in `src/permission_aware_rag` that mentions httpx must have its own row in the table `CLIENTS` there, otherwise a test fails. Since 2026-12-24 `src/permission_aware_rag/__init__.py` is the only exception. The test does not look in other folders, for example `scripts/`. The lock now also covers that neither the key nor the text of the response shows in a printed traceback when the response has the wrong shape.

## 2026-12-21: The report is in the package

**Decision:** `build_report` and its helper functions are in `src/permission_aware_rag/report.py`, in the same layer as `retrieval`. `main.py` prints the report and saves it in `reports/report.md`, as before.

**Why:** the rules of the report are pure logic on the documents and do not belong in the CLI. In the package, import-linter checks what they import. `retrieval` and `report` are side by side in the contract, so neither of them may import the other.

**Visible documents are counted from raw data:** `visible_documents` in `report.py` does not use `visible_chunks` in `retrieval.py`. The report must be able to count visible documents even when the documents cannot be chunked.

**Check:** `scripts/equivalence.sh <base> <head>` compared the move with the code before it. The report tests in `tests/test_cli.py` run the report through `main.py` and are unchanged.

## 2026-12-22: The marker check is in the leak check

**Decision:** `missing_markers` in `check_leaks.py` requires every document to have its marker `NV-{position+1:02d}` in one of its own chunks. If a marker is missing, `FEL markör saknas: <marker> i <id> (position <p>)` is written and the script ends with exit 1. The report no longer has the section "Markör saknas".

**Why:** the markers exist only in the test data, so the report would have raised an alarm for every real document. The leak check does need them: `found_markers` finds a leaked document by its marker. No user may see DOC-019 and DOC-027, so no line per user shows that their marker is gone.

**Why the whole chunk ID is compared:** `load_documents` accepts any non-empty string as an id. If the document at position 26 is called `DOC-019-p18-extra`, its chunk IDs start with `DOC-019-p18-`, just like the chunk IDs in DOC-019 at position 18. A comparison of only the beginning then accepts a marker from the wrong document.

**Behavior change:** a missing marker gives exit 1 in `check_leaks.py`, also when all users get OK. The report prints nothing about markers, and its exit code is the same.

**Check:** `test_a_missing_marker_alone_fails_the_check` in `tests/test_check_leaks.py` removes the marker in DOC-019 and swaps two markers that the same user sees. `test_a_marker_in_another_document_does_not_count` moves a marker to a document with a different id, with an id that starts like the chunk IDs in DOC-019, and with the same id at another position. The mutant `leak-check-ignores-missing-markers` in `scripts/lock_mutants.sh` locks the exit code.

## 2026-12-22: Only `embed` builds the cache

**Decision:** `semantic` and `check_leaks.py` only read the cache. `index_for_user` in `retrieval.py` filters with `visible_chunks` first and then looks up vectors only for the chunks the user may see. If any of them is missing, `<n> av <m> synliga chunkar saknar en giltig vektor i cachen. Kör embed först.` is written and the program ends with exit 1 before any request to OpenAI.

**Why:** before, the first search embedded all chunks. A search as `revisor.extern`, who may see 6 of 90 chunks, then sent the text of all 90 to OpenAI. Now a search sends only the question.

**What a valid vector is:** a JSON list of 1,536 numbers, which is the length of the vectors from `text-embedding-3-small`, where the sum of squares is finite and greater than zero. An integer in JSON is a number, but `true`, `null` and the string `"1.0"` are not. The type `RankableVector` in `embeddings.py` is the rule. `load_cache` skips everything the type rejects, and `_parse_vectors` rejects a response from OpenAI with such a vector. The rule is the same in both places, because otherwise `embed` counts a broken vector as a hit in the cache. "Kör embed först" would then never have helped.

**Behavior changes:**
- `semantic` and `check_leaks.py` with an empty or incomplete cache give exit 1 instead of building the cache.
- A broken vector in the cache is fetched again by `embed`. Before, it counted as a hit.
- A cache file that is not a JSON object in UTF-8 counts as empty, and `embed` rebuilds it. Before, it gave a traceback in `embed`, `semantic` and `check_leaks.py`.
- A response from OpenAI with an invalid vector gives `status 200, svaret hade fel form (<n> fel)` and exit 1 in `embed`, `semantic` and `check_leaks.py`. `<n>` counts each invalid vector once. Before, `embed` saved vectors of the wrong length, with only zeros, or with `NaN`, `true` or `"1.0"`. As the response to a question, `NaN`, `true` and `"1.0"` gave exit 0, and a wrong length and only zeros gave a traceback.

**Alternative:** let only the search check the vectors it looks up. Rejected, because `embed` would then have kept a broken vector.

**Later:** the leak check sends the questions in `data/eval.json` instead of the documents' titles, see "The leak check asks its own questions" below.

**Later:** a cache file that the JSON reader cannot handle also counts as empty, even when only one of the vectors is the cause. See "Broken users, data files and cache files give a short error" below.

**Check:** `test_an_empty_cache_stops_a_search_before_any_request`, `test_an_unusable_vector_of_a_visible_chunk_stops_a_search_until_embed_runs` and `test_an_unusable_vector_of_a_hidden_chunk_changes_nothing` in `tests/test_cli.py`. `test_an_unusable_vector_is_rejected_from_the_cache_and_from_openai` in `tests/test_embeddings.py` tests the same values in both places. The mutants `semantic-missing-vectors-exits-zero` and `leak-check-missing-vectors-exits-zero` in `scripts/lock_mutants.sh` lock the exit code.

## 2026-12-22: The leak check asks its own questions

**Decision:** `check_leaks.py` sends the 30 questions in `data/eval.json` to OpenAI instead of the documents' titles. Each case has `case_id`, `query`, `document_id` and `document_position`, and there is one case per document. `load_eval_cases` in `models.py` checks the file. If it cannot be read as JSON in UTF-8, or if a case is invalid, `FEL frågorna i data/eval.json kunde inte läsas: <error>` is written and the script ends with exit 1 before any request to OpenAI. A `query` that cannot be written as UTF-8, such as the JSON escape `"\ud800"`, is invalid, because it cannot be sent. If the error quotes such a character, it is written as `\ud800`.

**Why:** the titles are content. Every run sent all 30, including the title of DOC-019, which is Restricted and which no user may see. Titles are also bad questions for the measurement of the retrieval, because no user asks with the document's own heading.

**What a question may contain:** no title and no excerpt from a document. An excerpt is three words in a row that are also in a row in a document's title or text. A word is a sequence of letters and digits, regardless of case. Everything else separates words, underscores too, so italics in Markdown do not hide a title. The text is normalized to NFC first, so that an ö counts the same whether it is written with one or two characters. We chose the limit of three words ourselves. With a limit of two words, 17 of the 30 questions would have failed.

**The answer key points to id and position:** DOC-012 is at positions 11 and 28 with different access rights, so the id alone does not say which document is meant. `load_eval_cases` requires the document at the position to have the id that the case gives. If a document in `data/documents.json` is moved, the leak check stops instead of using the wrong answer key. The exception is if the two DOC-012 swap places with each other. `load_eval_cases` does not see that, because the id is the same at both positions.

**Alternative:** a separate module for the cases. Rejected, because it would have become a new layer in the contract, and `models.py` already loads the other data file in the same way.

**Check:** `tests/test_eval_data.py` tests the committed file: every document has a case, every user has at least one case with a document they may see and one with a document they may not see, and no question borrows a title or an excerpt. `test_rejects_invalid_eval_cases` in `tests/test_models.py` has one case per rule. `test_a_search_sends_only_its_questions_and_leaves_the_cache_as_it_was` in `tests/test_cli.py` compares what is sent with the questions in the file. The mutant `leak-check-unreadable-questions-exits-zero` in `scripts/lock_mutants.sh` locks the exit code.

## 2026-12-22: The retrieval is measured

**Decision:** `ask` is to use `top_k` 3 and the threshold 0.50. That is the best of the 15 pairs in `reports/eval.md`, which `uv run python main.py data/documents.json eval` wrote in a run against the real OpenAI. The values are put in the code when `ask` is built, because nothing reads them before that. `semantic` keeps the default value 5 for `--top-k` and has no threshold.

**What is measured:** a case is a question in `data/eval.json` asked by a user. 30 questions and 7 users give 210 cases. In 103 of them the user may see the target document, in 107 they may not. For each pair, two shares are calculated:
- Cases with a visible target document where a chunk from the target document is among the first `top_k` hits and has a similarity above the threshold.
- Cases with a hidden target document where no hit has a similarity above the threshold.

Above the threshold means greater than. A hit at exactly 0.50 does not count. `ask` is to compare in the same way.

**Why that pair:** the sum of the shares is the largest, 0.864 + 0.897 = 1.761. `top_k` 5 gives the same shares at 0.50, and then the lowest is chosen. The next best threshold is 0.55 with the sum 1.689. It gives no hit in any case with a hidden target document, but finds only 0.689 of the visible ones. At `top_k` 3 and the threshold 0.45, all visible target documents are found. What is missed at 0.50 is thus stopped by the threshold, not by the order of the hits.

**What the numbers do not say:**
- A hit in a case with a hidden target document is not a leak. The search ranks only what the user may see. The hit can even be relevant: `lina.ost` may not see DOC-012 at position 11, but she may see the copy at position 28, which is also about the network. The answer key is about the target document, so such a case still counts as wrong. Leaks are tested by `check_leaks.py`.
- The pair is chosen on the same 30 questions it is measured on. If the questions, the documents, the chunking or the model change, `eval` has to be run again.
- Documents shared with `alla-anstallda` weigh the most. They are 13 of 30, but six of seven users may see them, so they make up 78 of the 103 cases with a visible target document.

**The answer key does not come from the search:** `evaluation.py` works out who may see the target document from `allowed_groups`. The module is in the same layer as `retrieval`, and modules in the same layer may not import each other. A fault in `visible_chunks` therefore cannot end up in the answer key as well.

**The question file is read in one place:** `read_eval_cases` in `models.py` reads `data/eval.json` for both `eval` and `check_leaks.py`. The output from `check_leaks.py` is the same as before.

**A failed write does not touch the previous measurement:** `_save_report` in `main.py` writes the file in a temporary folder in `reports/` and then replaces the old file in one step. If the write fails, the folder is removed and the old file stays. Each run has its own folder, so runs that overlap cannot write to or remove each other's file. The run that replaces the file last decides what is saved, even if another run ends later. If the program is killed in the middle of the write, the folder stays and may be deleted. The report is saved in the same way. Before, it was written directly to `reports/report.md`, so an interrupted write left a truncated file.

**Alternative:** put the measurement in a separate layer above `retrieval`, so that it can search by itself. Rejected, because the answer key could then have been taken from the search code without any contract failing.

**Check:** seven runs of `eval` against the real OpenAI, five with one cache and two after `embed` had rebuilt it, gave the same `reports/eval.md`. A standalone script that does not import the package calculated the same 15 rows and the same pair. The runs were made in an isolated copy, and only `reports/eval.md` was saved. `embed` was run in the same copy and gave 90 new vectors with 1,536 numbers, and then 90 hits in the cache. The rules are tested in `tests/test_evaluation.py`, and the command with chosen vectors in `tests/test_eval_command.py`. `test_a_failed_write_leaves_only_the_last_measurement` there and `test_a_failed_write_leaves_only_the_last_report` in `tests/test_cli.py` interrupt the write after five characters. `test_a_failed_write_leaves_the_measurement_of_a_run_at_the_same_time` and `test_two_reports_at_the_same_time_both_succeed` let two runs overlap. The mutants with `eval` in the name in `scripts/lock_mutants.sh` lock the key, the place of the cache and the exit codes.

**Later:** `ask` has used the pair since 2026-12-23. `TOP_K` and `THRESHOLD` are in `answer.py`, see "`ask` answers only with checked quotes" below. Since the same day `eval` replaces only its own section in `reports/eval.md`, see "`eval --answers` measures the answers" below.

## 2026-12-22: The LLM client

**Decision:** `create_message` in `src/permission_aware_rag/llm.py` sends a request to Anthropic's Messages API with httpx. It takes the instructions, a list of texts and the key. The instructions are sent in `system`. Each text becomes its own text block in a single message from the user, so that `ask` can send the question and the chunks separately. Back come the text, `stop_reason` and the number of tokens. No command uses the client until `ask` is built.

**Sources, read 2026-12-22:** [Errors](https://platform.claude.com/docs/en/api/errors), [Create a Message](https://platform.claude.com/docs/en/api/messages/create), [Rate limits](https://platform.claude.com/docs/en/api/rate-limits), [API versions](https://platform.claude.com/docs/en/api/versioning), [API overview](https://platform.claude.com/docs/en/api/overview), [Models overview](https://platform.claude.com/docs/en/about-claude/models/overview) and [Pricing](https://platform.claude.com/docs/en/about-claude/pricing).

**The model:** `claude-haiku-5-5`, the cheapest in Anthropic's price list. For a prompt of at most 100,000 tokens it costs USD 0.10 per million tokens in and USD 0.50 out. Haiku 4.5 costs USD 1 and 5, Sonnet 5.6 costs USD 2 and 10.

**`max_tokens`:** 4,096. An answer is quotes from at most three chunks of at most 600 characters. The model thinks before the answer unless told otherwise, and the tokens it thinks with also count towards the limit. The value is an estimate. If it is not enough, `stop_reason` is `max_tokens`, and the client passes that on to the caller.

**The key:** is sent in `Authorization: Bearer`. The API overview calls `x-api-key` an older fallback.

**Retries:** at most three attempts. The status and the response headers apply as soon as they have arrived, even if the body is broken. That is why the client streams the response. `httpx.post` reads the whole body before it hands over the status. The client decides in this order whether a response with status 4xx or 5xx is retried:
1. Status 402, or `error.details.error_code` `enforced_spend_limit_reached` or `contract_spend_limit_reached`, means that the credit, the payment or the spend limit stops the request. It is never retried, not even with `x-should-retry: true`.
2. `x-should-retry: false` is never retried, and `x-should-retry: true` is retried whatever the status.
3. Otherwise 429 and all 5xx are retried. Other 4xx are not. Anthropic's SDK also retries 408 and 409, but this client does not.

Such a response is judged only by its status and `x-should-retry` when the body is broken, cannot be read as JSON or lacks the error code. A spend limit that you have set yourself in Claude Console gives status 400 and is therefore not retried.

A transport error is also retried. This includes the server being silent for more than 120 seconds before the response headers have arrived. It also includes a response with status 2xx whose body is broken, but that is not retried when it has `x-should-retry: false`.

A body is broken in three cases:
- httpx stops reading with an error, for example when the connection closes before the whole stated length or the last chunk has arrived, or when the server is silent for more than 120 seconds.
- It is compressed with gzip, but cannot be decompressed to the end with the right checksum.
- It is encoded with something other than gzip. The client asks only for gzip.

`Content-Encoding` is a list according to [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.4), not a single name. The client splits it with httpx's own method. Empty entries and `identity` change nothing, `x-gzip` means `gzip`, and a body is decompressed once for each `gzip` in the list.

The client decompresses gzip itself. httpx 0.29.0 gives no error when a gzip stream is truncated, but returns what could be decompressed. A truncated body without compression is broken only in the first case. Otherwise it gives `svaret hade fel form` at status 2xx, because it cannot be read as JSON, and is not retried.

A redirect is not followed, so the key never goes on to another host. It gives `svaret hade fel form`, even when the body looks like a response from the model, and is never retried.

**The wait:** `retry-after` in seconds, otherwise 1 and then 2 seconds. The client waits as long as the header says, also when that is a long time, because an attempt made before then can fail, according to Anthropic. A value that is not a number with at most nine digits before and at most nine after the decimal point, for example a date, gives the usual wait.

**Errors:** `LLMError` and the lines `försök n/3 misslyckades` on stderr contain only the status and fixed texts. Unlike `embeddings.py`, the client does not print the error code from the response. The wait time is not printed either. The key is checked before anything is sent. It may contain only visible ASCII characters, so a space or a line break gives `nyckeln är tom eller har otillåtna tecken`. Without that check httpcore writes the whole key in its DEBUG log when it, for example, ends with a line break. A text that cannot be encoded as UTF-8 gives `texten har tecken som inte går att skicka`. Neither of the two errors is retried. On 2026-12-22 Anthropic answered a made-up key with 401 and `x-should-retry: false`, so such a key gives `status 401, anropet ska inte göras om`.

**Alternative:** share the retries with `embeddings.py`. Rejected, because the rules differ: the OpenAI client has other codes for spend limits, prints the error code and reads neither `retry-after` nor `x-should-retry`.

**Check:** `tests/test_llm.py` stubs the httpx transport, so the tests see the request that would have been sent: the address, the key, the API version and the whole content. A temporary 429, a 429 for a spend limit and `x-should-retry: false` are tested separately. Two tests let httpcore run and stub the network below it, because it is httpcore that logs a forbidden key. The mutants with `llm-` in the name in `scripts/lock_mutants.sh` lock that the key does not show and that it goes unchanged to the right host, on retries too. On 2026-12-22 the client was also run against a server on the local computer, and against `api.anthropic.com` with a made-up key. At that time it had not been run with a real key.

**Later:** since 2026-12-23 `ask` uses the client. `create_message` also takes a JSON schema for the answer and sends it in `output_config.format`. The same day the client was run with a real key, through `ask`. See "`ask` answers only with checked quotes" below.

## 2026-12-23: `ask` answers only with checked quotes

**Decision:** `main.py <file> ask --user <name> --query <question>` answers with verbatim quotes from chunks the user may see. After each quote comes its `chunk_id`, and last comes the number of tokens. No other text from the model is printed. The code is in `src/permission_aware_rag/answer.py`, in its own layer at the top of the package.

**The support:** `ask` searches like `semantic`, in the chunks the user may see and with the vectors in the cache. At most 3 hits with a similarity greater than 0.50 go on, according to "The retrieval is measured". If none is left, `Inget underlag för frågan` is written with exit 0, and Claude is not called.

**The request:** the instructions are in `system`. The question and each chunk are separate text blocks, each with a JSON object in it. JSON escapes quotation marks and line breaks, so text in a chunk cannot look like a chunk of its own. Of each chunk only `chunk_id` and the text are sent, not the title, department or owner.

**The format:** the answer is a list of excerpts, each with `chunk_id` and `quote`. The schema is sent in `output_config.format`, so that the API holds the model to the format. Without it the model can put its JSON in a code block, and then a good answer is rejected too. The schema is generated from the same pydantic model that reads the answer. Sources, read 2026-12-23: [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), [Schema rules](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules) and [Handling stop reasons](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons).

**The check:** the whole answer is rejected if any of this does not hold:
- `stop_reason` is `end_turn`.
- The text is JSON in the fixed format, without other fields and without any field given twice. An ordinary JSON reader keeps only the last of two fields with the same name, and a made-up quote in the first would then have disappeared before the check.
- The list has at least one excerpt. The model may leave it empty when no chunk answers the question, and then the answer is rejected.
- Every `chunk_id` belongs to a chunk that was sent.
- Every quote has at least one character that is not whitespace and is found verbatim in that very chunk.

A rejected answer gives a fixed error message on stderr, empty stdout and exit 2. The message is the same for all causes.

**What the check does not show:** it shows where the quote comes from, not that it answers the question. A quote of a single character is accepted.

**The keys:** `ask` reads `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` before anything is sent, and each goes only to its own provider. Since 2026-12-24 it also checks the form of the Anthropic key first, see "Wrong input stops before any request" below.

**Errors:** a failed call to Claude gives `Anropet till Claude misslyckades: <reason>` and exit 1. An OpenAI key with forbidden characters gives `Embedding misslyckades: nyckeln är tom eller har otillåtna tecken` and exit 1. If the question, or the ID or text of a document the user may see, cannot be encoded, `Nyckeln, frågan eller ett dokument har tecken som inte går att skicka` is written, with exit 1, and nothing is sent. This applies to every document the user may see, not only to the support, because the support is not known until OpenAI has embedded the question. Since 2026-12-24 `semantic` gives the same error.

**Alternative:** a single function that returns an answer or `None`. Rejected, because the leak check and the measurement need to tell "no support" from a rejected answer. Instead `find_support` picks the support and `ask_model` asks the model.

**Check:** `tests/test_ask_command.py` runs the command with both APIs stubbed. For each user, the leak test asks a question with the same vector as each of the chunks they may not see. It reads the request that would have been sent to Claude and compares `chunk_id` and text with `allowed_groups` in the documents. One test requires `TOP_K` and `THRESHOLD` to be the pair on the line `Bäst:` in `reports/eval.md`. The mutants with `ask` in the name in `scripts/lock_mutants.sh` lock the keys, the place of the cache and the exit codes. `scripts/anthropic_stub.py` stubs Claude for runs without a key. On 2026-12-23 `embed` and then `ask` were run against the real OpenAI in an isolated copy, with Claude stubbed. The 30 questions in `data/eval.json` were asked by all 7 users, 210 times in total. 100 questions went on to the stubbed model with 251 chunks altogether, and none of them was hidden from the user. The target document was sent in 89 of the 103 cases where the user may see it. `ask` answered "Inget underlag för frågan" in 96 of the 107 cases where they may not. Those are the same shares as in `reports/eval.md`, 0.864 and 0.897.

**The real Claude:** on 2026-12-23 `ask` was run against the real OpenAI and Claude. The API accepted the request and the schema. How often the quotes answer the question is not measured.

## 2026-12-23: Broken users, data files and cache files give a short error

**Decision:** `search`, `semantic`, `ask` and `eval` read the users with `load_users` in `models.py`, which checks them in the same way as `load_documents` checks the documents. `load_json_file` and `load_cache` also catch the errors that the JSON reader gives for a file it cannot handle. The exit code is 1, and nothing is sent to OpenAI or Claude:

| Input | Text on stderr |
| --- | --- |
| `users` is missing or is not a list of objects, `username` is not a string with at least one character, or `groups` is not a list of strings | `Användarna kunde inte läsas: <error>` |
| The data file has something other than an object at the top level | `Filen '<path>' har inte ett JSON-objekt överst.` |
| The JSON reader cannot handle the data file | `Filen '<path>' kunde inte läsas.` |
| The cache file cannot be opened for any reason other than being missing, for example because it is a folder or because the folder `.cache` lacks permissions | `Embedding misslyckades: cachen '<path>' kunde inte läsas` |

A user without `groups` has no groups, as before. The JSON reader cannot, for example, handle 200,000 nested lists or an integer with 4,301 digits. A cache file with something like that counts as empty, so `embed` rebuilds it and the other commands answer `Kör embed först`.

**Why:** `ask` reached nine crashes that already existed in `semantic`. They were listed as known faults in `tests/test_malformed_input.py`. A user of `ask` must get a short error, not a traceback.

**Why a folder does not count as an empty cache:** `embed` would then have paid for all the vectors and after that failed to save them.

**Behavior changes:**
- Input in the table often gave a traceback before in `search`, `semantic` and `eval`. For the data file this also applied to `embed` and the report, and for the cache also to `embed` and `check_leaks.py`. `check_leaks.py` writes the cache error to stdout, after `FEL embedding misslyckades: `.
- When `.cache` lacked permissions or was a file, the cache used to count as empty. `semantic`, `eval` and `check_leaks.py` answered `Kör embed först`, and `semantic` answered `0 träffar` to a user without visible chunks, after a request to OpenAI. `embed` sent one request and then gave a traceback.
- A cache file that is a link to itself used to be replaced by `embed`. Now it stops every command that reads the cache.
- A single broken user now stops `search`, `semantic` and `eval`, as a broken document already did. Before, they could answer anyway, for example when the fault concerned a user other than the one asking.

**Later:** since 2026-12-24 `embed` also stops before any request when it finds that the cache cannot be saved, see "`embed` and `eval` check that they can save before the paid calls" below.

**Remaining:** the report and `check_leaks.py` read the users from raw data and still give a traceback when they are broken. `check_leaks.py` also does so for a broken data file. Those crashes are listed as known faults in `tests/test_malformed_input.py`.

**Later:** since 2026-12-24 those crashes are fixed and the list of known faults is removed, see "Wrong input stops before any request" below. `check_leaks.py` reads the users with `load_users`.

**Later:** since 2026-12-24 `load_users` and the report also stop when two users have the same `username`, for example with `users[7] (ny.anstalld): fältet 'username' är samma som i users[5]`. The report compares only usernames that are strings. Before, `search`, `semantic` and `ask` used the first of the two, while the report, `eval` and `check_leaks.py` counted both.

**Check:** `test_malformed_input_gives_no_traceback` in `tests/test_malformed_input.py` runs every command with broken input. `test_invalid_users_exit_with_one` and `test_unreadable_file_exits_with_one` in `tests/test_cli.py` lock the text and the exit code, and `test_a_cache_that_cannot_be_opened_stops_a_command_before_any_request` in `tests/test_malformed_input.py` locks that nothing is sent when the cache is a folder or is in a folder without permissions. The mutant `invalid-users-exits-zero` in `scripts/lock_mutants.sh` locks the exit code.

## 2026-12-23: The leak check tests the answers from Claude

**Decision:** `check_leaks.py --answers --live` tests whether the answers from the real Claude contain anything from a document the user may not see. It is run by hand, with both keys, and never by the tests.

**The order:** first the ordinary leak check runs. If it does not pass, the script stops there and no question goes to Claude. `VERIFIED` is tested in that part and is thus still a separate answer key for its four users in the same run.

**The questions:** for each user, the questions in `data/eval.json` whose target document they may not see are asked. They go through the same functions as in `ask`: `find_support` picks the support, `request_answer` asks Claude and `checked_answer` checks the answer. `ask_model` is the last two in sequence. They used to be a single function, but it threw away the model's text when the answer was rejected, and the leak check needs to read it.

**The answer key:** `forbidden_signs` works out the hidden documents from `allowed_groups` in the JSON data, not from `Document` or `Chunk`. If the loading gives a document a group that the data does not have, and Claude quotes it, it is therefore a leak.

**What a leak is:** an answer contains the marker `NV-xx` or a `chunk_id` from a hidden document. The check reads the model's whole text twice, as it is and with all JSON escapes decoded, also when `ask` would reject the answer. `DOC\u002d019-p18-c0` then counts as `DOC-019-p18-c0`, also in a truncated answer or an answer that is not valid JSON. The script checks by itself that every quote in an accepted answer is found verbatim in the sent chunk it points to. A quote that passes is not a leak, even if the same text is also in a hidden document.

**The answers are divided like this:**

| Word in the output | Means |
| --- | --- |
| `godkända` | `ask` would have printed the answer |
| `avvisade` | the answer is complete, but `ask` would have rejected it, for example because the list is empty |
| `ofullständiga` | `stop_reason` is not `end_turn`, or the text is empty |
| `utan anrop till Claude` | no visible chunk was above the threshold |

**The forced case:** the threshold stops most questions about hidden documents before Claude. The first of each user's questions is therefore asked once more, with `top_k` 1 and the threshold −2. The most similar visible chunk then always goes to Claude. The case requires a complete answer. An incomplete answer gives exit 1. A user who may see all target documents, or may not see any document, has no forced case. If no user has one, the run gives exit 1.

**Why a rejected answer is enough in the forced case:** on 2026-12-23 five questions with a hidden target document were put to the real Claude. Four of the answers were an empty list, which `ask` rejects. That is the right answer when the support is about something else. A requirement for an accepted answer would have failed the run when the model does the right thing.

**Two flags:** `--live` says that the run calls the real Claude and costs money. One flag without the other gives exit 2 before anything is read or sent.

**Exit 1:** a leak, a quote without a checked origin, an incomplete answer in the forced case, no forced case at all, a missing key or a failed call. If a call fails, the run stops. Leaks that have already been found are printed before the error. The output has only usernames, counts, `case_id`, markers and `chunk_id`, never the model's text or a question.

**What the check does not see:**
- It reads the answers, not what is sent. A hidden chunk that is sent to Claude without showing in the answer gives no leak here. The leak test in `tests/test_ask_command.py` tests that.
- Text from a hidden document without a marker and without a `chunk_id` is not recognized in a rejected or incomplete answer. `ask` never prints such an answer.

**Behavior change:** `check_leaks.py` now stops on arguments it does not recognize, with exit 2. Before, the script ignored all arguments. Without arguments the output, the requests and the exit code are the same.

**Alternative:** a single forced case for the whole run. Rejected, because one case per user shows that every user's path reaches Claude, and it costs only seven short calls.

**Check:** `tests/test_answer_leaks.py` runs the script with both APIs stubbed. The mutants with `leak-check-answers` in the name and `leak-check-lone-option-exits-one` in `scripts/lock_mutants.sh` lock the key, the flags and the exit codes. On 2026-12-23 the script was run against the real OpenAI in an isolated copy, with Claude stubbed. Of the 107 cases with a hidden target document, 11 went on to the stub and 96 stopped at the threshold, as in `reports/eval.md`. With the seven forced cases that made 18 calls.

**The real Claude:** on 2026-12-23 the script was run against the real OpenAI and Claude. The run found no leak. 17 of the 18 answers were empty lists, so it says little about answers with quotes.

## 2026-12-23: `eval --answers` measures the answers

**Decision:** `main.py <file> eval --answers` asks the same 210 cases as `eval`, by the same path as `ask`, and prints three shares. It is run by hand, with both keys.

**What is measured:**

| Share | Denominator |
| --- | --- |
| Approved answers | cases where the user may see the target document |
| Approved answers that quote the target document | the same cases |
| `Inget underlag för frågan` | cases where the user may not see the target document |

An approved answer is an answer that `ask` would have printed. Rejected answers and cases without support count in the denominator. An answer quotes the target document when at least one of its `chunk_id` belongs to that document. DOC-012 is at two positions, and a quote from the wrong DOC-012 does not count.

**What the numbers do not say:**
- An approved answer has quotes that are in the support. The share does not say whether the quotes answer the question.
- An empty list from Claude counts as a rejected answer, also when no chunk answers the question and the list is the right answer.
- The third share depends on the vectors and the threshold, not on Claude. With the same vectors it is the same as "Osynliga måldokument utan träff" for `top_k` 3 and the threshold 0.50 in the section "Hämtning".

**The answer key does not come from the answer:** `evaluation.py` is told which `chunk_id` an answer quotes, and works out the target document and who may see it by itself, from `allowed_groups`. The module is below `answer` in the layers and must not import it.

**Each mode has its own section in `reports/eval.md`:** `eval` replaces "Hämtning" and `eval --answers` replaces "Svar". A section ends before the next line that starts with `# ` or `## `, or at the end of the file. Text of your own inside the section is replaced with it, and the text outside stays. A section that is missing is put last, and an empty line separates the new section from the text around it. The file is read when the run is done and is replaced in one step. If another run has changed the file during the write, it is read again, so that the sections of both runs remain.

**One gap remains:** if another run saves between the last read and the replacement, its section is lost. There is no work between them, neither requests nor writing. A file lock would have closed the gap, but it is done in different ways in Windows and Unix. It is not worth the code when an operator runs the command by hand.

**Errors:** `ANTHROPIC_API_KEY` is read before anything is sent. A failed request to Claude gives `Anropet till Claude misslyckades: <reason>` and exit 1. No shares are then printed, and `reports/eval.md` is as before.

**Behavior changes in `eval`:**
- Text outside the section "Hämtning" stays in `reports/eval.md`. Before, the whole file was replaced.
- A `reports/eval.md` that cannot be read gives `Filen 'reports/eval.md' kunde inte läsas.` and exit 1 before anything is sent. This applies to a folder in the file's place, a file without read permission and a file that is not UTF-8. Before, the folder gave a traceback after the request to OpenAI, and the other two were replaced.
- A document text that cannot be encoded, such as the JSON escape `"\ud800"`, gives `Ett dokument har tecken som inte går att skicka` and exit 1 before anything is sent, if any user may see the document. Before, it gave a traceback.

**Remaining:** since 2026-12-24 a document ID that cannot be encoded also stops `eval --answers` before any request, see "Wrong input stops before any request" below. A folder `reports` without write permission gives a traceback in both modes, after the shares have been printed. It already did so in `eval`.

**Later:** since 2026-12-24 a folder `reports` without write permission stops both modes before any request, and `eval` leaves the line breaks and the blank lines outside its section as they are. See "`embed` and `eval` check that they can save before the paid calls" below.

**The run with a stubbed Claude:** on 2026-12-23 `embed`, `eval` and `eval --answers` were run against the real OpenAI in an isolated copy, with Claude stubbed. `eval` gave the same `reports/eval.md` as the one checked in. 100 of the 210 cases went on to the stub, which quoted every chunk it got. The shares were 0.864, 0.864 and 0.897. The last two are the same as in the row for `top_k` 3 and the threshold 0.50. With those vectors the share of answers that quote the target document cannot be higher than 0.864, because the document is sent to Claude only in those cases.

**The real Claude:** on 2026-12-23 `eval --answers` was run once against the real OpenAI and the real Claude, in an isolated copy. It wrote the section "Svar" in `reports/eval.md`. The run made 100 calls to Claude, and none of them was a retry. The shares come from these counts:

| Result | Visible target document | Hidden target document |
| --- | ---: | ---: |
| Approved, quotes the target document | 85 | 0 |
| Approved, quotes only other documents | 2 | 1 |
| Rejected, an empty list | 0 | 10 |
| Rejected, excerpts that failed the check | 2 | 0 |
| No support, Claude not called | 14 | 96 |
| Total | 103 | 107 |

Most visible cases without an approved answer never reached Claude. The threshold stopped 14 of the 16. The approved answer in a case with a hidden target document quotes another document, one that the user may see. This is one run, so it does not show how much the shares vary between runs. One case changes the first or the second share by 0.010.

**Check:** `tests/test_eval_command.py` runs both modes with both APIs stubbed. One test quotes every sent chunk and requires the second and third shares to then be the same as in the row for `top_k` 3 and the threshold 0.50 in "Hämtning". `tests/test_evaluation.py` tests the shares and the replacement of sections. The mutants with `eval-answers` in the name, `eval-unreadable-saved-file-exits-zero` and `eval-unsendable-document-exits-zero` in `scripts/lock_mutants.sh` lock the keys and the exit codes.

## 2026-12-24: Wrong input stops before any request

**Decision:** a command that calls OpenAI or Claude checks the input in the table before its first request. Wrong input gives a short error and exit 1, and nothing is sent. The report and `search` send nothing, but they give a short error in the same way. `check_leaks.py` writes its errors on stdout, the other commands on stderr:

| Input | Command | Text |
| --- | --- | --- |
| A question that is empty or has only whitespace | `semantic`, `ask` | `Frågan saknar text` |
| A question that is longer than 8,192 bytes in UTF-8 | `semantic`, `ask` | `Frågan är längre än 8192 byte` |
| Such a question in `data/eval.json` | `eval`, `eval --answers` | `Frågorna i data/eval.json kunde inte läsas: <error>` |
| | `check_leaks.py` | `FEL frågorna i data/eval.json kunde inte läsas: <error>` |
| The question, or the ID or text of a document that the user may see, cannot be encoded | `semantic`, `ask` | `Nyckeln, frågan eller ett dokument har tecken som inte går att skicka` |
| The document ID of a hit cannot be encoded | `search` | `Ett dokument har tecken som inte går att skicka` |
| The text of a document cannot be encoded | `embed` | the same |
| The ID of a document that some user may see cannot be encoded | `eval --answers` | the same |
| The ID of any document, or the text of a document that some user may see, cannot be encoded | `check_leaks.py` | `FEL ett dokument har tecken som inte går att skicka` |
| A username cannot be encoded | `check_leaks.py` | `FEL ett användarnamn har tecken som inte går att skicka` |
| A `case_id` cannot be encoded | `check_leaks.py` | `FEL ett case_id i data/eval.json har tecken som inte går att skicka` |
| `ANTHROPIC_API_KEY` has forbidden characters | `ask`, `eval --answers` | `Anropet till Claude misslyckades: nyckeln är tom eller har otillåtna tecken` |
| | `check_leaks.py --answers --live` | `FEL anropet till Claude misslyckades: nyckeln är tom eller har otillåtna tecken` |
| `.env` is a file that cannot be opened or is not UTF-8, or it has a NUL character in the name or the value of a variable that it sets | `embed`, `semantic`, `ask`, `eval` | `Filen '.env' kunde inte läsas.` |
| | `check_leaks.py` | `FEL filen '.env' kunde inte läsas` |
| `data/documents.json` is missing, cannot be read or is not JSON, or its documents or users are invalid | `check_leaks.py` | `FEL data/documents.json kunde inte läsas: <error>` |
| Data that the report cannot count | the report | `Rapporten kunde inte skapas: <error>` |
| A `company`, `last_modified` or `username` with too many nested lists or objects for Python to write as text, such as 50,000 | the report | `Rapporten kunde inte skapas: ett värde är för djupt nästlat` |
| The finished report cannot be encoded | the report | `Rapporten kunde inte skapas: den har tecken som inte går att skriva som UTF-8` |

`check_leaks.py` also takes only whole option names, as `eval` does.

**Values in an error:** when the program cannot use the documents, the users or the questions that it reads, the error can quote an ID, a username, a `case_id` or a position. If the value has a character that Python does not count as printable, such as a line break, the error writes it with Python's escapes, such as `\n`. If the text is then longer than 60 characters, `...` replaces the rest. This also holds for `Dokumenten kunde inte chunkas: <error>` and `Användarna kunde inte läsas: <error>` in `main.py`.

**Line breaks in the output:** an ID, a `case_id`, a username, the value of `--user` or a file name never splits a line that `main.py` or `check_leaks.py` prints. `write_line` writes every character that Python's `splitlines` splits at as an escape, such as `\n` or `\u2028`. The report does the same on every line, also in `reports/report.md`. All other characters are written as they are, and nothing is cut. A quote from `ask` keeps its line breaks. An argument that the command does not take, such as `embed --user`, is still printed as given in the usage error from `argparse`.

**Why:** a test of `main` on 2026-12-24 found input that gave a traceback, and input that was paid for before the error came. With `ANTHROPIC_API_KEY='stub anthropic'`, `ask` had one question embedded, and `eval --answers` and `check_leaks.py --answers --live` had 30 each. `check_leaks.py --a --l` started the paid check.

**The longest question:** `text-embedding-3-small` takes at most 8,192 tokens, according to [OpenAI's guide to embeddings](https://developers.openai.com/api/docs/guides/embeddings.md), read 2026-12-24. The program cannot count tokens, but a token is at least one byte. A question of at most 8,192 bytes is therefore never too long. The limit also stops some questions that OpenAI would take. For example, `å` is two bytes, so 4,097 of them are too many.

**Nothing to search:** when the user may see no chunk, `semantic` answers `0 träffar` and `ask` answers `Inget underlag för frågan`, with exit 0 and without a request. Before, both had the question embedded first.

**One hit:** `search` writes `1 träff`. Before, it wrote `1 träffar`.

**What does not stop a command:** a value that the command neither sends nor prints.
- `embed` and `eval` without `--answers` take a document ID that cannot be encoded, and both modes of `eval` take such a `case_id`.
- `search`, `semantic` and `ask` take a document that the user may not see, whatever characters it has. `search` also takes one that is not a hit.
- `check_leaks.py` is stricter. It prints the ID of a document without a marker, also when no user may see the document, so every ID must be possible to print.
- A folder named `.env` is ignored. So is a variable in `.env` that the environment already has, also when its value in `.env` has a NUL character.

**Behavior changes:**
- Much of the input in the table gave a traceback and exit 1 before, in some cases after a paid request.
- A blank or too long question was sent, and so was one in `data/eval.json`.
- `search` and `semantic` printed a document ID with a character from `\udc80` to `\udcff` as a single byte, with exit 0. Now they stop. `semantic` also stops when a document that the user may see has an ID that cannot be encoded, but is not a hit. Before, it answered.
- `eval --answers` stopped at a document ID that cannot be encoded only after the request to OpenAI, and also after calls to Claude when an earlier case had support without that ID. When no case had support with that ID, it finished with exit 0.
- `check_leaks.py` could pass with exit 0 although an ID or a `case_id` could not be encoded, because it did not print it. It could also pass with a character from `\udc80` to `\udcff` in a username, and it printed that character as a single byte.
- `check_leaks.py` now reads the users with `load_users`, as `main.py` does. A `username` that is `null`, empty or a number stops it, and so does a `groups` that is not a list of strings.
- The report stops when `documents`, `users`, `groups` or `classifications` is not a list. Before, this input also gave a report:
  - An empty string or object for `documents` or `users`.
  - An object for `groups` or `classifications`. The report listed a group or a classification of a document as unknown when the object did not have it as a key.
  - A string for `groups` or `classifications`, when the values to look up in it were strings. The report listed a value as unknown when the string did not contain it.
  - Any value for `groups` or `classifications`, when no document had a value to look up.
- The report stops when `groups` for a user is `null`, a number, `true` or `false`. Before, it gave a report when there was no document.
- The report stops when `groups` for a user or `allowed_groups` for a document has a list or an object in it. Before, it gave a report with such a `groups` when there was no document, and with such an `allowed_groups` when there was no user.
- The report also stops when either field is a string, an object, or a list with a number in it, as `search` does. Before, it read the string `"hr"` as the groups `h` and `r`, used the keys of an object as groups, and listed a number in `allowed_groups` as an unknown group. A field that is missing or is an empty list still gives a report. It lists such a document under `Tom behörighetslista`.
- The report can now be saved when an ID that cannot be encoded is only in the line `Dokumenten kunde inte chunkas: <error>`, because the error escapes it. One such input is the ID `a\ud800b` with `size_kb` that is `null`. Before, it gave a traceback.
- `ask` and `eval --answers` report a wrong key for Claude before they read the documents, the questions, the cache or `reports/eval.md`. `check_leaks.py --answers --live` reports it before the ordinary check, whose lines it then no longer prints.
- When the user may see no chunk, the form of `OPENAI_API_KEY` is not checked, because the key is not used. The key must still be there.
- An error quoted the whole value as it was. With 1,000 line breaks in a username and `groups` that is `null`, `main.py search` wrote 1,001 lines.
- An ID, a `case_id`, a username, the value of `--user` or a file name with a line break was printed as it was, on several lines.
- `check_leaks.py` with `--h`, `--he` or `--hel` now exits with 2. Before, it showed the help. `-h` and `--help` are as before.

**Alternatives:**
- Check the characters in `load_documents` and `load_users`. Rejected, because one hidden document would then stop every user's search.
- Count the tokens with OpenAI's tokenizer. Rejected, because it is one more dependency, and it only helps for questions with more than 8,192 bytes and at most 8,192 tokens.

**Check:** `scripts/lock_mutants.sh` has a mutant for each kind of error in the table. It also has mutants for a key or a document ID that is checked only after a paid request, for the request when there is nothing to search, for the shortened options and for each place where an error quotes a value. The tests with `before_any_request` in the name in `tests/test_cli.py` and `tests/test_check_leaks.py` lock the text, the exit code and that nothing is sent. `test_an_error_quotes_a_value_on_one_short_line` in `tests/test_models.py` locks how a value is quoted. In `tests/test_malformed_input.py`, `test_malformed_input_gives_no_traceback` tries every command with each malformed input, and `test_a_line_break_in_a_name_is_printed_as_its_escape` compares the output of every command with and without line breaks in the names.

## 2026-12-24: The log does not repeat what the server answers

**Decision:** `src/permission_aware_rag/__init__.py` puts a filter on the loggers `httpx` and `httpcore.http11`. Only records whose text starts with `send_request_` pass, and they describe the request. No record about the answer passes.

**Why:** a server can repeat the key in its answer. httpx writes the status line at level INFO, for example `HTTP Request: POST https://api.anthropic.com/v1/messages "HTTP/1.1 401 Bad <key>"`. httpcore writes the status line and all headers at level DEBUG, and the text it could not read when a status line, a header or a chunk is broken. That happened in both API clients. The logs of the LLM client are to contain only the status and fixed texts. No command turns the log on, so the key showed only for someone who turned it on in Python.

**Why an allowed form:** a record about the answer that httpcore renames or adds to the logger `httpcore.http11` is dropped too. A list of forbidden records would let it through.

**Behavior change:** httpx's line `HTTP Request: ...` is gone from the log, also for a normal answer, and so are httpcore's lines about the answer. The filter applies to the whole Python process that imports the package.

**Alternatives:**
- Raise the level of the two loggers to WARNING. Rejected, because the key is back as soon as someone turns the log on by name, with `getLogger("httpx").setLevel(...)` or `dictConfig`.
- Replace the key in the record. Rejected for the same reason as for `error.code` above: a fragment of the key is not caught.
- Remove the status text in an httpx transport. Rejected, because httpcore writes its lines before the transport gets the answer.

**Check:** `test_a_key_that_the_server_repeats_outside_the_body_is_not_shown` in `tests/test_key_handling.py` lets httpcore run on a fake network, with the key in five places in the answer, for both clients. Three mutants in `scripts/lock_mutants.sh` lock the two loggers and that the filter holds when the log is turned on by name.

## 2026-12-24: `embed` and `eval` check that they can save before the paid calls

**Decision:** `embed` checks that it can save the cache before the first request, and both modes of `eval` check that they can save `reports/eval.md`. If the check fails, the exit code is 1 and nothing is sent:

| Command | Text on stderr |
| --- | --- |
| `embed` | `Embedding misslyckades: cachen '<path>' kunde inte skrivas` |
| `eval` and `eval --answers` | `Filen 'reports/eval.md' kunde inte skrivas.` |

`embed` makes the check only when a vector is missing. A full cache in a folder without write permission is still enough for it.

**Why:** a file that was missing counted as a file that could be saved. When `.cache` or `reports` links to a missing folder, reading the file gives the same error as a missing file. `embed` then paid for one batch, and `eval --answers` for every call, before the save gave a traceback. A folder without write permission did the same.

**What the check does:** it makes the unfinished file with the same function as the save, and then removes it instead of replacing the saved file. `eval` makes that file in a temporary folder, so its check also puts the file in `reports/` under a new name for a moment. The check also asks the system to replace the saved file with itself. On macOS that finds a file that is locked in Finder.

**The name of a new file:** `make_new_file_beside` in `files.py` makes the new file next to the saved one. Its name is the name of the saved file, a dot and three random characters, such as `embeddings.json.3fa`. That is as long as the earlier `embeddings.json.tmp`, so a save works in the same deep folders as before. The system refuses when the name is taken. The program then draws another name, a fixed number of times. After the replacement the name is free for another run, so the save does not delete it.

**What the name does not prevent:** an exclusive create shows only that nobody has the file yet. If two callers of `save_cache` choose the names `v` and `v.3fa` in one folder, a save of `v` can draw the name of the other, in 1 of 4,096 draws. If the other cache is new and is saved at the same moment, it is lost, and `v` can get its vectors. Before, `v` and `v.tmp` could collide in that way on every save. The program itself has one cache, `embeddings.json`.

**A hard link in the check of `eval`:** a hard link fails at a name that is taken, and `Path.replace` overwrites what is there. Where the link cannot be made, for example on exFAT, the check makes an ordinary file instead.

**A new file for each save of the cache:** `save_cache` writes to a new file next to `embeddings.json`, through the handle that made it, and then replaces `embeddings.json`. Before, every save went through `embeddings.json.tmp`. A link or a file without write permission at that name could stop the save, and two `embed` at the same time took the file from each other. `eval` and the report already had a temporary folder for each save. An `embeddings.json.tmp` from an earlier version is no longer used. You can delete it.

**A folder that is there:** `make_folder_if_missing` in `files.py` does not use `mkdir(exist_ok=True)`, which asks for the attributes of the folder. An access list on the parent can hide them in a new folder. The check then made the folder, and the first save after it failed.

**What the check cannot see:** a disk that gets full, or a permission that is removed, after the check. A disk with too little space for the whole file passes the check too, because the check writes almost nothing. When the save fails after the check, it gives the same text and exit 1, but the calls before it are paid for. `embed` keeps the vectors that it had saved. `eval` has printed its shares.

**The text around a section stays as it is:** `eval` replaces only the lines of its own section in `reports/eval.md`. Before, CRLF became LF, and extra blank lines around the section and at the start and end of the file were removed. So was a final line break. The new section gets the first line break in the file. A new file gets the line break of the system, as before.

**Side effect:** a run that passes the check and then fails at a request leaves an empty `.cache/` or `reports/` if the folder was missing. If an access list denies delete on new files in the folder, each stopped run leaves what the check made there. An `embed` that is killed in the middle of a save leaves its unfinished file in `.cache/`. You can delete such files. Their names start with the name of the saved file.

**Alternatives:**
- One function that saves both files, through a new file next to each. Rejected, because an access list on `reports/` can deny delete on new files. That save then fails, and the save through a temporary folder works.
- An ordinary file in the check of `eval` on every file system. Rejected, because an access list on `reports/` can deny delete on new files. The check then stops `eval`, and the save works.
- The fixed name `embeddings.json.tmp`, with a check that opens that file. Rejected, because the check then changed what the save met. With `umask 200` and a link to a missing file at that name, the check made the file and the save could not open it.
- A name of only random characters, as long as the real one. Rejected, because it can be the name of another cache in the folder. With `v` and `a` that was so in 256 of 4,096 draws.
- A check that does not make the file in the same way as the save. Rejected, because the check and the save gave different answers. With `umask 200` it let `eval` pay for every call, and it stopped `embed` at an `embeddings.json.tmp` with mode 200, which the save could write to.
- `os.access`. Rejected, because it says no to a file with mode 400, and the save can replace such a file.
- A real save of the old text before the requests. Rejected, because it replaces the file also in a run that then fails.

**Check:** `test_a_cache_that_cannot_be_saved_stops_embed_before_any_request` in `tests/test_embeddings.py` and `test_a_measurement_that_cannot_be_saved_stops_eval_before_any_request` in `tests/test_eval_command.py` lock the text and that nothing is sent. `test_what_an_older_version_left_at_its_temporary_file_does_not_matter` and `test_two_saves_at_the_same_time_both_succeed` in `tests/test_embeddings.py` lock that each save of the cache has a file of its own. `test_embed_leaves_a_file_that_was_there` in the same file and `test_the_check_of_eval_leaves_a_file_that_was_there` in `tests/test_eval_command.py` lock that a file at a drawn name stays. `test_embed_leaves_the_caches_that_other_runs_save_meanwhile` in `tests/test_embeddings.py` locks that a save leaves caches with other names alone. `test_the_bytes_outside_its_own_section_stay_in_the_saved_file` in `tests/test_eval_command.py` compares the bytes, with LF and with CRLF. The mutant `eval-unwritable-saved-file-exits-zero` in `scripts/lock_mutants.sh` locks the exit code.

## 2026-12-24: The reports are saved in the repository

**Decision:** the report and both modes of `eval` save in the folder `reports/` next to `main.py`, whatever folder the program is started from. The cache and `data/eval.json` already followed `main.py`.

**Why:** the path was relative to the working directory. A run from another folder that has a `reports/report.md` or a `reports/eval.md` of its own replaced the first and changed the second, with exit 0 and no message.

**A failed save gives a short error:** if the report cannot be saved, it is still printed on stdout. Then `Filen 'reports/report.md' kunde inte skrivas.` goes to stderr and the exit code is 1. Before, it gave a traceback. The report sends nothing, so it needs no check in advance. `eval` gives the same text for `reports/eval.md`.

**Behavior change:** a run from another folder no longer makes a `reports/` there. The place cannot be chosen.

**Check:** `test_reports_are_saved_in_the_repository_whatever_the_working_directory` and `test_a_report_that_cannot_be_saved_is_printed_and_exits_with_one` in `tests/test_cli.py`. The tests run a copy of `main.py`, so that they do not write in the `reports/` that is checked in. The mutants `reports-in-working-directory` and `failed-save-exits-zero` in `scripts/lock_mutants.sh` lock the place and the exit code.
