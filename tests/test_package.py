lazy from pathlib import Path

lazy import pytest

from permission_aware_rag import main
lazy from tests.conftest import ScriptRunner


def test_the_entry_point_greets_and_exits_with_zero(
    run_script: ScriptRunner,
    tmp_path: Path,
) -> None:
    script = tmp_path / "entry.py"
    script.write_text(
        "import sys\nfrom permission_aware_rag import main\nsys.exit(main())\n",
        encoding="utf-8",
    )

    result = run_script(str(script))

    assert (result.code, result.out, result.err) == (
        0,
        "Hello from permission-aware-rag!\n",
        "",
    )


def test_greeting_is_skipped_when_stdout_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdout", None)

    main()
