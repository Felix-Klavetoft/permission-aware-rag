import ast
import io
import sys
from pathlib import Path

from permission_aware_rag.console import write_line
from tests.conftest import LINE_BREAKS, LINE_BREAKS_ESCAPED, ROOT

STREAMS = {"stdout", "stderr", "__stdout__", "__stderr__"}
WRITES = {"write", "writelines"}


class RecordingStream(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.writes: list[str] = []

    def write(self, s: str, /) -> int:
        self.writes.append(s)
        return super().write(s)


def test_text_and_newline_are_written_separately_like_print() -> None:
    stream = RecordingStream()

    write_line("rad", stream)

    assert stream.writes == ["rad", "\n"]


def test_write_line_escapes_each_line_break_and_nothing_else() -> None:
    characters = [chr(code) for code in range(sys.maxunicode + 1)]
    line_breaks = [char for char in characters if len(f"a{char}b".splitlines()) > 1]
    others = "".join(char for char in characters if char not in line_breaks)
    stream = io.StringIO(newline="")

    write_line("".join(line_breaks) + others, stream)

    assert "".join(line_breaks) == LINE_BREAKS
    assert stream.getvalue() == f"{LINE_BREAKS_ESCAPED}{others}\n"


def _writes_to_a_standard_stream(call: ast.Call) -> bool:
    function = call.func
    if isinstance(function, ast.Name):
        return function.id == "print"
    return (
        isinstance(function, ast.Attribute)
        and function.attr in WRITES
        and isinstance(function.value, ast.Attribute)
        and function.value.attr in STREAMS
        and isinstance(function.value.value, ast.Name)
        and function.value.value.id == "sys"
    )


def _project_sources() -> list[Path]:
    return [
        *sorted(ROOT.glob("*.py")),
        *sorted((ROOT / "src").rglob("*.py")),
        *sorted((ROOT / "tests").rglob("*.py")),
    ]


def test_only_console_writes_to_stdout_and_stderr() -> None:
    owner = Path(write_line.__code__.co_filename).resolve()
    offenders = [
        f"{source.relative_to(ROOT).as_posix()}:{node.lineno}"
        for source in _project_sources()
        if source.resolve() != owner
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and _writes_to_a_standard_stream(node)
    ]

    assert offenders == [], "skriv med write_line i permission_aware_rag/console.py"
