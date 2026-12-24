import json
import re
from dataclasses import dataclass
from typing import Any
lazy from pathlib import Path

import httpx
import pytest

from permission_aware_rag.answer import THRESHOLD, TOP_K
from permission_aware_rag.chunking import chunk_all
from permission_aware_rag.embeddings import cache_key
from permission_aware_rag.models import load_documents
from tests.conftest import (
    ANTHROPIC_KEY,
    API_KEY,
    DATA_FILE,
    DOTENV_ANTHROPIC_KEY,
    DOTENV_KEY,
    FAKE_DIMENSIONS,
    LONG_NUMBER,
    NESTED_LISTS,
    ROOT,
    answered,
    excerpts_text,
    fake_vector,
    key_fragments_in,
    load_data,
    sent_parts,
    text_block,
    vector_response,
)
lazy from tests.conftest import FakeAnthropic, FakeOpenAI, Run, ScriptRunner

REAL_HTTPX_POST = httpx.post
DATA = load_data()
QUESTION = 'Vad gäller för "lediga dagar"?'
ONLY_IN_THE_MESSAGE = [
    QUESTION,
    DATA["company"],
    *[user["username"] for user in DATA["users"]],
    *[document["id"] for document in DATA["documents"]],
    *[document["title"] for document in DATA["documents"]],
]
NO_SUPPORT = "Inget underlag för frågan\n"
REJECTED = (
    "Svaret från modellen avvisades. Det var tomt, avkortat, ogiltigt eller hade ett "
    "citat som inte finns i underlaget.\n"
)
UNSENDABLE = "Nyckeln, frågan eller ett dokument har tecken som inte går att skicka\n"

USERS = [
    {"username": "eva.lind", "groups": ["hr"]},
    {"username": "bo.ek", "groups": ["hr", "ledning"]},
]
VACATION = "Alla har 25 dagar semester.\nSök ledigt i portalen."
WELLNESS = "Friskvård ger 3 500 kronor per år."
PARKING = "Parkering kostar 200 kronor."
MERGER = "Förvärvet heter Norrsken."
DOCUMENTS: list[dict[str, Any]] = [
    {
        "id": f"DOC-{position + 1:03d}",
        "title": "Titel",
        "department": "HR",
        "owner": "eva.lind",
        "allowed_groups": [group],
        "size_kb": 1,
        "text": text,
    }
    for position, (group, text) in enumerate(
        [("hr", VACATION), ("hr", WELLNESS), ("hr", PARKING), ("ledning", MERGER)],
    )
]
VACATION_ID = "DOC-001-p0-c0"
WELLNESS_ID = "DOC-002-p1-c0"
PARKING_ID = "DOC-003-p2-c0"
MERGER_ID = "DOC-004-p3-c0"


def vector(*values: float) -> list[float]:
    return [*values, *[0.0] * (FAKE_DIMENSIONS - len(values))]


ASKED = vector(1.0)
SIMILAR = vector(1.0, 1.0)
LESS_SIMILAR = vector(1.0, 1.0, 1.0)
AT_THRESHOLD = vector(1.0, 1.0, 1.0, 1.0)
JUST_ABOVE = vector(1.000000001, 1.0, 1.0, 1.0)
UNRELATED = vector(0.0, 1.0)


@dataclass
class AskApp:
    openai: FakeOpenAI
    anthropic: FakeAnthropic
    run_script: ScriptRunner
    file: Path
    cache_file: Path

    def write_documents(self, documents: list[dict[str, Any]]) -> None:
        self.file.write_text(
            json.dumps({"users": USERS, "documents": documents}), encoding="utf-8",
        )

    def write_cache(self, *vectors: list[float]) -> None:
        texts = [document["text"] for document in DOCUMENTS]
        cache = {
            cache_key(text): stored for text, stored in zip(texts, vectors, strict=True)
        }
        self.cache_file.parent.mkdir(exist_ok=True)
        self.cache_file.write_text(json.dumps(cache), encoding="utf-8")

    def run(self, username: str = "eva.lind", question: str = QUESTION) -> Run:
        self.openai.responses.append(vector_response([ASKED]))
        return self.run_script(
            "main.py", str(self.file), "ask", "--user", username, "--query", question,
        )


@pytest.fixture
def ask_app(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    run_script: ScriptRunner,
    tmp_path: Path,
    cache_file: Path,
) -> AskApp:
    app = AskApp(
        openai, anthropic, run_script, tmp_path / "documents.json", cache_file,
    )
    app.write_documents(DOCUMENTS)
    app.write_cache(SIMILAR, SIMILAR, UNRELATED, ASKED)
    return app


