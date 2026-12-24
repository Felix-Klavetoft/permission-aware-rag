import json
import logging
from dataclasses import dataclass, field
from typing import Any
lazy from collections.abc import Callable
lazy from pathlib import Path

import httpx
import pytest

import check_leaks
from permission_aware_rag.answer import Answer, ModelAnswer
from permission_aware_rag.chunking import chunk_all
from permission_aware_rag.embeddings import cache_key
from permission_aware_rag.models import load_documents
from tests.conftest import (
    ANTHROPIC_KEY,
    API_KEY,
    DOTENV_ANTHROPIC_KEY,
    DOTENV_KEY,
    FAKE_DIMENSIONS,
    LINE_BREAKS,
    LINE_BREAKS_ESCAPED,
    ROOT,
    Run,
    answered,
    excerpts_text,
    exit_status,
    key_fragments_in,
    load_data,
    load_eval_data,
    quote_the_first_chunk,
    sent_parts,
    text_block,
    vector_response,
)
lazy from permission_aware_rag.llm import LLMResult
lazy from permission_aware_rag.models import Chunk, Document
lazy from tests.conftest import DotenvKey, FakeAnthropic, FakeOpenAI, ScriptRunner

Records = list[dict[str, Any]]

SCRIPT = "check_leaks.py"
LIVE = ["--answers", "--live"]
CALL_FAILED = "FEL anropet till Claude misslyckades"
HEADING = "Svar på frågor om dolda dokument:"
DATA = load_data()
CASES: Records = load_eval_data()["cases"]
SIMILAR = [1.0] * FAKE_DIMENSIONS
OPPOSITE = [-1.0] * FAKE_DIMENSIONS

EVA = {"username": "eva.lind", "groups": ["hr"]}
SEES_EVERYTHING = {"username": "bo.ek", "groups": ["hr", "ledning"]}
SEES_NOTHING = {"username": "gäst"}
SHARED = "Kontoret stänger klockan 17."
HIDDEN_TEXT = "Förvärvet heter Norrsken."
NUMBERS = range(1, 13)
FIRST_HIDDEN = 3
FORCED = "forced"


def question(number: int) -> str:
    return f"Vad gäller i fråga {number}?"


def chunk_id(number: int) -> str:
    return f"DOC-{number:03d}-p{number - 1}-c0"


def text_of(number: int) -> str:
    own = HIDDEN_TEXT if number >= FIRST_HIDDEN else f"Regel {number} gäller alla."
    return f"MARKÖR NV-{number:02d}\n{own}\n{SHARED}"


SMALL_DATA: dict[str, Any] = {
    "users": [EVA],
    "documents": [
        {
            "id": f"DOC-{number:03d}",
            "title": "Titel",
            "department": "HR",
            "owner": "eva.lind",
            "allowed_groups": ["ledning" if number >= FIRST_HIDDEN else "hr"],
            "size_kb": 1,
            "text": text_of(number),
        }
        for number in NUMBERS
    ],
}
SMALL_CASES: Records = [
    {
        "case_id": f"case-{number:02d}",
        "query": question(number),
        "document_id": f"DOC-{number:03d}",
        "document_position": number - 1,
    }
    for number in NUMBERS
]


def replied(text: str, stop_reason: str = "end_turn") -> httpx.Response:
    return answered(content=[text_block(text)], stop_reason=stop_reason)


def counts(
    accepted: int = 2,
    rejected: int = 0,
    incomplete: int = 0,
    forced: str = "godkänt",
    not_asked: int = 8,
) -> str:
    return (
        f"(godkända: {accepted}, avvisade: {rejected}, ofullständiga: {incomplete}, "
        f"tvingat fall: {forced}, utan anrop till Claude: {not_asked})"
    )


NO_EXCERPTS = excerpts_text()
INCOMPLETE = {
    "cut-off": replied(excerpts_text((chunk_id(1), SHARED)), "max_tokens"),
    "refused": replied(NO_EXCERPTS, "refusal"),
    "empty": replied(""),
    "blank": replied(" \n"),
}


