import re
import shlex

import pytest

from tests.conftest import ROOT

MISSING_ON_MACOS = [
    (
        r"""\bsed\s(?:[^|;]*\s)?(?:-[A-Za-z]*i(?:''|"")?|--in-place)(?=\s|$)""",
        "BSD sed kräver en ändelse, skriv sed -i.bak och ta bort kopian",
    ),
    (
        r"\b(?:grep\s(?:[^|;]*\s)?-[A-Za-z]*P|stat\s+-c|date\s+-d|head\s+-n\s*-\d)",
        "flaggan finns bara i GNU-verktygen",
    ),
    (
        r"\$\{\w+\[\s*-\d",
        "Bash 3.2 har inga negativa index, skriv ${a[${#a[@]} - 1]}",
    ),
    (
        r"""\$\{\w+/(?:[^{}]|\{[^{}]*\})+?/["']""",
        "Bash 3.2 skriver ut citattecknen, dela texten med %% och # i stället",
    ),
    (
        r"\b(?:mapfile|readarray|coproc)\b|&>>|\|&",
        "finns inte i Bash 3.2",
    ),
    (
        r"\b(?:declare|local|typeset|readonly)\s+-\w*[Ang]",
        "Bash 3.2 har inte flaggorna -A, -n och -g",
    ),
    (
        r"\$\{\w+(?:\[[^]]*\])?(?:\^|,|@[A-Za-z]\})",
        "Bash 3.2 kan inte ändra skiftläge eller form i ${}",
    ),
]


def macos_problems(script: str) -> list[str]:
    return [
        f"{number}: {problem}"
        for number, line in enumerate(script.splitlines(), start=1)
        for pattern, problem in MISSING_ON_MACOS
        if re.search(pattern, line)
    ]


@pytest.mark.parametrize(
    "line",
    [
        pytest.param('sed -i "s|$app|<APP>|g" "$out/stdout"', id="in-place-no-suffix"),
        pytest.param('last="${sides[-1]}"', id="negative-index"),
        pytest.param(
            """printf '%s' "${text/"$old"/"$new"}" > "$file\"""",
            id="quotes-in-a-replacement",
        ),
        pytest.param("declare -A results", id="associative-array"),
        "sed -E -i '' 's/a/b/' file",
        "sed -i'' 's/a/b/' file",
        "sed --in-place 's/a/b/' file",
        "grep -oP 'a(?=b)' file",
        "stat -c %s file",
        "date -d yesterday",
        "head -n -1 file",
        "mapfile -t lines < file",
        'printf "%s" "${name^^}"',
        'printf "%s" "${names[0],,}"',
        "make &>> log",
        "make |& tee log",
    ],
)
def test_a_line_that_fails_on_macos_is_found(line: str) -> None:
    assert len(macos_problems(f"set -eu\n{line}\n")) == 1


@pytest.mark.parametrize(
    "line",
    [
        "sed -i.bak 's/a/b/' file",
        "sed 's/a/b/' file | grep -i b",
        'last="${sides[${#sides[@]} - 1]}"',
        """printf '%s%s%s' "${text%%"$old"*}" "$new" "${text#*"$old"}\"""",
        'path="${name//-/_}/"',
        "declare -p mutants",
        "local -a names",
        "head -n 1 file",
    ],
)
def test_a_portable_line_is_left_alone(line: str) -> None:
    assert macos_problems(line) == []


def test_no_shell_script_uses_what_macos_lacks() -> None:
    offenders = [
        f"{path.relative_to(ROOT).as_posix()}:{problem}"
        for path in sorted((ROOT / "scripts").glob("*.sh"))
        for problem in macos_problems(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []


def test_each_lock_mutant_changes_a_text_that_is_in_one_place() -> None:
    script = (ROOT / "scripts" / "lock_mutants.sh").read_text(encoding="utf-8")
    files = dict(re.findall(r"^([A-Z])=(\S+\.py)$", script, re.MULTILINE))
    mutants = shlex.split(script.partition("\nmutants=(")[2].partition("\n)\n")[0])
    places: dict[str, int] = {}
    for mutant in mutants:
        name, file, old, _ = mutant.split("|", 3)
        source = (ROOT / files[file.removeprefix("$")]).read_text(encoding="utf-8")
        places[name] = source.count(old)

    assert places
    assert {name: count for name, count in places.items() if count != 1} == {}
