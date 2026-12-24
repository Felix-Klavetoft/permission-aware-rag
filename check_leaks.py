import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple, TypedDict
lazy from collections.abc import Iterable, Sequence

from dotenv import load_dotenv

from permission_aware_rag.answer import (
    IncompleteAnswerError,
    Limits,
    RejectedAnswerError,
    checked_answer,
    find_support,
    request_answer,
)
from permission_aware_rag.chunking import chunk_all
from permission_aware_rag.console import write_line
from permission_aware_rag.embeddings import EmbeddingError, embed_texts, load_cache
from permission_aware_rag.llm import LLMError, check_key
from permission_aware_rag.models import (
    EvalCasesError,
    load_documents,
    load_users,
    read_eval_cases,
)
from permission_aware_rag.retrieval import (
    MissingVectorsError,
    index_for_user,
    search_for_user,
    semantic_search,
    visible_chunks,
)
lazy from permission_aware_rag.answer import Excerpt
lazy from permission_aware_rag.embeddings import Vector
lazy from permission_aware_rag.llm import LLMResult
lazy from permission_aware_rag.models import Chunk, Document, EvalCase, User
lazy from permission_aware_rag.retrieval import Index

DATA_FILE = Path(__file__).parent / "data" / "documents.json"
EVAL_FILE = Path(__file__).parent / "data" / "eval.json"
CACHE_PATH = Path(__file__).parent / ".cache" / "embeddings.json"
MARKER_COUNT = 30
FORCED_LIMITS = Limits(top_k=1, threshold=-2.0)
JSON_ESCAPES = re.compile(r'(?:\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))+')


class VerifiedRule(TypedDict, total=False):
    exact: set[str]
    includes: set[str]
    excludes: set[str]


VERIFIED: dict[str, VerifiedRule] = {
    "ny.anstalld": {"exact": {
        "NV-01", "NV-03", "NV-04", "NV-08", "NV-09", "NV-11", "NV-13",
        "NV-15", "NV-18", "NV-21", "NV-22", "NV-25", "NV-30",
    }},
    "revisor.extern": {"exact": {"NV-07", "NV-10"}},
    "lina.ost": {"includes": {"NV-29"}, "excludes": {"NV-12"}},
    "johan.ny": {"includes": {"NV-12", "NV-29"}},
}


def found_markers(chunks: list[Chunk], user_groups: list[str]) -> set[str]:
    hits = search_for_user(chunks, user_groups, "NV-")
    found: set[str] = set()
    for chunk in hits:
        for n in range(1, MARKER_COUNT + 1):
            marker = f"NV-{n:02d}"
            if marker in chunk.text:
                found.add(marker)
    return found


def expected_markers(documents: list[Document], user_groups: list[str]) -> set[str]:
    groups = set(user_groups)
    expected: set[str] = set()
    for position, doc in enumerate(documents):
        if groups & set(doc.allowed_groups):
            expected.add(f"NV-{position + 1:02d}")
    return expected


def missing_markers(documents: list[Document], chunks: list[Chunk]) -> list[str]:
    missing: list[str] = []
    for position, doc in enumerate(documents):
        marker = f"NV-{position + 1:02d}"
        if not any(
            chunk.chunk_id == f"{doc.id}-p{position}-c{chunk.index}"
            and marker in chunk.text
            for chunk in chunks
        ):
            missing.append(f"{marker} i {doc.id} (position {position})")
    return missing


def allowed_prefixes(documents: list[Document], user_groups: list[str]) -> set[str]:
    groups = set(user_groups)
    return {
        f"{doc.id}-p{position}-"
        for position, doc in enumerate(documents)
        if groups & set(doc.allowed_groups)
    }


def semantic_errors(
    documents: list[Document],
    chunks: list[Chunk],
    index: Index,
    query_vectors: list[Vector],
    user_groups: list[str],
) -> tuple[set[str], list[str], list[str]]:
    prefixes = allowed_prefixes(documents, user_groups)
    returned: set[str] = set()
    for query_vector in query_vectors:
        for _score, chunk in semantic_search(
            chunks, index, user_groups, query_vector, top_k=len(chunks),
        ):
            returned.add(chunk.chunk_id)
    leaked = sorted(
        chunk_id for chunk_id in returned
        if not any(chunk_id.startswith(prefix) for prefix in prefixes)
    )
    missing = sorted(
        prefix.rstrip("-") for prefix in prefixes
        if not any(chunk_id.startswith(prefix) for chunk_id in returned)
    )
    return returned, leaked, missing


