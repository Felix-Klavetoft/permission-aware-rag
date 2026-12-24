lazy from collections.abc import Callable
lazy from pathlib import Path

import pytest

from permission_aware_rag.files import make_new_file_beside
from tests.conftest import OCCUPANTS, make_draws_repeat_one_name


@pytest.mark.parametrize("occupy", OCCUPANTS.values(), ids=OCCUPANTS)
def test_a_new_file_is_never_tried_at_a_name_that_is_taken(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    occupy: Callable[[Path], object],
) -> None:
    folder = tmp_path / "notes"
    folder.mkdir()
    (tmp_path / "someone-elses").write_text("a note", encoding="utf-8")
    taken = make_draws_repeat_one_name(monkeypatch, folder / "v", times=1)
    occupy(taken)
    tried: list[Path] = []

    new, _ = make_new_file_beside(folder / "v", tried.append)

    assert new != taken
    assert tried == [new]
