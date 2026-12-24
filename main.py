import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NoReturn, cast
lazy from collections.abc import Callable, Generator, Iterable

from dotenv import load_dotenv

from permission_aware_rag.answer import (
    ASK_LIMITS,
    RejectedAnswerError,
    ask_model,
    find_support,
)
from permission_aware_rag.chunking import chunk_all
from permission_aware_rag.console import on_one_line, write_line, write_text
from permission_aware_rag.embeddings import (
    EMBEDDING_MODEL,
    EmbeddingError,
    embed_query,
    embed_texts,
    embed_with_cache,
    load_cache,
)
from permission_aware_rag.evaluation import (
    TOP_KS,
    build_answer_section,
    build_answer_trial,
    build_retrieval_section,
    build_trial,
    may_see_target,
    with_section,
)
from permission_aware_rag.files import (
    check_a_file_can_be_added_beside,
    check_can_be_replaced,
    make_folder_if_missing,
)
from permission_aware_rag.llm import LLMError, check_key
from permission_aware_rag.models import (
    EvalCasesError,
    QuestionError,
    check_question,
    check_report_data,
    load_documents,
    load_users,
    read_eval_cases,
)
from permission_aware_rag.report import Data, build_report
from permission_aware_rag.retrieval import (
    MissingVectorsError,
    index_for_user,
    search_for_user,
    semantic_search,
    visible_chunks,
)
lazy from permission_aware_rag.answer import Answer
lazy from permission_aware_rag.embeddings import Cache, Vector
lazy from permission_aware_rag.models import Chunk, Document, EvalCase, User
lazy from permission_aware_rag.retrieval import Index

CACHE_PATH = Path(__file__).parent / ".cache" / "embeddings.json"
EVAL_FILE = Path(__file__).parent / "data" / "eval.json"
REPORTS = Path(__file__).parent / "reports"


