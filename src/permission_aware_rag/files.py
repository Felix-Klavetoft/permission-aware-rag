from contextlib import suppress
from uuid import uuid4
lazy from collections.abc import Callable
lazy from pathlib import Path

NAME_TRIES = 5


def make_folder_if_missing(path: Path) -> None:
    with suppress(FileExistsError):
        path.mkdir(parents=True)


def make_new_file_beside[T](path: Path, make: Callable[[Path], T]) -> tuple[Path, T]:
    for _ in range(NAME_TRIES):
        new = path.with_name(f"{path.name}.{uuid4().hex[:3]}")
        if new.exists(follow_symlinks=False):
            continue
        with suppress(FileExistsError):
            return new, make(new)
    raise FileExistsError(path)


def check_a_file_can_be_added_beside(path: Path, unfinished: Path) -> None:
    try:
        trial, _ = make_new_file_beside(path, lambda new: new.hardlink_to(unfinished))
    except OSError:
        trial, _ = make_new_file_beside(path, lambda new: new.touch(exist_ok=False))
    trial.unlink()


def check_can_be_replaced(path: Path) -> None:
    with suppress(FileNotFoundError):
        path.replace(path)
