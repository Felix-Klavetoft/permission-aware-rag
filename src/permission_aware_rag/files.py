from contextlib import suppress
from uuid import uuid4
lazy from collections.abc import Callable
lazy from pathlib import Path


def check_save(path: Path, save: Callable[[Path], None]) -> None:
    trial = path.with_name(f"{uuid4()}{path.suffix}")
    try:
        save(trial)
    finally:
        trial.unlink(missing_ok=True)
    with suppress(FileNotFoundError):
        path.replace(path)
