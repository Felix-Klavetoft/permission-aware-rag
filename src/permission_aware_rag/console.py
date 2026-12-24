import re
import sys
from typing import TextIO

LINE_BREAK = re.compile(r"[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")


def on_one_line(text: str) -> str:
    return LINE_BREAK.sub(lambda found: repr(found[0])[1:-1], text)


def write_text(text: str, stream: TextIO | None = None) -> None:
    target = sys.stdout if stream is None else stream
    if target is not None:
        target.write(text)
        target.write("\n")


def write_line(text: str, stream: TextIO | None = None) -> None:
    write_text(on_one_line(text), stream)