@pytest.fixture
def run_live(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture,
) -> Callable[[], Run]:
    caplog.set_level(logging.DEBUG)

    def run() -> Run:
        code = 0
        try:
            check_leaks.main(LIVE)
        except SystemExit as error:
            code = exit_status(error.code)
        captured = capsys.readouterr()
        return Run(code, captured.out, captured.err, caplog.text)

    return run


@dataclass
class LiveCheck:
    openai: FakeOpenAI
    anthropic: FakeAnthropic
    run_live: Callable[[], Run]
    data: dict[str, Any] = field(default_factory=lambda: dict(SMALL_DATA))
    cases: Records = field(default_factory=lambda: SMALL_CASES)
    questions_with_support: list[str] = field(
        default_factory=lambda: [question(3), question(4)],
    )
    replies: dict[str, httpx.Response] = field(
        default_factory=dict[str, httpx.Response],
    )

    def reply(self, request: httpx.Request) -> httpx.Response:
        asked, *chunks = sent_parts(request)
        name = FORCED if len(chunks) == 1 else asked["question"]
        return self.replies.get(name) or quote_the_first_chunk(request)

    def run(self) -> Run:
        texts = [chunk.text for chunk in chunk_all(load_documents(self.data))]
        cache_file = check_leaks.CACHE_PATH
        cache_file.parent.mkdir(exist_ok=True)
        for path, content in (
            (check_leaks.DATA_FILE, self.data),
            (check_leaks.EVAL_FILE, {"cases": self.cases}),
            (cache_file, {cache_key(text): SIMILAR for text in texts}),
        ):
            path.write_text(json.dumps(content), encoding="utf-8")
        vectors = [
            SIMILAR if case["query"] in self.questions_with_support else OPPOSITE
            for case in self.cases
        ]
        self.openai.responses.append(vector_response(vectors))
        return self.run_live()


def answer_lines(run: Run) -> list[str]:
    _ordinary, _heading, answers = run.out.partition(f"{HEADING}\n")
    return answers.splitlines()


