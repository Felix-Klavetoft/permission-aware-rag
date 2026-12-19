import sys
from typing import TextIO


def write_line(text: str, stream: TextIO | None = None) -> None:
    target = sys.stdout if stream is None else stream
    if target is not None:
        target.write(text)
        target.write("\n")
