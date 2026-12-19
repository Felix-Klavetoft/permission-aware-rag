lazy from pathlib import Path

import pytest

lazy from tests.conftest import ScriptRunner


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("pass", (0, "", "")),
        ("sys.exit()", (0, "", "")),
        ("sys.exit(None)", (0, "", "")),
        ("sys.exit(0)", (0, "", "")),
        ("sys.exit(1)", (1, "", "")),
        ("sys.exit(3)", (3, "", "")),
        ("sys.exit(True)", (1, "", "")),
        ("sys.exit('stopp')", (1, "", "stopp\n")),
        ("print('ut'); sys.exit(2)", (2, "ut\n", "")),
    ],
)
def test_the_runner_reports_what_the_interpreter_reports(
    run_script: ScriptRunner,
    tmp_path: Path,
    body: str,
    expected: tuple[int, str, str],
) -> None:
    script = tmp_path / "script.py"
    script.write_text(f"import sys\n{body}\n", encoding="utf-8")

    result = run_script(str(script))

    assert (result.code, result.out, result.err) == expected


def test_the_runner_keeps_log_records(
    run_script: ScriptRunner,
    tmp_path: Path,
) -> None:
    script = tmp_path / "script.py"
    script.write_text(
        "import logging\nlogging.getLogger('x').debug('trace')\n",
        encoding="utf-8",
    )

    result = run_script(str(script))

    assert (result.code, result.out, result.err) == (0, "", "")
    assert "trace" in result.log
    assert "trace" in result.shown