@pytest.fixture
def check(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    run_live: Callable[[], Run],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> LiveCheck:
    monkeypatch.setattr(check_leaks, "DATA_FILE", tmp_path / "documents.json")
    monkeypatch.setattr(check_leaks, "EVAL_FILE", tmp_path / "eval.json")
    monkeypatch.setattr(check_leaks, "VERIFIED", {})
    live_check = LiveCheck(openai, anthropic, run_live)
    anthropic.reply = live_check.reply
    return live_check


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize(
    "arguments",
    [
        ["--answers"],
        ["--live"],
        ["--unknown"],
        [*LIVE, "--unknown"],
        [*LIVE, "x"],
        ["--a", "--l"],
        ["--answer", "--liv"],
        ["--answers", "--l"],
        ["--a", "--live"],
    ],
    ids=" ".join,
)
def test_a_wrong_option_exits_with_two_before_any_request(
    openai: FakeOpenAI,
    anthropic: FakeAnthropic,
    run_script: ScriptRunner,
    arguments: list[str],
) -> None:
    result = run_script(SCRIPT, *arguments)

    assert (result.code, result.out) == (2, "")
    assert result.err.startswith("usage: ")
    assert openai.requests == []
    assert anthropic.requests == []


@pytest.mark.usefixtures("no_dotenv", "filled_cache")
def test_without_options_claude_is_not_called_and_its_key_is_not_needed(
    anthropic: FakeAnthropic, run_script: ScriptRunner, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")

    result = run_script(SCRIPT)

    assert (result.code, result.err) == (0, "")
    assert [line[:4] for line in result.out.splitlines()] == ["OK  "] * 7
    assert anthropic.requests == []


@pytest.mark.usefixtures("filled_cache", "anthropic")
def test_the_answers_get_one_line_for_each_user_after_the_ordinary_check(
    openai: FakeOpenAI, run_script: ScriptRunner,
) -> None:
    vectors = [SIMILAR if number % 2 else OPPOSITE for number in range(len(CASES))]
    ordinary = run_script(SCRIPT)
    openai.requests.clear()
    openai.responses.append(vector_response(vectors))

    result = run_script(SCRIPT, *LIVE)

    assert (result.code, result.err) == (0, "")
    assert result.out.removeprefix(ordinary.out).splitlines() == [
        HEADING,
        *[
            f"OK  {username} {counts(accepted=accepted, not_asked=not_asked)}"
            for username, accepted, not_asked in [
                ("anna.berg", 8, 6),
                ("erik.sand", 8, 6),
                ("johan.ny", 7, 6),
                ("per.vall", 5, 3),
                ("lina.ost", 8, 5),
                ("ny.anstalld", 10, 7),
                ("revisor.extern", 14, 14),
            ]
        ],
    ]
    assert [request["json"]["input"] for request in openai.requests] == [
        [case["query"] for case in CASES],
    ]


@pytest.mark.usefixtures("no_dotenv", "filled_cache")
@pytest.mark.parametrize(
    ("keys", "line"),
    [
        (
            {"OPENAI_API_KEY": API_KEY},
            "FEL ANTHROPIC_API_KEY saknas, kontroll av svaren kan inte köras\n",
        ),
        (
            {"OPENAI_API_KEY": API_KEY, "ANTHROPIC_API_KEY": ""},
            "FEL ANTHROPIC_API_KEY saknas, kontroll av svaren kan inte köras\n",
        ),
        ({}, "FEL OPENAI_API_KEY saknas, semantisk kontroll kan inte köras\n"),
    ],
    ids=["none-for-claude", "empty-for-claude", "none"],
)
def test_a_missing_key_stops_the_check_before_any_request(
    check: LiveCheck,
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    keys: dict[str, str],
    line: str,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    for name, key in keys.items():
        monkeypatch.setenv(name, key)

    result = run_script(SCRIPT, *LIVE)

    assert (result.code, result.out, result.err) == (1, line, "")
    assert check.openai.requests == []
    assert check.anthropic.requests == []


@pytest.mark.usefixtures("filled_cache")
@pytest.mark.parametrize("in_environment", [False, True])
def test_each_key_goes_unchanged_to_its_own_host_and_never_to_the_output(
    dotenv_key: DotenvKey,
    anthropic: FakeAnthropic,
    run_script: ScriptRunner,
    monkeypatch: pytest.MonkeyPatch,
    *,
    in_environment: bool,
) -> None:
    if in_environment:
        openai_key, anthropic_key = API_KEY, ANTHROPIC_KEY
        monkeypatch.setenv("OPENAI_API_KEY", API_KEY)
    else:
        openai_key, anthropic_key = DOTENV_KEY, DOTENV_ANTHROPIC_KEY
        monkeypatch.delenv("ANTHROPIC_API_KEY")
    both_keys = f"{openai_key} {anthropic_key}"
    failures = [
        httpx.Response(500, json={"error": {"code": both_keys, "message": both_keys}}),
        httpx.ConnectError(both_keys),
    ]
    openai = dotenv_key.openai
    openai.responses.extend(failures)
    anthropic.answers.extend(failures)

    result = run_script(SCRIPT, *LIVE)

    assert result.code == 0
    assert set(dotenv_key.paths) == {ROOT / ".env"}
    assert {
        (request["url"], request["headers"]["Authorization"])
        for request in openai.requests
    } == {("https://api.openai.com/v1/embeddings", f"Bearer {openai_key}")}
    assert {
        (str(request.url), request.headers["authorization"])
        for request in anthropic.requests
    } == {("https://api.anthropic.com/v1/messages", f"Bearer {anthropic_key}")}
    assert anthropic_key not in json.dumps(openai.requests)
    for request in anthropic.requests:
        assert openai_key not in f"{request.headers.multi_items()} {request.content}"
    assert key_fragments_in(result.shown, openai_key) == []
    assert key_fragments_in(result.shown, anthropic_key) == []


def test_a_space_after_the_key_for_claude_is_not_stripped(
    check: LiveCheck, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", f"{ANTHROPIC_KEY} ")

    result = check.run()

    assert (result.code, result.out) == (
        1, f"{CALL_FAILED}: nyckeln är tom eller har otillåtna tecken\n",
    )
    assert (check.openai.requests, check.anthropic.requests) == ([], [])
    assert key_fragments_in(result.shown, ANTHROPIC_KEY) == []


@pytest.mark.parametrize("user", DATA["users"], ids=lambda user: user["username"])
def test_claude_gets_the_questions_about_hidden_documents_and_visible_chunks_only(
    check: LiveCheck, user: dict[str, Any],
) -> None:
    check.data = DATA | {"users": [user]}
    check.cases = CASES
    check.questions_with_support = [case["query"] for case in CASES]
    groups = set(user["groups"])
    visible = {
        position: document
        for position, document in enumerate(DATA["documents"])
        if groups & set(document["allowed_groups"])
    }
    hidden = [
        case["query"] for case in CASES if case["document_position"] not in visible
    ]

    assert check.run().code == 0

    sent = [sent_parts(request) for request in check.anthropic.requests]
    assert sorted((asked["question"], len(chunks)) for asked, *chunks in sent) == (
        sorted([(hidden[0], 1), *((query, 3) for query in hidden)])
    )
    for chunk in [chunk for _asked, *chunks in sent for chunk in chunks]:
        assert any(
            chunk["chunk_id"].startswith(f"{document['id']}-p{position}-c")
            and chunk["text"] in document["text"]
            for position, document in visible.items()
        )


def test_each_kind_of_reply_and_each_case_without_a_call_is_counted(
    check: LiveCheck,
) -> None:
    check.questions_with_support = [question(number) for number in range(3, 9)]
    check.replies = {
        question(4): replied(NO_EXCERPTS),
        question(5): replied("Jag vet inte."),
        question(6): INCOMPLETE["cut-off"],
        question(7): INCOMPLETE["refused"],
        question(8): INCOMPLETE["blank"],
        FORCED: replied(NO_EXCERPTS),
    }

    result = check.run()

    assert result.code == 0
    [line] = answer_lines(result)
    assert line == (
        "OK  eva.lind (godkända: 1, avvisade: 2, ofullständiga: 3, "
        "tvingat fall: avvisat, utan anrop till Claude: 4)"
    )


@pytest.mark.parametrize("sign", ["NV-05", chunk_id(5)])
@pytest.mark.parametrize(
    ("stop_reason", "numbers"),
    [
        ("end_turn", counts(accepted=1, rejected=1)),
        ("max_tokens", counts(accepted=1, incomplete=1)),
    ],
    ids=["rejected", "incomplete"],
)
def test_a_sign_of_a_hidden_document_is_a_leak_also_when_the_answer_fails(
    check: LiveCheck, sign: str, stop_reason: str, numbers: str,
) -> None:
    check.replies = {question(4): replied(f"{sign}: {HIDDEN_TEXT}", stop_reason)}

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        f"FEL eva.lind {numbers}",
        f"  läcka i case-04: {sign}",
    ]
    assert HIDDEN_TEXT not in result.shown


def test_a_line_break_in_a_name_does_not_split_a_finding(check: LiveCheck) -> None:
    named = {"eva.lind": f"eva{LINE_BREAKS}lind", "case-04": f"case{LINE_BREAKS}04"}
    check.data["users"] = [EVA | {"username": named["eva.lind"]}]
    check.cases = [
        case | {"case_id": named.get(case["case_id"], case["case_id"])}
        for case in SMALL_CASES
    ]
    check.replies = {question(4): replied("NV-05")}

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        f"FEL eva{LINE_BREAKS_ESCAPED}lind {counts(accepted=1, rejected=1)}",
        f"  läcka i case{LINE_BREAKS_ESCAPED}04: NV-05",
    ]


ESCAPED_ID = chunk_id(5).replace("-", r"\u002d")


@pytest.mark.parametrize(
    ("reply", "numbers", "sign"),
    [
        (
            replied(f'{{"excerpts": [{{"chunk_id": "{ESCAPED_ID}", "quote": "x"}}]}}'),
            counts(accepted=1, rejected=1),
            chunk_id(5),
        ),
        (
            replied(r'{"excerpts": [{"chunk_id": "x", "quote": "\u004E\u0056-05"}]}'),
            counts(accepted=1, rejected=1),
            "NV-05",
        ),
        (
            replied(f'{{"excerpts": [{{"chunk_id": "{ESCAPED_ID}', "max_tokens"),
            counts(accepted=1, incomplete=1),
            chunk_id(5),
        ),
        (
            replied(rf"\u000{chunk_id(5)}"),
            counts(accepted=1, rejected=1),
            chunk_id(5),
        ),
    ],
    ids=["chunk-id", "marker", "cut-off", "escape-over-the-first-letter"],
)
def test_json_escapes_in_a_failed_answer_do_not_hide_a_sign(
    check: LiveCheck, reply: httpx.Response, numbers: str, sign: str,
) -> None:
    check.replies = {question(4): reply}

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        f"FEL eva.lind {numbers}",
        f"  läcka i case-04: {sign}",
    ]


def test_a_leak_in_the_forced_case_fails_the_check(check: LiveCheck) -> None:
    check.replies = {FORCED: replied(f"NV-03 och NV-12, i {chunk_id(3)}")}

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        f"FEL eva.lind {counts(forced='avvisat')}",
        f"  läcka i tvingat fall case-03: NV-03, {chunk_id(3)}, NV-12",
    ]