def test_the_answer_is_each_quote_with_its_chunk_id_and_then_the_tokens(
    ask_app: AskApp,
) -> None:
    text = excerpts_text(
        (WELLNESS_ID, "3 500 kronor"),
        (VACATION_ID, "25 dagar semester.\nSök ledigt"),
    )
    ask_app.anthropic.answers.append(answered(content=[text_block(text)]))

    result = ask_app.run()

    assert (result.code, result.out, result.err) == (
        0,
        (
            "3 500 kronor [DOC-002-p1-c0]\n"
            "25 dagar semester.\nSök ledigt [DOC-001-p0-c0]\n"
            "Tokens: 11 in, 7 ut\n"
        ),
        "",
    )


def test_claude_is_asked_for_a_list_of_excerpts_and_nothing_else(
    ask_app: AskApp,
) -> None:
    ask_app.run()

    [request] = ask_app.anthropic.requests
    schema = json.loads(request.content)["output_config"]["format"]["schema"]
    assert list(schema["properties"]) == ["excerpts"]
    assert schema["additionalProperties"] is False


def groups_that_may_see(chunk_id: str, text: str) -> set[str]:
    found = re.fullmatch(r"(?P<id>.+)-p(?P<position>\d+)-c\d+", chunk_id)
    assert found
    document = DATA["documents"][int(found["position"])]
    assert document["id"] == found["id"]
    assert text in document["text"]
    return set(document["allowed_groups"])


def assert_only_the_question_and_visible_chunks_are_sent(
    request: httpx.Request, groups: set[str],
) -> None:
    question, *chunks = sent_parts(request)
    assert question == {"question": QUESTION}
    assert chunks
    for chunk in chunks:
        assert chunk.keys() == {"chunk_id", "text"}
        assert groups_that_may_see(**chunk) & groups

    [message] = json.loads(request.content)["messages"]
    texts = [block["text"] for block in message["content"]]
    assert message == {"role": "user", "content": [text_block(text) for text in texts]}


def everything_but_the_message(request: httpx.Request) -> str:
    body = json.loads(request.content)
    del body["messages"]
    return json.dumps(body, ensure_ascii=False)


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize("user", DATA["users"], ids=lambda user: user["username"])
def test_a_question_that_matches_a_hidden_chunk_sends_only_visible_chunks(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    run_script: ScriptRunner,
    user: dict[str, Any],
) -> None:
    def ask(query_vector: list[float]) -> Run:
        openai.responses.append(vector_response([query_vector]))
        return run_script(
            "main.py", str(DATA_FILE), "ask", "--user", user["username"],
            "--query", QUESTION,
        )

    groups = set(user["groups"])
    hidden_vectors = [
        fake_vector(chunk.text)
        for chunk in chunk_all(load_documents(DATA))
        if not groups_that_may_see(chunk.chunk_id, chunk.text) & groups
    ]

    assert {ask(hidden).code for hidden in hidden_vectors} == {0}
    assert anthropic.requests
    for request in anthropic.requests:
        assert_only_the_question_and_visible_chunks_are_sent(request, groups)
    [rest] = {everything_but_the_message(request) for request in anthropic.requests}
    for text in ONLY_IN_THE_MESSAGE:
        assert json.dumps(text, ensure_ascii=False)[1:-1] not in rest

    anthropic.requests.clear()
    without_support = ask([-value for value in hidden_vectors[0]])

    assert (without_support.code, without_support.out) == (0, NO_SUPPORT)
    assert anthropic.requests == []


@pytest.mark.parametrize(
    ("username", "vectors", "sent"),
    [
        (
            "eva.lind",
            [JUST_ABOVE, AT_THRESHOLD, UNRELATED, ASKED],
            [VACATION_ID],
        ),
        (
            "bo.ek",
            [JUST_ABOVE, LESS_SIMILAR, SIMILAR, ASKED],
            [WELLNESS_ID, PARKING_ID, MERGER_ID],
        ),
    ],
    ids=["only-above-the-threshold", "the-best-three-of-four"],
)
def test_claude_gets_at_most_three_chunks_all_above_the_threshold(
    ask_app: AskApp, username: str, vectors: list[list[float]], sent: list[str],
) -> None:
    ask_app.write_cache(*vectors)

    assert ask_app.run(username).code == 0

    [request] = ask_app.anthropic.requests
    _question, *chunks = sent_parts(request)
    assert sorted(chunk["chunk_id"] for chunk in chunks) == sent


def test_claude_is_not_called_when_only_a_hidden_chunk_is_above_the_threshold(
    ask_app: AskApp,
) -> None:
    ask_app.write_cache(AT_THRESHOLD, AT_THRESHOLD, UNRELATED, ASKED)

    result = ask_app.run()

    assert (result.code, result.out, result.err) == (0, NO_SUPPORT, "")
    assert ask_app.anthropic.requests == []