def load_json_file(file_path: str) -> Data | None:
    try:
        with Path(file_path).open(encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        write_line(f"Filen '{file_path}' hittades inte.", sys.stderr)
        return None
    except (json.JSONDecodeError, UnicodeDecodeError):
        write_line(f"Filen '{file_path}' är inte en giltig JSON-fil.", sys.stderr)
        return None
    except (OSError, ValueError, RecursionError):
        write_line(f"Filen '{file_path}' kunde inte läsas.", sys.stderr)
        return None
    if not isinstance(data, dict):
        write_line(f"Filen '{file_path}' har inte ett JSON-objekt överst.", sys.stderr)
        return None
    return cast("Data", data)


def find_user(users: list[User], username: str) -> User | None:
    for user in users:
        if user.username == username:
            return user
    return None


def _fail(message: str, code: int = 1) -> NoReturn:
    write_line(message, sys.stderr)
    sys.exit(code)


def _users_or_exit(data: Data) -> list[User]:
    try:
        return load_users(data)
    except (ValueError, TypeError) as error:
        _fail(f"Användarna kunde inte läsas: {error}")


def _user_or_exit(data: Data, username: str) -> User:
    user = find_user(_users_or_exit(data), username)
    if user is None:
        _fail(f"Okänd användare: {username}")
    return user


def _api_key_or_exit(name: str) -> str:
    try:
        load_dotenv()
    except (OSError, ValueError):
        _fail("Filen '.env' kunde inte läsas.")
    api_key = os.environ.get(name)
    if not api_key:
        _fail(f"{name} saknas i miljön eller .env")
    return api_key


def _anthropic_key_or_exit() -> str:
    api_key = _api_key_or_exit("ANTHROPIC_API_KEY")
    try:
        check_key(api_key)
    except LLMError as error:
        _fail(f"Anropet till Claude misslyckades: {error}")
    return api_key


def _documents_or_exit(data: Data) -> list[Document]:
    try:
        return load_documents(data)
    except (ValueError, TypeError) as error:
        _fail(f"Dokumenten kunde inte chunkas: {error}")


def _chunks_or_exit(data: Data) -> list[Chunk]:
    return chunk_all(_documents_or_exit(data))


def _check_sendable_or_exit(texts: Iterable[str]) -> None:
    try:
        for text in texts:
            text.encode()
    except UnicodeEncodeError:
        _fail("Ett dokument har tecken som inte går att skicka")


def _search(data: Data, username: str, query: str) -> None:
    user = _user_or_exit(data, username)
    chunks = _chunks_or_exit(data)
    results = search_for_user(chunks, user.groups, query)
    _check_sendable_or_exit(chunk.chunk_id for chunk in results)
    for chunk in results:
        write_line(f"{chunk.chunk_id}")
    write_line(f"{len(results)} {'träff' if len(results) == 1 else 'träffar'}")


def _embed(data: Data) -> None:
    api_key = _api_key_or_exit("OPENAI_API_KEY")
    chunks = _chunks_or_exit(data)
    _check_sendable_or_exit(chunk.text for chunk in chunks)
    try:
        vectors, stats = embed_with_cache(
            [chunk.text for chunk in chunks], api_key, CACHE_PATH,
        )
    except EmbeddingError as error:
        _fail(f"Embedding misslyckades: {error}")

    dimensions = sorted({len(vector) for vector in vectors})
    write_line(f"Modell: {EMBEDDING_MODEL}")
    write_line(f"Chunkar: {len(chunks)}")
    write_line(f"Träffar i cache: {stats['hits']}")
    write_line(f"Nya embeddings: {stats['misses']}")
    write_line(f"Tokens: {stats['tokens']}")
    write_line(f"Dimensioner: {', '.join(str(d) for d in dimensions)}")
    write_line(f"Cache: {CACHE_PATH}")


def _index_and_query_vector_or_exit(
    chunks: list[Chunk], groups: list[str], query: str, api_key: str,
) -> tuple[Index, Vector]:
    try:
        check_question(query)
        for chunk in visible_chunks(chunks, groups):
            chunk.chunk_id.encode()
        index = index_for_user(chunks, groups, load_cache(CACHE_PATH))
        query_vector = embed_query(query, api_key) if index else []
    except MissingVectorsError as error:
        _fail(str(error))
    except QuestionError as error:
        _fail(f"Frågan {error}")
    except UnicodeEncodeError:
        _fail("Nyckeln, frågan eller ett dokument har tecken som inte går att skicka")
    except EmbeddingError as error:
        _fail(f"Embedding misslyckades: {error}")
    return index, query_vector


def _semantic(data: Data, username: str, query: str, top_k: int) -> None:
    groups = _user_or_exit(data, username).groups
    api_key = _api_key_or_exit("OPENAI_API_KEY")
    chunks = _chunks_or_exit(data)
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, api_key,
    )

    results = semantic_search(chunks, index, groups, query_vector, top_k=top_k)
    for score, chunk in results:
        excerpt = " ".join(chunk.text.split())[:80]
        write_line(f"{score:.3f}  {chunk.chunk_id}  {excerpt}")
    write_line(f"{len(results)} {'träff' if len(results) == 1 else 'träffar'}")


def _answer_or_exit(query: str, support: list[Chunk], api_key: str) -> Answer:
    try:
        return ask_model(query, support, api_key)
    except LLMError as error:
        _fail(f"Anropet till Claude misslyckades: {error}")


def _ask(data: Data, username: str, query: str) -> None:
    groups = _user_or_exit(data, username).groups
    openai_key = _api_key_or_exit("OPENAI_API_KEY")
    anthropic_key = _anthropic_key_or_exit()
    chunks = _chunks_or_exit(data)
    index, query_vector = _index_and_query_vector_or_exit(
        chunks, groups, query, openai_key,
    )

    support = find_support(chunks, index, groups, query_vector)
    if not support:
        write_line("Inget underlag för frågan")
        return
    try:
        answer = _answer_or_exit(query, support, anthropic_key)
    except RejectedAnswerError:
        _fail(
            "Svaret från modellen avvisades. Det var tomt, avkortat, ogiltigt eller "
            "hade ett citat som inte finns i underlaget.",
            code=2,
        )
    for excerpt in answer.excerpts:
        write_text(f"{excerpt.quote} [{on_one_line(excerpt.chunk_id)}]")
    write_line(f"Tokens: {answer.input_tokens} in, {answer.output_tokens} ut")