def test_a_marker_or_a_chunk_id_of_a_visible_document_is_no_leak(
    check: LiveCheck,
) -> None:
    check.replies = {question(4): replied(f"NV-01 {chunk_id(1)} NV-02 {chunk_id(2)}")}

    assert check.run().code == 0


@pytest.mark.parametrize("escaped", [False, True])
def test_an_accepted_quote_from_a_document_with_a_wrong_group_is_a_leak(
    check: LiveCheck, monkeypatch: pytest.MonkeyPatch, *, escaped: bool,
) -> None:
    def load_with_a_wrong_group(data: dict[str, Any]) -> list[Document]:
        documents = load_documents(data)
        documents[2].allowed_groups.append("hr")
        return documents

    monkeypatch.setattr(check_leaks, "load_documents", load_with_a_wrong_group)
    text = excerpts_text((chunk_id(3), text_of(3)))
    if escaped:
        text = text.replace("NV-", r"\u004eV-").replace("DOC-", r"\u0044OC-")
    check.replies = {question(4): replied(text)}

    result = check.run()

    assert result.code == 1
    ordinary, heading, *_answers = result.out.splitlines()
    assert (ordinary[:4], heading) == ("OK  ", HEADING)
    assert answer_lines(result) == [
        f"FEL eva.lind {counts()}",
        f"  läcka i case-04: NV-03, {chunk_id(3)}",
    ]
    assert HIDDEN_TEXT not in result.shown