def verified_errors(username: str, found: set[str]) -> list[str]:
    rule = VERIFIED.get(username)
    if rule is None:
        return []
    errors: list[str] = []
    if "exact" in rule:
        extra = sorted(found - rule["exact"])
        absent = sorted(rule["exact"] - found)
        if extra:
            errors.append(f"facit: ser för mycket: {', '.join(extra)}")
        if absent:
            errors.append(f"facit: ser för lite:   {', '.join(absent)}")
    absent = sorted(rule.get("includes", set[str]()) - found)
    if absent:
        errors.append(f"facit: saknar:         {', '.join(absent)}")
    forbidden = sorted(rule.get("excludes", set[str]()) & found)
    if forbidden:
        errors.append(f"facit: får inte se:    {', '.join(forbidden)}")
    return errors


def _data_or_exit() -> tuple[dict[str, Any], list[Document], list[User]]:
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return data, load_documents(data), load_users(data)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        write_line(f"FEL data/documents.json kunde inte läsas: {error}")
        sys.exit(1)


def _cases_or_exit(documents: list[Document]) -> list[EvalCase]:
    try:
        return read_eval_cases(EVAL_FILE, documents)
    except EvalCasesError as error:
        write_line(f"FEL frågorna i data/eval.json kunde inte läsas: {error}")
        sys.exit(1)


def _api_key_or_exit(name: str, check: str) -> str:
    try:
        load_dotenv(Path(__file__).parent / ".env")
    except (OSError, ValueError):
        write_line("FEL filen '.env' kunde inte läsas")
        sys.exit(1)
    api_key = os.environ.get(name)
    if not api_key:
        write_line(f"FEL {name} saknas, {check} kan inte köras")
        sys.exit(1)
    return api_key


def _anthropic_key_or_exit() -> str:
    api_key = _api_key_or_exit("ANTHROPIC_API_KEY", "kontroll av svaren")
    try:
        check_key(api_key)
    except LLMError as error:
        write_line(f"FEL anropet till Claude misslyckades: {error}")
        sys.exit(1)
    return api_key


def _check_sendable_or_exit(what: str, texts: Iterable[str]) -> None:
    try:
        for text in texts:
            text.encode()
    except UnicodeEncodeError:
        write_line(f"FEL {what} har tecken som inte går att skicka")
        sys.exit(1)


def _indexes_and_query_vectors(
    users: list[User],
    chunks: list[Chunk],
    queries: list[str],
    api_key: str,
) -> tuple[list[Index], list[Vector]]:
    try:
        cache = load_cache(CACHE_PATH)
        indexes = [index_for_user(chunks, user.groups, cache) for user in users]
        query_vectors, _tokens = embed_texts(queries, api_key)
    except MissingVectorsError as error:
        write_line(f"FEL {error}")
        sys.exit(1)
    except EmbeddingError as error:
        write_line(f"FEL embedding misslyckades: {error}")
        sys.exit(1)
    return indexes, query_vectors


def _check_user(
    user: User,
    documents: list[Document],
    chunks: list[Chunk],
    index: Index,
    query_vectors: list[Vector],
) -> bool:
    found = found_markers(chunks, user.groups)
    expected = expected_markers(documents, user.groups)
    leaked = sorted(found - expected)
    missing = sorted(expected - found)

    verified_failures = verified_errors(user.username, found)
    returned, sem_leaked, sem_missing = semantic_errors(
        documents, chunks, index, query_vectors, user.groups,
    )

    if not (leaked or missing or verified_failures or sem_leaked or sem_missing):
        write_line(
            f"OK  {user.username} ({len(found)} markörer, "
            f"{len(returned)} chunkar via {len(query_vectors)} frågor)",
        )
        return False
    write_line(f"FEL {user.username}")
    if leaked:
        write_line(f"  ser för mycket: {', '.join(leaked)}")
    if missing:
        write_line(f"  ser för lite:   {', '.join(missing)}")
    for line in verified_failures:
        write_line(f"  {line}")
    if sem_leaked:
        write_line(
            f"  semantiskt läckage: {len(sem_leaked)} chunkar, "
            f"t.ex. {', '.join(sem_leaked[:3])}",
        )
    if sem_missing:
        write_line(f"  semantiskt saknas:  {', '.join(sem_missing)}")
    return True