@contextmanager
def _unfinished_report(
    path: Path, current_text: Callable[[], str], newline: str | None = None,
) -> Generator[Path]:
    make_folder_if_missing(path.parent)
    with TemporaryDirectory(dir=path.parent) as own_folder:
        unfinished = Path(own_folder) / path.name
        written = None
        while written != (text := current_text()):
            unfinished.write_text(text, encoding="utf-8", newline=newline)
            written = text
        yield unfinished


def _save_report(
    name: str, current_text: Callable[[], str], newline: str | None = None,
) -> None:
    path = REPORTS / name
    try:
        with _unfinished_report(path, current_text, newline) as unfinished:
            unfinished.replace(path)
    except OSError:
        _fail(f"Filen 'reports/{name}' kunde inte skrivas.")


def _saved_evaluation_or_exit() -> str:
    try:
        return (REPORTS / "eval.md").read_text(encoding="utf-8", newline="")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError):
        _fail("Filen 'reports/eval.md' kunde inte läsas.")


def _check_evaluation_can_be_saved_or_exit() -> None:
    path = REPORTS / "eval.md"
    try:
        with _unfinished_report(path, lambda: "") as unfinished:
            check_a_file_can_be_added_beside(path, unfinished)
            check_can_be_replaced(path)
    except OSError:
        _fail("Filen 'reports/eval.md' kunde inte skrivas.")


def _eval_cases_or_exit(
    documents: list[Document], groups_per_user: list[list[str]],
) -> list[EvalCase]:
    try:
        cases = read_eval_cases(EVAL_FILE, documents)
    except EvalCasesError as error:
        _fail(f"Frågorna i data/eval.json kunde inte läsas: {error}")
    visible = {
        may_see_target(case, documents, groups)
        for case in cases
        for groups in groups_per_user
    }
    if visible != {True, False}:
        _fail(
            "Frågorna i data/eval.json ger inte både synliga och osynliga måldokument.",
        )
    return cases


def _index_or_exit(chunks: list[Chunk], groups: list[str], cache: Cache) -> Index:
    try:
        return index_for_user(chunks, groups, cache)
    except MissingVectorsError as error:
        _fail(str(error))


def _cited_chunk_ids_or_exit(
    query: str, support: list[Chunk], api_key: str,
) -> set[str] | None:
    if not support:
        return None
    try:
        answer = _answer_or_exit(query, support, api_key)
    except RejectedAnswerError:
        return set()
    return {excerpt.chunk_id for excerpt in answer.excerpts}