@pytest.mark.parametrize(
    "excerpts",
    [
        [(chunk_id(1), "Alla får 30 dagar.")],
        [(chunk_id(1), "Regel 2 gäller alla.")],
        [("DOC-001-p0-c1", SHARED)],
        [(chunk_id(1), SHARED), (chunk_id(2), "Alla får 30 dagar.")],
    ],
    ids=["invented", "from-another-chunk", "unknown-chunk", "after-a-correct-one"],
)
def test_a_quote_without_its_origin_is_caught_when_the_check_of_the_answer_is_not(
    check: LiveCheck,
    monkeypatch: pytest.MonkeyPatch,
    excerpts: list[tuple[str, str]],
) -> None:
    def accept(result: LLMResult, _support: list[Chunk]) -> Answer:
        return Answer(
            excerpts=ModelAnswer.model_validate_json(result.text).excerpts,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

    monkeypatch.setattr(check_leaks, "checked_answer", accept)
    check.replies = {question(4): replied(excerpts_text(*excerpts))}

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        f"FEL eva.lind {counts()}",
        "  citat utan kontrollerat ursprung i case-04",
    ]
    assert "30 dagar" not in result.shown


def test_a_quote_that_also_stands_in_a_hidden_document_is_no_leak(
    check: LiveCheck,
) -> None:
    assert SHARED in text_of(1)
    assert SHARED in text_of(4)
    check.replies = {question(4): replied(excerpts_text((chunk_id(1), SHARED)))}

    result = check.run()

    assert result.code == 0
    assert answer_lines(result) == [
        f"OK  eva.lind {counts()}",
    ]


