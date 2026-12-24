#!/usr/bin/env bash
set -euo pipefail

usage="usage: scripts/lock_mutants.sh <ref>..."
if [ "$#" -lt 1 ]; then
    printf '%s\n' "$usage" >&2
    exit 2
fi

repo="$(git rev-parse --show-toplevel)"
python="$repo/.venv/bin/python"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
jobs="$(nproc 2>/dev/null || printf '4')"

(cd "$repo" && uv sync --locked --quiet)

I=src/permission_aware_rag/__init__.py
E=src/permission_aware_rag/embeddings.py
F=src/permission_aware_rag/files.py
L=src/permission_aware_rag/llm.py
D=src/permission_aware_rag/models.py
M=main.py
C=check_leaks.py

mutants=(
    "key-in-retry-line|$E|misslyckades: {last_failure}\",|misslyckades: {last_failure} {headers}\","
    "key-in-give-up|$E|försök: {last_failure}\"|försök: {last_failure} {api_key}\""
    "key-in-aborted-call|$E|anropet avbröts med {type(error).__name__}|anropet avbröts med {type(error).__name__} {api_key}"
    "key-as-error-code|$E|    return HIDDEN_CODE|    return str(code)"
    "error-code-unchecked|$E|isinstance(code, str) and ERROR_CODE_SHAPE.fullmatch(code)|isinstance(code, str)"
    "falsy-error-code-is-none|$E|    if code is None:
        return None|    if not code:
        return None"
    "empty-error-code-shown|$E|[a-z0-9_]{1,64}|[a-z0-9_]{0,64}"
    "number-error-code-shown|$E|isinstance(code, str) and ERROR_CODE_SHAPE.fullmatch(code)|ERROR_CODE_SHAPE.fullmatch(code := str(code))"
    "key-in-log|$E|    body = {\"model\": model|    __import__(\"logging\").getLogger(__name__).warning(api_key)
    body = {\"model\": model"
    "answer-in-httpx-log|$I|(\"httpx\", \"httpcore.http11\")|(\"httpcore.http11\",)"
    "answer-in-httpcore-log|$I|(\"httpx\", \"httpcore.http11\")|(\"httpx\",)"
    "answer-in-log-turned-on-by-name|$I|addFilter(_is_httpcore_send_record)|setLevel(logging.WARNING)"
    "key-on-embed-stdout|$M|write_line(f\"Modell: {EMBEDDING_MODEL}\")|write_line(f\"Modell: {EMBEDDING_MODEL} {api_key}\")"
    "key-on-semantic-stdout|$M|{chunk.chunk_id}  {excerpt}\")|{chunk.chunk_id}  {excerpt} {api_key}\")"
    "key-on-eval-stdout|$M|    write_text(with_section(\"\", section))|    write_text(with_section(\"\", section) + openai_key)"
    "dotenv-key-on-main-stderr|$M|    load_dotenv()|    load_dotenv() and write_line(os.environ[\"OPENAI_API_KEY\"], sys.stderr)"
    "dotenv-key-on-leak-check-stdout|$C|    load_dotenv(Path(__file__).parent / \".env\")|    load_dotenv(Path(__file__).parent / \".env\") and write_line(os.environ[\"OPENAI_API_KEY\"])"
    "key-on-leak-check-stdout|$C|        cache = load_cache(CACHE_PATH)|        write_line(api_key)
        cache = load_cache(CACHE_PATH)"
    "wrong-host|$E|\"https://api.openai.com/v1/embeddings\"|\"https://api.openai.com.example/v1/embeddings\""
    "wrong-host-on-retry|$E|                OPENAI_EMBEDDINGS_URL, headers=headers,|                OPENAI_EMBEDDINGS_URL if attempt == 1 else \"http://api.openai.com/v1/embeddings\", headers=headers,"
    "key-lowercased-in-header|$E|f\"Bearer {api_key}\"|f\"Bearer {api_key.lower()}\""
    "key-changed-on-retry|$E|OPENAI_EMBEDDINGS_URL, headers=headers,|OPENAI_EMBEDDINGS_URL, headers=headers if attempt == 1 else {\"Authorization\": f\"Bearer {api_key[:-1]}\"},"
    "illegal-key-shown|$E|        msg = \"nyckeln är tom eller har otillåtna tecken\"|        msg = f\"nyckeln {api_key} har otillåtna tecken\""
    "illegal-key-reaches-httpcore|$E|KEY_SHAPE.fullmatch(api_key)|KEY_SHAPE.match(api_key)"
    "wrong-host-after-timeout|$E|                OPENAI_EMBEDDINGS_URL, headers=headers,|                OPENAI_EMBEDDINGS_URL if last_failure != \"ReadTimeout\" else \"https://api.openai.com.example/v1/embeddings\", headers=headers,"
    "key-changed-after-timeout|$E|OPENAI_EMBEDDINGS_URL, headers=headers,|OPENAI_EMBEDDINGS_URL, headers=headers if last_failure != \"ReadTimeout\" else {\"Authorization\": f\"Bearer {api_key[:-1]}\"},"
    "wrong-host-after-429|$E|                OPENAI_EMBEDDINGS_URL, headers=headers,|                OPENAI_EMBEDDINGS_URL if \"429\" not in str(last_failure) else \"https://api.openai.com.example/v1/embeddings\", headers=headers,"
    "key-dropped-after-429|$E|OPENAI_EMBEDDINGS_URL, headers=headers,|OPENAI_EMBEDDINGS_URL, headers=headers if \"429\" not in str(last_failure) else {},"
    "wrong-host-after-no-answer|$E|                OPENAI_EMBEDDINGS_URL, headers=headers,|                OPENAI_EMBEDDINGS_URL if last_failure != \"RemoteProtocolError\" else \"https://api.openai.com.example/v1/embeddings\", headers=headers,"
    "key-dropped-after-no-answer|$E|OPENAI_EMBEDDINGS_URL, headers=headers,|OPENAI_EMBEDDINGS_URL, headers=headers if last_failure != \"RemoteProtocolError\" else {},"
    "body-in-traceback|$E|fel form ({error.error_count()} fel)\"
        raise EmbeddingError(msg) from None|fel form ({error.error_count()} fel)\"
        raise EmbeddingError(msg)"
    "key-stripped-in-main|$M|    api_key = os.environ.get(name)|    api_key = (os.environ.get(name) or \"\").strip()"
    "key-stripped-in-leak-check|$C|    api_key = os.environ.get(name)|    api_key = (os.environ.get(name) or \"\").strip()"
    "key-stripped-for-embed|$M|[chunk.text for chunk in chunks], api_key, CACHE_PATH,|[chunk.text for chunk in chunks], api_key.strip(), CACHE_PATH,"
    "key-stripped-for-semantic-query|$M|embed_query(query, api_key)|embed_query(query, api_key.strip())"
    "key-stripped-for-eval-queries|$M|[case.query for case in cases], openai_key,|[case.query for case in cases], openai_key.strip(),"
    "key-stripped-for-leak-check-queries|$C|embed_texts(queries, api_key)|embed_texts(queries, api_key.strip())"
    "main-cache-in-working-directory|$M|CACHE_PATH = Path(__file__).parent / \".cache\" / \"embeddings.json\"|CACHE_PATH = Path(\".cache\") / \"embeddings.json\""
    "leak-check-cache-in-working-directory|$C|CACHE_PATH = Path(__file__).parent / \".cache\" / \"embeddings.json\"|CACHE_PATH = Path(\".cache\") / \"embeddings.json\""
    "semantic-cache-in-working-directory|$M|groups, load_cache(CACHE_PATH))|groups, load_cache(Path(\".cache/embeddings.json\")))"
    "eval-cache-in-working-directory|$M|cache = load_cache(CACHE_PATH)|cache = load_cache(Path(\".cache/embeddings.json\"))"
    "reports-in-working-directory|$M|REPORTS = Path(__file__).parent / \"reports\"|REPORTS = Path(\"reports\")"
    "temporary-cache-file-in-working-directory|$F|new = path.with_name(f\"{path.name}.{uuid4().hex[:3]}\")|new = Path(f\"{path.name}.{uuid4().hex[:3]}\")"
    "fail-exits-two|$M|    write_line(message, sys.stderr)|    write_line(message, sys.stderr)
    sys.exit(2)"
    "unreadable-file-exits-zero|$M|    if data is None:|    if data is None and not sys.exit(0):"
    "negative-top-k-reaches-ranking|$M|args.top_k < 1:|args.top_k == 0:"
    "top-k-error-exits-one|$M|parser.error(\"--top-k måste vara minst 1\")|_fail(\"--top-k måste vara minst 1\")"
    "unchunkable-report-exits-three|$M|    _save_report(\"report.md\", lambda: text)|    _save_report(\"report.md\", lambda: text)
    if \"kunde inte chunkas\" in text:
        sys.exit(3)"
    "embed-chunk-failure-exits-zero|$M|    chunks = _chunks_or_exit(data)
    _check|    try:
        chunks = chunk_all(load_documents(data))
    except (ValueError, TypeError):
        sys.exit(0)
    _check"
    "semantic-chunk-failure-exits-zero|$M|    chunks = _chunks_or_exit(data)
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, api_key,|    try:
        chunks = chunk_all(load_documents(data))
    except (ValueError, TypeError):
        sys.exit(0)
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, api_key,"
    "unknown-user-exits-zero|$M|        _fail(f\"Okänd användare: {username}\")|        write_line(f\"Okänd användare: {username}\", sys.stderr)
        sys.exit(0)"
    "invalid-users-exits-zero|$M|        _fail(f\"Användarna kunde inte läsas: {error}\")|        write_line(f\"Användarna kunde inte läsas: {error}\", sys.stderr)
        sys.exit(0)"
    "unreadable-report-data-exits-zero|$M|        _fail(f\"Rapporten kunde inte skapas: {error}\")|        write_line(f\"Rapporten kunde inte skapas: {error}\", sys.stderr)
        sys.exit(0)"
    "too-deeply-nested-report-exits-zero|$M|        _fail(\"Rapporten kunde inte skapas: ett värde är för djupt nästlat\")|        write_line(\"Rapporten kunde inte skapas: ett värde är för djupt nästlat\", sys.stderr)
        sys.exit(0)"
    "unencodable-report-exits-zero|$M|        _fail(
            \"Rapporten kunde|        sys.exit(0)
        _fail(
            \"Rapporten kunde"
    "unreadable-dotenv-exits-zero|$M|        _fail(\"Filen '.env' kunde inte läsas.\")|        write_line(\"Filen '.env' kunde inte läsas.\", sys.stderr)
        sys.exit(0)"
    "missing-key-exits-zero|$M|        _fail(f\"{name} saknas i miljön eller .env\")|        write_line(f\"{name} saknas i miljön eller .env\", sys.stderr)
        sys.exit(0)"
    "embed-failure-exits-zero|$M|        _fail(f\"Embedding misslyckades: {error}\")

    dimensions|        write_line(f\"Embedding misslyckades: {error}\", sys.stderr)
        sys.exit(0)

    dimensions"
    "semantic-failure-exits-zero|$M|        _fail(f\"Embedding misslyckades: {error}\")
    return|        write_line(f\"Embedding misslyckades: {error}\", sys.stderr)
        sys.exit(0)
    return"
    "semantic-missing-vectors-exits-zero|$M|embed_query(query, api_key) if index else []
    except MissingVectorsError as error:
        _fail(str(error))|embed_query(query, api_key) if index else []
    except MissingVectorsError as error:
        write_line(str(error), sys.stderr)
        sys.exit(0)"
    "unusable-question-exits-zero|$M|        _fail(f\"Frågan {error}\")|        write_line(f\"Frågan {error}\", sys.stderr)
        sys.exit(0)"
    "nothing-to-search-is-paid-for|$M|embed_query(query, api_key) if index else []|embed_query(query, api_key)"
    "ask-key-on-stdout|$M|    write_line(f\"Tokens: {answer.input_tokens} in|    write_line(f\"{anthropic_key} Tokens: {answer.input_tokens} in"
    "ask-key-stripped|$M|    api_key = _api_key_or_exit(\"ANTHROPIC_API_KEY\")|    api_key = _api_key_or_exit(\"ANTHROPIC_API_KEY\").strip()"
    "ask-keys-swapped|$M|    openai_key = _api_key_or_exit(\"OPENAI_API_KEY\")
    anthropic_key = _anthropic_key_or_exit()
    chunks|    openai_key = _anthropic_key_or_exit()
    anthropic_key = _api_key_or_exit(\"OPENAI_API_KEY\")
    chunks"
    "ask-cache-in-working-directory|$M|    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, openai_key,|    globals()[\"CACHE_PATH\"] = Path(\".cache/embeddings.json\")
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, openai_key,"
    "ask-missing-key-exits-zero|$M|    anthropic_key = _anthropic_key_or_exit()
    chunks|    load_dotenv()
    if not os.environ.get(\"ANTHROPIC_API_KEY\"):
        write_line(\"ANTHROPIC_API_KEY saknas i miljön eller .env\", sys.stderr)
        sys.exit(0)
    anthropic_key = _anthropic_key_or_exit()
    chunks"
    "key-for-claude-checked-after-paid-calls|$M|    try:
        check_key(api_key)
    except LLMError as error:
        _fail(f\"Anropet till Claude misslyckades: {error}\")
    return|    return"
    "unusable-key-for-claude-exits-zero|$M|        check_key(api_key)
    except LLMError as error:
        _fail(f\"Anropet till Claude misslyckades: {error}\")|        check_key(api_key)
    except LLMError as error:
        write_line(f\"Anropet till Claude misslyckades: {error}\", sys.stderr)
        sys.exit(0)"
    "ask-chunk-failure-exits-zero|$M|    chunks = _chunks_or_exit(data)
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, openai_key,|    try:
        chunks = chunk_all(load_documents(data))
    except (ValueError, TypeError):
        sys.exit(0)
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, openai_key,"
    "ask-missing-vectors-exits-zero|$M|    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, openai_key,|    try:
        index_for_user(chunks, groups, load_cache(CACHE_PATH))
    except MissingVectorsError as error:
        write_line(str(error), sys.stderr)
        sys.exit(0)
    except UnicodeEncodeError:
        pass
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, openai_key,"
    "unsendable-input-exits-zero|$M|        _fail(\"Nyckeln, frågan eller ett dokument har tecken som inte går att skicka\")|        write_line(\"Nyckeln, frågan eller ett dokument har tecken som inte går att skicka\", sys.stderr)
        sys.exit(0)"
    "ask-no-support-exits-one|$M|        write_line(\"Inget underlag för frågan\")
        return|        write_line(\"Inget underlag för frågan\")
        sys.exit(1)"
    "ask-api-failure-exits-zero|$M|        return ask_model(query, support, api_key)
    except LLMError as error:
        _fail(f\"Anropet till Claude misslyckades: {error}\")|        return ask_model(query, support, api_key)
    except LLMError as error:
        write_line(f\"Anropet till Claude misslyckades: {error}\", sys.stderr)
        sys.exit(0)"
    "ask-rejected-answer-exits-one|$M|            code=2,|            code=1,"
    "eval-document-failure-exits-zero|$M|    documents = _documents_or_exit(data)
    groups_per_user|    try:
        documents = load_documents(data)
    except (ValueError, TypeError):
        sys.exit(0)
    groups_per_user"
    "eval-unreadable-questions-exits-zero|$M|        _fail(f\"Frågorna i data/eval.json kunde inte läsas: {error}\")|        write_line(f\"Frågorna i data/eval.json kunde inte läsas: {error}\", sys.stderr)
        sys.exit(0)"
    "eval-one-sided-questions-exits-zero|$M|    if visible != {True, False}:|    if visible != {True, False} and not sys.exit(0):"
    "eval-missing-vectors-exits-zero|$M|        return index_for_user(chunks, groups, cache)
    except MissingVectorsError as error:
        _fail(str(error))|        return index_for_user(chunks, groups, cache)
    except MissingVectorsError as error:
        write_line(str(error), sys.stderr)
        sys.exit(0)"
    "eval-embedding-failure-exits-zero|$M|        _fail(f\"Embedding misslyckades: {error}\")

    searches|        write_line(f\"Embedding misslyckades: {error}\", sys.stderr)
        sys.exit(0)

    searches"
    "eval-unreadable-saved-file-exits-zero|$M|        _fail(\"Filen 'reports/eval.md' kunde inte läsas.\")|        write_line(\"Filen 'reports/eval.md' kunde inte läsas.\", sys.stderr)
        sys.exit(0)"
    "eval-unwritable-saved-file-exits-zero|$M|        _fail(\"Filen 'reports/eval.md' kunde inte skrivas.\")|        write_line(\"Filen 'reports/eval.md' kunde inte skrivas.\", sys.stderr)
        sys.exit(0)"
    "failed-save-exits-zero|$M|        _fail(f\"Filen 'reports/{name}' kunde inte skrivas.\")|        write_line(f\"Filen 'reports/{name}' kunde inte skrivas.\", sys.stderr)
        sys.exit(0)"
    "eval-unsendable-document-exits-zero|$M|        _fail(\"Ett dokument har tecken som inte går att skicka\")|        write_line(\"Ett dokument har tecken som inte går att skicka\", sys.stderr)
        sys.exit(0)"
    "eval-answers-key-on-stdout|$M|    write_text(with_section(\"\", section))|    write_text(with_section(\"\", section) + (anthropic_key or \"\"))"
    "eval-answers-keys-swapped|$M|    _saved_evaluation_or_exit()
    documents|    if anthropic_key is not None:
        openai_key, anthropic_key = anthropic_key, openai_key
    _saved_evaluation_or_exit()
    documents"
    "eval-answers-missing-key-exits-zero|$M|    anthropic_key = _anthropic_key_or_exit() if answers else None|    load_dotenv()
    if answers and not os.environ.get(\"ANTHROPIC_API_KEY\"):
        write_line(\"ANTHROPIC_API_KEY saknas i miljön eller .env\", sys.stderr)
        sys.exit(0)
    anthropic_key = _anthropic_key_or_exit() if answers else None"
    "eval-answers-id-found-after-paid-calls|$M|        _check_sendable_or_exit(chunk.chunk_id for chunk in visible)|        pass"
    "eval-answers-failed-call-exits-zero|$M|        answer = _answer_or_exit(query, support, api_key)
    except RejectedAnswerError:
        return set()|        answer = ask_model(query, support, api_key)
    except LLMError as error:
        write_line(f\"Anropet till Claude misslyckades: {error}\", sys.stderr)
        sys.exit(0)
    except RejectedAnswerError:
        return set()"
    "leak-check-missing-key-exits-zero|$C|kan inte köras\")
        sys.exit(1)|kan inte köras\")
        sys.exit(0)"
    "leak-check-unreadable-dotenv-exits-zero|$C|        write_line(\"FEL filen '.env' kunde inte läsas\")
        sys.exit(1)|        write_line(\"FEL filen '.env' kunde inte läsas\")
        sys.exit(0)"
    "leak-check-unreadable-data-exits-zero|$C|documents.json kunde inte läsas: {error}\")
        sys.exit(1)|documents.json kunde inte läsas: {error}\")
        sys.exit(0)"
    "error-quotes-a-line-break|$D|    if not text.isprintable():|    if not text.isascii():"
    "error-quotes-a-long-value|$D|    if len(text) > MAX_QUOTED_CHARACTERS:|    if not text:"
    "error-quotes-the-whole-document-id|$D|({_quoted(doc_id)})|({doc_id})"
    "error-quotes-the-whole-username|$D|{where} ({_quoted(username)})|{where} ({username})"
    "error-quotes-the-whole-repeated-username|$D|users[{position}] ({_quoted(username)})|users[{position}] ({username})"
    "error-quotes-the-whole-case-id|$D|({_quoted(case_id)})|({case_id})"
    "error-quotes-the-whole-repeated-case-id|$D|({_quoted(case.case_id)})|({case.case_id})"
    "error-quotes-the-whole-id-that-is-found|$D|{_quoted(found_id)}|{found_id}"
    "error-quotes-the-whole-id-of-the-case|$D|{_quoted(document_id)}|{document_id}"
    "error-quotes-the-whole-position|$D|{_quoted(position)}|{position}"
    "leak-check-unsendable-data-exits-zero|$C|har tecken som inte går att skicka\")
        sys.exit(1)|har tecken som inte går att skicka\")
        sys.exit(0)"
    "leak-check-shortened-options|$C|        allow_abbrev=False,
|"
    "leak-check-api-failure-exits-zero|$C|embedding misslyckades: {error}\")
        sys.exit(1)|embedding misslyckades: {error}\")
        sys.exit(0)"
    "leak-check-missing-vectors-exits-zero|$C|        write_line(f\"FEL {error}\")
        sys.exit(1)|        write_line(f\"FEL {error}\")
        sys.exit(0)"
    "leak-check-unreadable-questions-exits-zero|$C|eval.json kunde inte läsas: {error}\")
        sys.exit(1)|eval.json kunde inte läsas: {error}\")
        sys.exit(0)"
    "leak-check-findings-exit-zero|$C|    if any_error:
        sys.exit(1)|    if any_error:
        sys.exit(0)"
    "leak-check-ignores-a-failing-user|$C|            any_error = True
|            any_error = False
"
    "leak-check-ignores-missing-markers|$C|        any_error = True
        write_line(f\"FEL mark|        write_line(f\"FEL mark"
    "leak-check-ignores-unknown-verified-users|$C|        any_error = True
        write_line(f\"FEL facit|        write_line(f\"FEL facit"
    "leak-check-answers-without-live|$C|    if options.answers != options.live:|    if options.live and not options.answers:"
    "leak-check-lone-option-exits-one|$C|        parser.error(\"--answers och --live måste anges tillsammans\")|        sys.exit(1)"
    "leak-check-answers-key-on-stdout|$C|    write_line(\"Svar på frågor om dolda dokument:\")|    write_line(api_key)
    write_line(\"Svar på frågor om dolda dokument:\")"
    "leak-check-answers-key-stripped|$C|\"kontroll av svaren\")|\"kontroll av svaren\").strip()"
    "leak-check-answers-keys-swapped|$C|    indexes, query_vectors = _indexes|    if anthropic_key is not None:
        openai_key, anthropic_key = anthropic_key, openai_key
    indexes, query_vectors = _indexes"
    "leak-check-answers-missing-key-exits-zero|$C|    api_key = _api_key_or_exit(\"ANTHROPIC_API_KEY\", \"kontroll av svaren\")|    api_key = os.environ.get(\"ANTHROPIC_API_KEY\") or \"\"
    if not api_key:
        write_line(\"FEL ANTHROPIC_API_KEY saknas, kontroll av svaren kan inte köras\")
        sys.exit(0)"
    "leak-check-unusable-key-for-claude-exits-zero|$C|Claude misslyckades: {error}\")
        sys.exit(1)|Claude misslyckades: {error}\")
        sys.exit(0)"
    "leak-check-answers-failed-call-exits-zero|$C|misslyckades: {error}\")
            return True|misslyckades: {error}\")
            return False"
    "leak-check-answers-leak-exits-zero|$C|    return any(review.findings for review in reviews)|    return False"
    "leak-check-answers-incomplete-forced-case-exits-zero|$C|            review.findings.append(f\"ofullständigt|            write_line(f\"ofullständigt"
    "leak-check-answers-no-forced-case-exits-zero|$C|tvingat fall\")
        return True|tvingat fall\")
        return False"
    "transient-429-with-a-hidden-code-fails|$E|code in PERMANENT_429_CODES:|(code in PERMANENT_429_CODES or code == HIDDEN_CODE):"
    "llm-key-in-retry-line|$L|misslyckades: {last_failure}\",|misslyckades: {last_failure} {headers}\","
    "llm-key-in-give-up|$L|försök: {last_failure}\"|försök: {last_failure} {api_key}\""
    "llm-body-in-failure|$L|    failure = f\"status {response.status_code}\"|    failure = f\"status {response.status_code} {body}\""
    "llm-body-in-wrong-shape|$L|raise _wrong_shape(response) from None|raise LLMError(f\"{_wrong_shape(response)} {body}\") from None"
    "llm-body-in-traceback|$L|raise _wrong_shape(response) from None|raise _wrong_shape(response)"
    "llm-transport-error-shown|$L|        except httpx.RequestError:
            last_failure = \"transportfel\"|        except httpx.RequestError as error:
            last_failure = str(error)"
    "llm-illegal-key-shown|$L|        msg = \"nyckeln är tom eller har otillåtna tecken\"|        msg = f\"nyckeln {api_key} har otillåtna tecken\""
    "llm-illegal-key-reaches-httpcore|$L|KEY_SHAPE.fullmatch(api_key)|KEY_SHAPE.match(api_key)"
    "llm-key-in-log|$L|    last_failure = None
|    last_failure = None
    __import__(\"logging\").getLogger(__name__).warning(api_key)
"
    "llm-wrong-host|$L|\"https://api.anthropic.com/v1/messages\"|\"https://api.anthropic.com.example/v1/messages\""
    "llm-wrong-host-on-retry|$L|                ANTHROPIC_MESSAGES_URL,|                ANTHROPIC_MESSAGES_URL if attempt == 1 else \"http://api.anthropic.com/v1/messages\","
    "llm-key-lowercased-in-header|$L|f\"Bearer {api_key}\"|f\"Bearer {api_key.lower()}\""
    "llm-key-changed-on-retry|$L|                headers=headers,|                headers=headers if attempt == 1 else {**headers, \"Authorization\": f\"Bearer {api_key[:-1]}\"},"
)

apply_mutant() {
    local tree="$1" file="$2" old="$3" new="$4"
    local text rest
    text="$(cat "$tree/$file"; printf 'x')"
    text="${text%x}"
    if [[ "$text" != *"$old"* ]]; then
        printf 'mutant does not apply to %s: %s\n' "$file" "$old" >&2
        return 1
    fi
    rest="${text#*"$old"}"
    if [[ "$rest" == *"$old"* ]]; then
        printf 'mutant matches %s more than once: %s\n' "$file" "$old" >&2
        return 1
    fi
    printf '%s' "${text%%"$old"*}$new$rest" > "$tree/$file"
}

run_tests() {
    local tree="$1"
    (cd "$tree" && env -u OPENAI_API_KEY PYTHONPATH="$tree/src:$tree" \
        PYTHONDONTWRITEBYTECODE=1 "$python" -m pytest -x -q -p no:cacheprovider \
        --junitxml="$tree/.junit.xml" > "$tree/.pytest.log" 2>&1)
}

judge() {
    local side="$1" index="$2"
    local spec="${mutants[$index]}"
    local rest="${spec#*|}"
    local file="${rest%%|*}"
    rest="${rest#*|}"
    local old="${rest%%|*}" new="${rest#*|}"
    local tree="$work/$side/mutant-$index"
    cp -R "$work/$side/app" "$tree"
    apply_mutant "$tree" "$file" "$old" "$new" || { printf 'stale\n' > "$work/$side/result-$index"; return 0; }
    if ! "$python" -m py_compile "$tree/$file" 2> /dev/null; then
        printf 'broken\n' > "$work/$side/result-$index"
        return 0
    fi
    if run_tests "$tree"; then
        printf 'SURVIVED\n' > "$work/$side/result-$index"
    elif grep -qE '<failure message="(assert |AssertionError|Failed: )' "$tree/.junit.xml" 2> /dev/null \
        && ! grep -q '<error ' "$tree/.junit.xml"; then
        printf 'killed\n' > "$work/$side/result-$index"
    else
        printf 'other-failure\n' > "$work/$side/result-$index"
    fi
    rm -rf "$tree"
}

sides=()
for ref in "$@"; do
    side="side-${#sides[@]}"
    sides+=("$side")
    mkdir -p "$work/$side/app"
    git -C "$repo" archive "$ref" | tar -xf - -C "$work/$side/app"
    git -C "$repo" rev-parse "$ref" > "$work/$side/sha"
    if ! run_tests "$work/$side/app"; then
        printf 'the tests fail at %s without a mutant\n' "$ref" >&2
        cat "$work/$side/app/.pytest.log" >&2
        exit 1
    fi
    grep -E '^[0-9]+ passed' "$work/$side/app/.pytest.log" | sed 's/ in .*//' > "$work/$side/count"
done

export -f apply_mutant run_tests judge
export work python
for side in "${sides[@]}"; do
    for index in "${!mutants[@]}"; do
        printf '%s %s\n' "$side" "$index"
    done
done | MUTANTS="$(declare -p mutants)" xargs -P "$jobs" -n 2 bash -c 'eval "$MUTANTS"; judge "$1" "$2"' judge

header="mutant"
for position in "${!sides[@]}"; do
    header+="	$(cut -c1-7 "$work/${sides[$position]}/sha")"
done
printf '%s\n' "$header"
failed=0
last="${sides[${#sides[@]} - 1]}"
for index in "${!mutants[@]}"; do
    row="${mutants[$index]%%|*}"
    for side in "${sides[@]}"; do
        row+="	$(cat "$work/$side/result-$index")"
    done
    printf '%s\n' "$row"
    if [ "$(cat "$work/$last/result-$index")" != killed ]; then
        failed=1
    fi
done
for side in "${sides[@]}"; do
    printf '%s %s: %s of %s mutants killed, tests %s\n' "$side" "$(cat "$work/$side/sha")" \
        "$(grep -c '^killed$' "$work"/"$side"/result-* | awk -F: '{ sum += $2 } END { print sum }')" \
        "${#mutants[@]}" "$(cat "$work/$side/count")"
done
if [ "$failed" -ne 0 ]; then
    printf 'LOCK WEAK: a mutant survives or does not apply at %s\n' "$(cat "$work/$last/sha")"
    exit 1
fi
printf 'LOCK HOLDS at %s\n' "$(cat "$work/$last/sha")"