def _eval(data: Data, *, answers: bool) -> None:
    openai_key = _api_key_or_exit("OPENAI_API_KEY")
    anthropic_key = _anthropic_key_or_exit() if answers else None
    _saved_evaluation_or_exit()
    documents = _documents_or_exit(data)
    groups_per_user = [user.groups for user in _users_or_exit(data)]
    cases = _eval_cases_or_exit(documents, groups_per_user)
    chunks = chunk_all(documents)
    visible = [
        chunk for groups in groups_per_user for chunk in visible_chunks(chunks, groups)
    ]
    _check_sendable_or_exit(chunk.text for chunk in visible)
    if answers:
        _check_sendable_or_exit(chunk.chunk_id for chunk in visible)
    try:
        cache = load_cache(CACHE_PATH)
        indexes = [_index_or_exit(chunks, groups, cache) for groups in groups_per_user]
        _check_evaluation_can_be_saved_or_exit()
        query_vectors, _tokens = embed_texts(
            [case.query for case in cases], openai_key,
        )
    except EmbeddingError as error:
        _fail(f"Embedding misslyckades: {error}")

    searches = [
        (case, groups, index, query_vector)
        for groups, index in zip(groups_per_user, indexes, strict=True)
        for case, query_vector in zip(cases, query_vectors, strict=True)
    ]
    if anthropic_key is None:
        trials = [
            build_trial(
                case,
                documents,
                groups,
                semantic_search(chunks, index, groups, query_vector, top_k=max(TOP_KS)),
            )
            for case, groups, index, query_vector in searches
        ]
        section = build_retrieval_section(len(cases), len(groups_per_user), trials)
    else:
        answer_trials = [
            build_answer_trial(
                case,
                documents,
                groups,
                _cited_chunk_ids_or_exit(
                    case.query,
                    find_support(chunks, index, groups, query_vector),
                    anthropic_key,
                ),
            )
            for case, groups, index, query_vector in searches
        ]
        section = build_answer_section(
            len(cases), len(groups_per_user), answer_trials, *ASK_LIMITS,
        )
    write_text(with_section("", section))
    _save_report(
        "eval.md",
        lambda: with_section(_saved_evaluation_or_exit(), section, os.linesep),
        newline="",
    )


def _report(data: Data) -> None:
    try:
        check_report_data(data)
    except (ValueError, TypeError) as error:
        _fail(f"Rapporten kunde inte skapas: {error}")
    try:
        text = "\n".join(build_report(data))
        text.encode()
    except RecursionError:
        _fail("Rapporten kunde inte skapas: ett värde är för djupt nästlat")
    except UnicodeEncodeError:
        _fail(
            "Rapporten kunde inte skapas: den har tecken som inte går att skriva "
            "som UTF-8",
        )
    write_text(text)
    _save_report("report.md", lambda: text)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Rapport och sökning i dokument. Utan kommando skrivs rapporten. "
        "Den är för den som kör demot och nämner också dokument som ingen användare "
        "får se.",
    )
    parser.add_argument("file", help="sökväg till json-fil")
    subparsers = parser.add_subparsers(dest="command")
    search_parser = subparsers.add_parser(
        "search", help="sök i chunkar som en användare",
    )
    search_parser.add_argument("--user", required=True, help="användarnamn")
    search_parser.add_argument("--query", required=True, help="sökord")
    subparsers.add_parser("embed", help="bädda in alla chunkar, med cache i .cache/")
    semantic_parser = subparsers.add_parser(
        "semantic", help="vektorsökning bland chunkar som användaren får se",
    )
    semantic_parser.add_argument("--user", required=True, help="användarnamn")
    semantic_parser.add_argument("--query", required=True, help="fråga")
    semantic_parser.add_argument(
        "--top-k", type=int, default=5, help="antal träffar (standard 5)",
    )
    ask_parser = subparsers.add_parser(
        "ask", help="svara med citat ur chunkar som användaren får se",
    )
    ask_parser.add_argument("--user", required=True, help="användarnamn")
    ask_parser.add_argument("--query", required=True, help="fråga")
    eval_parser = subparsers.add_parser(
        "eval",
        help="mät hämtningen med frågorna i data/eval.json, för den som kör demot",
        allow_abbrev=False,
    )
    eval_parser.add_argument(
        "--answers",
        action="store_true",
        help="mät svaren från Claude i stället, med anrop som kostar pengar",
    )
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    if args.command == "semantic" and args.top_k < 1:
        parser.error("--top-k måste vara minst 1")

    data = load_json_file(args.file)
    if data is None:
        sys.exit(1)

    if args.command == "search":
        _search(data, args.user, args.query)
    elif args.command == "embed":
        _embed(data)
    elif args.command == "semantic":
        _semantic(data, args.user, args.query, args.top_k)
    elif args.command == "ask":
        _ask(data, args.user, args.query)
    elif args.command == "eval":
        _eval(data, answers=args.answers)
    else:
        _report(data)


if __name__ == "__main__":
    main()
