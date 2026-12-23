import re
import sys
lazy from pathlib import Path

import pytest

from tests.conftest import ANTHROPIC_KEY, DATA_FILE, ROOT, load_data
lazy from tests.conftest import ScriptRunner

STUBBED_ASK = (
    "scripts/openai_stub.py",
    str(ROOT / "scripts" / "anthropic_stub.py"),
    str(ROOT / "main.py"),
    str(DATA_FILE),
    *("ask", "--user", "per.vall", "--query"),
)


@pytest.mark.usefixtures("filled_cache")
def test_the_two_stubs_together_answer_a_question_without_a_real_key(
    run_script: ScriptRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests_file = tmp_path / "requests"
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)
    monkeypatch.setenv("REQUESTS_FILE", str(requests_file))
    monkeypatch.delenv("MODEL_TEXT", raising=False)

    result = run_script(*STUBBED_ASK, "budget")

    assert (result.code, result.err) == (0, "")
    *quotes, tokens = result.out.splitlines()
    assert (len(quotes), tokens) == (3, "Tokens: 3 in, 3 ut")
    for line in quotes:
        found = re.fullmatch(r"(.+) \[DOC-\d+-p(\d+)-c\d+\]", line)
        assert found
        assert found[1] in load_data()["documents"][int(found[2])]["text"]
    assert requests_file.read_text(encoding="utf-8").splitlines() == [
        "https://api.openai.com/v1/embeddings key-unchanged=True batch=1 timeout=30.0",
        "https://api.anthropic.com/v1/messages key-unchanged=True chunks=3",
    ]


@pytest.mark.usefixtures("filled_cache")
def test_a_question_that_cannot_be_sent_leaves_no_request_in_the_log(
    run_script: ScriptRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests_file = tmp_path / "requests"
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)
    monkeypatch.setenv("REQUESTS_FILE", str(requests_file))

    result = run_script(*STUBBED_ASK, "\udcff")

    assert (result.code, result.out, result.err) == (
        1,
        "",
        "Nyckeln, frågan eller ett dokument har tecken som inte går att skicka\n",
    )
    assert not requests_file.exists()