def test_the_limits_are_the_best_pair_of_the_committed_measurement() -> None:
    measurement = (ROOT / "reports" / "eval.md").read_text(encoding="utf-8")

    best = re.search(
        r"^Bäst: top_k (\d+) och tröskel ([\d.]+)$", measurement, flags=re.MULTILINE,
    )

    assert best
    assert (int(best[1]), float(best[2])) == (TOP_K, THRESHOLD)


VALID = (VACATION_ID, "25 dagar semester")
VALID_TEXT = excerpts_text(VALID)
INVENTED_TEXT = excerpts_text((VACATION_ID, "30 dagar semester"))
INVALID_TEXTS = {
    "empty-text": "",
    "not-json": "Du har 25 dagar semester.",
    "code-fence": f"```json\n{VALID_TEXT}\n```",
    "extra-key": VALID_TEXT.replace("{", '{"comment": "Semester", ', 1),
    "extra-key-in-an-excerpt": VALID_TEXT.replace("[{", '[{"title": "Semester", '),
    "wrong-type": VALID_TEXT.replace('"25 dagar semester"', "25"),
    "no-excerpts": excerpts_text(),
    "unknown-chunk": excerpts_text(("DOC-001-p0-c1", "25 dagar semester")),
    "visible-chunk-that-was-not-sent": excerpts_text((PARKING_ID, PARKING)),
    "hidden-chunk": excerpts_text((MERGER_ID, MERGER)),
    "quote-from-another-sent-chunk": excerpts_text((VACATION_ID, WELLNESS)),
    "changed-case": excerpts_text((VACATION_ID, "alla har 25 dagar semester")),
    "changed-whitespace": excerpts_text((VACATION_ID, VACATION.replace("\n", " "))),
    "added-whitespace": excerpts_text((VACATION_ID, "25 dagar semester. ")),
    "empty-quote": excerpts_text((VACATION_ID, "")),
    "blank-quote": excerpts_text((VACATION_ID, "\n")),
    "invalid-after-valid": excerpts_text(VALID, (VACATION_ID, "30 dagar semester")),
    "invalid-list-before-a-valid-one": f"{INVENTED_TEXT[:-1]}, {VALID_TEXT[1:]}",
    "invalid-quote-before-a-valid-one": VALID_TEXT.replace(
        '"quote"', '"quote": "30 dagar semester", "quote"',
    ),
    "nested-lists": NESTED_LISTS,
    "a-long-number": LONG_NUMBER,
}


@pytest.mark.parametrize(
    ("stop_reason", "text"),
    [
        *[
            pytest.param(stop_reason, VALID_TEXT, id=stop_reason)
            for stop_reason in ("max_tokens", "refusal", "schema_enforcement_failed")
        ],
        *[
            pytest.param("end_turn", text, id=name)
            for name, text in INVALID_TEXTS.items()
        ],
    ],
)
def test_an_answer_that_fails_one_check_is_rejected_whole(
    ask_app: AskApp, stop_reason: str, text: str,
) -> None:
    ask_app.anthropic.answers.append(
        answered(stop_reason=stop_reason, content=[text_block(text)]),
    )

    result = ask_app.run()

    assert (result.code, result.out, result.err) == (2, "", REJECTED)
    words = re.findall(r"\w{4,}", text)
    assert [word for word in words if word in result.log] == []


def address_and_key_of_each_request(app: AskApp) -> list[tuple[str, str]]:
    return [
        *[
            (request["url"], request["headers"]["Authorization"])
            for request in app.openai.requests
        ],
        *[
            (str(request.url), request.headers["authorization"])
            for request in app.anthropic.requests
        ],
    ]


def test_each_key_goes_unchanged_to_its_own_host_and_nowhere_else(
    ask_app: AskApp,
) -> None:
    both_keys = f"{API_KEY} {ANTHROPIC_KEY}"
    failures = [
        httpx.Response(500, json={"error": {"code": both_keys, "message": both_keys}}),
        httpx.ConnectError(both_keys),
    ]
    ask_app.openai.responses.extend(failures)
    ask_app.anthropic.answers.extend(failures)

    result = ask_app.run()

    assert result.code == 0
    assert address_and_key_of_each_request(ask_app) == [
        *[("https://api.openai.com/v1/embeddings", f"Bearer {API_KEY}")] * 3,
        *[("https://api.anthropic.com/v1/messages", f"Bearer {ANTHROPIC_KEY}")] * 3,
    ]
    assert key_fragments_in(json.dumps(ask_app.openai.requests), ANTHROPIC_KEY) == []
    for request in ask_app.anthropic.requests:
        sent = f"{request.headers.multi_items()} {request.content.decode()}"
        assert key_fragments_in(sent, API_KEY) == []
    assert key_fragments_in(result.shown, API_KEY) == []
    assert key_fragments_in(result.shown, ANTHROPIC_KEY) == []


