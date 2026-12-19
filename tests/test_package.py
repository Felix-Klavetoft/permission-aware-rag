lazy import pytest

from permission_aware_rag import main
from tests.conftest import RecordingStream


def test_greeting_is_written_like_print(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = RecordingStream()
    monkeypatch.setattr("sys.stdout", stream)

    main()

    assert stream.writes == ["Hello from permission-aware-rag!", "\n"]


def test_greeting_is_skipped_when_stdout_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdout", None)

    main()
