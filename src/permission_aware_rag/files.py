from contextlib import suppress
from tempfile import NamedTemporaryFile
lazy from pathlib import Path


def check_replaceable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent), suppress(FileNotFoundError):
        path.replace(path)