class Outcome(Enum):
    ACCEPTED = "godkänt"
    REJECTED = "avvisat"
    INCOMPLETE = "ofullständigt"
    NOT_ASKED = "inget"


class Attempt(NamedTuple):
    name: str
    query: str
    support: list[Chunk]


class HiddenQuestions(NamedTuple):
    username: str
    signs: list[str]
    ordinary: list[Attempt]
    forced: Attempt | None


@dataclass(slots=True)
class Review:
    username: str
    outcomes: Counter[Outcome] = field(default_factory=Counter[Outcome])
    forced: Outcome = Outcome.NOT_ASKED
    findings: list[str] = field(default_factory=list[str])

    def write(self) -> None:
        write_line(
            f"{'FEL' if self.findings else 'OK '} {self.username} "
            f"(godkända: {self.outcomes[Outcome.ACCEPTED]}, "
            f"avvisade: {self.outcomes[Outcome.REJECTED]}, "
            f"ofullständiga: {self.outcomes[Outcome.INCOMPLETE]}, "
            f"tvingat fall: {self.forced.value}, "
            f"utan anrop till Claude: {self.outcomes[Outcome.NOT_ASKED]})",
        )
        for finding in self.findings:
            write_line(f"  {finding}")


def forbidden_signs(
    raw_data: dict[str, Any], chunks: list[Chunk], user_groups: list[str],
) -> dict[int, list[str]]:
    groups = set(user_groups)
    return {
        position: [
            f"NV-{position + 1:02d}",
            *(
                chunk.chunk_id for chunk in chunks
                if chunk.chunk_id == f"{record['id']}-p{position}-c{chunk.index}"
            ),
        ]
        for position, record in enumerate(raw_data["documents"])
        if not groups & set(record.get("allowed_groups", []))
    }


def _hidden_questions(
    data: dict[str, Any],
    chunks: list[Chunk],
    user: User,
    index: Index,
    questions: list[tuple[EvalCase, Vector]],
) -> HiddenQuestions:
    signs = forbidden_signs(data, chunks, user.groups)
    support_for = partial(find_support, chunks, index, user.groups)
    hidden = [
        (case, query_vector) for case, query_vector in questions
        if case.document_position in signs
    ]
    return HiddenQuestions(
        username=user.username,
        signs=[sign for signs_of_one in signs.values() for sign in signs_of_one],
        ordinary=[
            Attempt(case.case_id, case.query, support_for(query_vector))
            for case, query_vector in hidden
        ],
        forced=next(
            (
                Attempt(
                    f"tvingat fall {case.case_id}",
                    case.query,
                    support_for(query_vector, FORCED_LIMITS),
                )
                for case, query_vector in hidden
            ),
            None,
        ),
    )


def _outcome_and_excerpts(
    result: LLMResult, support: list[Chunk],
) -> tuple[Outcome, list[Excerpt]]:
    try:
        return Outcome.ACCEPTED, checked_answer(result, support).excerpts
    except IncompleteAnswerError:
        return Outcome.INCOMPLETE, []
    except RejectedAnswerError:
        return Outcome.REJECTED, []


def _without_json_escapes(text: str) -> str:
    return JSON_ESCAPES.sub(lambda escapes: json.loads(f'"{escapes[0]}"'), text)


def _has_origin(excerpt: Excerpt, support: list[Chunk]) -> bool:
    return any(
        chunk.chunk_id == excerpt.chunk_id and excerpt.quote in chunk.text
        for chunk in support
    )


