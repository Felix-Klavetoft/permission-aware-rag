import sys
lazy from pathlib import Path

lazy import pytest

from scripts import openai_stub


def test_the_stub_starts_a_script_with_the_full_path_python_gives_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "probe.py").write_text("print(__file__)\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setattr(sys, "argv", ["openai_stub.py", "probe.py"])

    openai_stub.main()

    assert capsys.readouterr().out == f"{tmp_path / 'probe.py'}\n"
