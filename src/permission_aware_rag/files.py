from contextlib import suppress
from uuid import uuid4
lazy from collections.abc import Callable
lazy from pathlib import Path


def make_folder_if_missing(path: Path) -> None:
    with suppress(FileExistsError):
        path.mkdir(parents=True)


def spare_path(path: Path) -> Path:
    return path.with_name(uuid4().hex[: len(path.name)])


def check_save(path: Path, save: Callable[[Path], None]) -> None:
    trial = spare_path(path)
    try:
        save(trial)
    finally:
        trial.unlink(missing_ok=True)
    with suppress(FileNotFoundError):
        path.replace(path)