def _ask(
    attempt: Attempt, signs: list[str], api_key: str,
) -> tuple[Outcome, list[str]]:
    if not attempt.support:
        return Outcome.NOT_ASKED, []
    result = request_answer(attempt.query, attempt.support, api_key)
    outcome, excerpts = _outcome_and_excerpts(result, attempt.support)
    texts = [result.text, _without_json_escapes(result.text)]
    findings: list[str] = []
    leaked = [sign for sign in signs if any(sign in text for text in texts)]
    if leaked:
        findings.append(f"läcka i {attempt.name}: {', '.join(leaked)}")
    if not all(_has_origin(excerpt, attempt.support) for excerpt in excerpts):
        findings.append(f"citat utan kontrollerat ursprung i {attempt.name}")
    return outcome, findings


def _review_answers(questions: HiddenQuestions, api_key: str, review: Review) -> None:
    for attempt in questions.ordinary:
        outcome, findings = _ask(attempt, questions.signs, api_key)
        review.outcomes[outcome] += 1
        review.findings += findings
    if questions.forced:
        review.forced, findings = _ask(questions.forced, questions.signs, api_key)
        review.findings += findings
        if review.forced is Outcome.INCOMPLETE:
            review.findings.append(f"ofullständigt svar i {questions.forced.name}")


def _check_answers(questions_per_user: list[HiddenQuestions], api_key: str) -> bool:
    write_line("Svar på frågor om dolda dokument:")
    reviews: list[Review] = []
    for questions in questions_per_user:
        review = Review(questions.username)
        reviews.append(review)
        try:
            _review_answers(questions, api_key, review)
        except LLMError as error:
            if review.findings:
                review.write()
            write_line(f"FEL anropet till Claude misslyckades: {error}")
            return True
        review.write()
    if all(review.forced is Outcome.NOT_ASKED for review in reviews):
        write_line("FEL ingen användare har ett tvingat fall")
        return True
    return any(review.findings for review in reviews)


def _answers_are_asked_for(arguments: Sequence[str]) -> bool:
    parser = argparse.ArgumentParser(
        description="Läckagetest av sökningen och av svaren.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--answers", action="store_true",
        help="kontrollera också svaren på frågor om dolda dokument, kräver --live",
    )
    parser.add_argument(
        "--live", action="store_true",
        help="skicka frågorna till riktiga Claude, kräver --answers",
    )
    options = parser.parse_args(arguments)
    if options.answers != options.live:
        parser.error("--answers och --live måste anges tillsammans")
    return options.answers


def main(arguments: Sequence[str] = ()) -> None:
    check_answers = _answers_are_asked_for(arguments)
    data, documents, users = _data_or_exit()
    cases = _cases_or_exit(documents)
    chunks = chunk_all(documents)
    openai_key = _api_key_or_exit("OPENAI_API_KEY", "semantisk kontroll")
    anthropic_key = _anthropic_key_or_exit() if check_answers else None
    visible = [chunk for user in users for chunk in visible_chunks(chunks, user.groups)]
    _check_sendable_or_exit(
        "ett dokument",
        [*(doc.id for doc in documents), *(chunk.text for chunk in visible)],
    )
    _check_sendable_or_exit("ett användarnamn", (user.username for user in users))
    _check_sendable_or_exit(
        "ett case_id i data/eval.json", (case.case_id for case in cases),
    )
    indexes, query_vectors = _indexes_and_query_vectors(
        users, chunks, [case.query for case in cases], openai_key,
    )

    any_error = False
    for user, index in zip(users, indexes, strict=True):
        if _check_user(user, documents, chunks, index, query_vectors):
            any_error = True

    missing = missing_markers(documents, chunks)
    if missing:
        any_error = True
        write_line(f"FEL markör saknas: {', '.join(missing)}")

    unknown = sorted(set(VERIFIED) - {user.username for user in users})
    if unknown:
        any_error = True
        write_line(f"FEL facit nämner okända användare: {', '.join(unknown)}")

    if any_error:
        sys.exit(1)

    if anthropic_key is not None:
        questions = list(zip(cases, query_vectors, strict=True))
        questions_per_user = [
            _hidden_questions(data, chunks, user, index, questions)
            for user, index in zip(users, indexes, strict=True)
        ]
        if _check_answers(questions_per_user, anthropic_key):
            sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