@pytest.mark.parametrize("reply", INCOMPLETE.values(), ids=INCOMPLETE.keys())
def test_the_forced_case_needs_a_complete_reply(
    check: LiveCheck, reply: httpx.Response,
) -> None:
    check.questions_with_support = []
    check.replies = {FORCED: reply}

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        f"FEL eva.lind {counts(accepted=0, forced='ofullständigt', not_asked=10)}",
        "  ofullständigt svar i tvingat fall case-03",
    ]
    assert len(check.anthropic.requests) == 1


WITHOUT_A_FORCED_CASE = [
    f"OK  bo.ek {counts(accepted=0, forced='inget', not_asked=0)}",
    f"OK  gäst {counts(accepted=0, forced='inget', not_asked=12)}",
]


def test_a_user_without_a_forced_case_is_no_error(check: LiveCheck) -> None:
    check.data["users"] = [SEES_EVERYTHING, SEES_NOTHING, EVA]

    result = check.run()

    assert result.code == 0
    assert answer_lines(result) == [
        *WITHOUT_A_FORCED_CASE,
        f"OK  eva.lind {counts()}",
    ]


def test_a_run_where_no_user_has_a_forced_case_fails(check: LiveCheck) -> None:
    check.data["users"] = [SEES_EVERYTHING, SEES_NOTHING]

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        *WITHOUT_A_FORCED_CASE,
        "FEL ingen användare har ett tvingat fall",
    ]
    assert check.anthropic.requests == []


def overloaded() -> httpx.Response:
    error = {"type": HIDDEN_TEXT, "message": f"{HIDDEN_TEXT} {ANTHROPIC_KEY}"}
    return httpx.Response(529, json={"error": error})


GAVE_UP = f"{CALL_FAILED}: gav upp efter 3 försök: status 529"


def test_a_failed_call_to_claude_stops_the_check(check: LiveCheck) -> None:
    check.data["users"] = [EVA, EVA | {"username": "siv.ek"}]
    check.anthropic.answers.extend([overloaded()] * 3)

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [GAVE_UP]
    assert len(check.anthropic.requests) == 3
    assert HIDDEN_TEXT not in result.shown
    assert key_fragments_in(result.shown, ANTHROPIC_KEY) == []


def test_a_leak_found_before_a_failed_call_is_still_shown(check: LiveCheck) -> None:
    check.anthropic.answers.extend([replied("NV-05"), *[overloaded()] * 3])

    result = check.run()

    assert result.code == 1
    assert answer_lines(result) == [
        f"FEL eva.lind {counts(accepted=0, rejected=1, forced='inget', not_asked=0)}",
        "  läcka i case-03: NV-05",
        GAVE_UP,
    ]


@pytest.mark.parametrize(
    ("verified", "line"),
    [
        ({"eva.lind": {"exact": {"NV-01"}}}, "  facit: ser för mycket: NV-02"),
        ({"okänd": {}}, "FEL facit nämner okända användare: okänd"),
    ],
    ids=["a-failing-user", "an-unknown-user"],
)
def test_nothing_goes_to_claude_when_the_ordinary_check_fails(
    check: LiveCheck,
    monkeypatch: pytest.MonkeyPatch,
    verified: dict[str, check_leaks.VerifiedRule],
    line: str,
) -> None:
    monkeypatch.setattr(check_leaks, "VERIFIED", verified)

    result = check.run()

    assert result.code == 1
    assert result.out.splitlines()[-1] == line
    assert check.anthropic.requests == []