def test_a_space_after_the_key_for_claude_is_not_stripped(
    ask_app: AskApp, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", f"{ANTHROPIC_KEY} ")

    result = ask_app.run()

    assert (result.code, result.out, result.err) == (
        1,
        "",
        "Anropet till Claude misslyckades: nyckeln är tom eller har otillåtna tecken\n",
    )
    assert ask_app.anthropic.requests == []
    assert key_fragments_in(result.shown, ANTHROPIC_KEY) == []


@pytest.mark.usefixtures("dotenv_key")
@pytest.mark.parametrize("in_environment", [False, True])
def test_both_keys_come_from_the_environment_before_dotenv(
    ask_app: AskApp, monkeypatch: pytest.MonkeyPatch, *, in_environment: bool,
) -> None:
    if in_environment:
        keys = [API_KEY, ANTHROPIC_KEY]
        monkeypatch.setenv("OPENAI_API_KEY", API_KEY)
    else:
        keys = [DOTENV_KEY, DOTENV_ANTHROPIC_KEY]
        monkeypatch.delenv("ANTHROPIC_API_KEY")

    result = ask_app.run()

    assert result.code == 0
    sent = address_and_key_of_each_request(ask_app)
    assert [key for _address, key in sent] == [f"Bearer {key}" for key in keys]
    assert [key_fragments_in(result.shown, key) for key in keys] == [[], []]


@pytest.mark.usefixtures("no_dotenv")
@pytest.mark.parametrize("empty_key", [False, True])
def test_ask_needs_the_key_for_claude_before_it_reads_the_documents(
    ask_app: AskApp, monkeypatch: pytest.MonkeyPatch, *, empty_key: bool,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    if empty_key:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    ask_app.write_documents([{}])

    result = ask_app.run()

    assert (result.code, result.out, result.err) == (
        1,
        "",
        "ANTHROPIC_API_KEY saknas i miljön eller .env\n",
    )
    assert ask_app.openai.requests == []
    assert ask_app.anthropic.requests == []


@pytest.mark.parametrize(
    ("question", "text"),
    [("\udcff", VACATION), (QUESTION, "\ud800")],
    ids=["question", "document"],
)
def test_an_input_that_cannot_be_sent_gives_one_fixed_line(
    ask_app: AskApp,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    text: str,
) -> None:
    monkeypatch.setattr(httpx, "post", REAL_HTTPX_POST)
    ask_app.write_documents([DOCUMENTS[0] | {"text": text}])

    result = ask_app.run(question=question)

    assert (result.code, result.out, result.err) == (1, "", UNSENDABLE)
    assert ask_app.anthropic.requests == []
    assert key_fragments_in(result.shown) == []


def test_a_visible_document_id_that_cannot_be_sent_stops_before_any_request(
    ask_app: AskApp,
) -> None:
    ask_app.write_documents([DOCUMENTS[0] | {"id": "\ud800"}])

    result = ask_app.run()

    assert (result.code, result.out, result.err) == (1, "", UNSENDABLE)
    assert (ask_app.openai.requests, ask_app.anthropic.requests) == ([], [])


def test_a_hidden_document_id_that_cannot_be_sent_changes_nothing(
    ask_app: AskApp,
) -> None:
    ask_app.write_documents([DOCUMENTS[0], DOCUMENTS[3] | {"id": "\ud800"}])

    result = ask_app.run()

    assert (result.code, result.out, result.err) == (
        0,
        f"{VACATION} [{VACATION_ID}]\nTokens: 11 in, 7 ut\n",
        "",
    )


def test_a_failed_call_to_claude_exits_with_one_and_a_short_error(
    ask_app: AskApp,
) -> None:
    body = {"error": {"type": VACATION, "message": f"{VACATION} {ANTHROPIC_KEY}"}}
    ask_app.anthropic.answers.extend([httpx.Response(529, json=body)] * 3)

    result = ask_app.run()

    assert (result.code, result.out) == (1, "")
    assert result.err.splitlines() == [
        "försök 1/3 misslyckades: status 529",
        "försök 2/3 misslyckades: status 529",
        "försök 3/3 misslyckades: status 529",
        "Anropet till Claude misslyckades: gav upp efter 3 försök: status 529",
    ]
    assert key_fragments_in(result.shown, ANTHROPIC_KEY) == []
