from fractions import Fraction

import pytest

from permission_aware_rag.chunking import CHUNK_SIZE, chunk_document
from permission_aware_rag.evaluation import (
    AnswerTrial,
    Measurement,
    Trial,
    best_measurement,
    build_answer_trial,
    build_trial,
    measure,
    measure_answers,
    with_section,
)
from permission_aware_rag.models import Chunk, Document, EvalCase

TARGET = "DOC-001-p0-c0"
OTHER = "DOC-002-p1-c0"


def hit(score: float, chunk_id: str) -> tuple[float, Chunk]:
    chunk = Chunk(
        chunk_id=chunk_id,
        doc_id=chunk_id.split("-p", maxsplit=1)[0],
        title="Titel",
        classification="Internal",
        allowed_groups=["it"],
        index=0,
        text=chunk_id,
    )
    return score, chunk


def trial(*hits: tuple[float, Chunk], target_visible: bool) -> Trial:
    return Trial(
        target_visible=target_visible, target_chunk_ids={TARGET}, hits=list(hits),
    )


VISIBLE = trial(hit(0.9, TARGET), target_visible=True)
HIDDEN = trial(target_visible=False)


@pytest.mark.parametrize(
    ("score", "found_at"),
    [
        (0.39, []),
        (0.50, [0.40, 0.45]),
        (0.51, [0.40, 0.45, 0.50]),
        (0.61, [0.40, 0.45, 0.50, 0.55, 0.60]),
    ],
)
def test_a_visible_target_is_found_only_above_the_threshold(
    score: float, found_at: list[float],
) -> None:
    trials = [trial(hit(score, TARGET), target_visible=True), HIDDEN]

    found = [
        item.threshold
        for item in measure(trials)
        if item.top_k == 1 and item.found_share == 1
    ]

    assert found == found_at


@pytest.mark.parametrize(
    ("scores", "silent_at"),
    [
        ([], [0.40, 0.45, 0.50, 0.55, 0.60]),
        ([0.50, 0.41], [0.50, 0.55, 0.60]),
        ([0.61, 0.41], []),
    ],
    ids=["a-user-who-sees-nothing", "exactly-at-a-threshold", "above-every-threshold"],
)
def test_a_hidden_target_is_silent_when_no_hit_is_above_the_threshold(
    scores: list[float], silent_at: list[float],
) -> None:
    hits = [hit(score, OTHER) for score in scores]
    trials = [VISIBLE, trial(*hits, target_visible=False)]

    for top_k in (1, 3, 5):
        silent = [
            item.threshold
            for item in measure(trials)
            if item.top_k == top_k and item.silent_share == 1
        ]

        assert silent == silent_at


@pytest.mark.parametrize(
    ("rank", "found_with"), [(1, {1, 3, 5}), (3, {3, 5}), (4, {5}), (6, set[int]())],
)
def test_a_target_counts_only_among_the_first_top_k_hits(
    rank: int, found_with: set[int],
) -> None:
    hits = [hit(0.9, OTHER) for _ in range(5)]
    hits.insert(rank - 1, hit(0.9, TARGET))
    trials = [trial(*hits, target_visible=True), HIDDEN]

    assert {item.top_k for item in measure(trials) if item.found_share} == found_with


def test_a_better_hit_does_not_lift_a_target_below_the_threshold() -> None:
    hits = [hit(0.9, OTHER), hit(0.42, TARGET)]
    trials = [trial(*hits, target_visible=True), HIDDEN]

    found = {
        (item.top_k, item.threshold) for item in measure(trials) if item.found_share
    }

    assert found == {(3, 0.40), (5, 0.40)}


def test_each_share_counts_only_its_own_trials() -> None:
    missed = trial(hit(0.9, OTHER), target_visible=True)
    noisy = trial(hit(0.9, OTHER), target_visible=False)

    shares = {
        (item.found_share, item.silent_share, item.total)
        for item in measure([VISIBLE, missed, missed, HIDDEN, noisy])
    }

    assert shares == {(Fraction(1, 3), Fraction(1, 2), Fraction(5, 6))}


def document(doc_id: str, groups: list[str]) -> Document:
    return Document(
        id=doc_id,
        title="Titel",
        department="IT",
        classification="Internal",
        owner="per.vall",
        allowed_groups=groups,
        last_modified=None,
        size_kb=1,
        text="x" * (CHUNK_SIZE + 1),
    )


FIRST, SECOND = 1, 11
DOCUMENTS = [document(f"DOC-{number:03d}", ["it"]) for number in range(12)]
DOCUMENTS[FIRST] = document("DOC-012", ["it", "hr"])
DOCUMENTS[SECOND] = document("DOC-012", ["it"])


def case_for(position: int) -> EvalCase:
    return EvalCase(
        case_id="case",
        query="Fråga?",
        document_id=DOCUMENTS[position].id,
        document_position=position,
    )


@pytest.mark.parametrize("hit_position", [FIRST, SECOND])
@pytest.mark.parametrize("target_position", [FIRST, SECOND])
def test_a_hit_in_another_document_with_the_same_id_is_not_the_target(
    target_position: int, hit_position: int,
) -> None:
    last_chunk = chunk_document(DOCUMENTS[hit_position], hit_position)[-1]
    built = build_trial(
        case_for(target_position), DOCUMENTS, ["it"], [(0.9, last_chunk)],
    )

    shares = {item.found_share for item in measure([built, HIDDEN])}

    assert shares == {int(hit_position == target_position)}


@pytest.mark.parametrize(
    ("position", "groups", "visible"),
    [
        (FIRST, ["alla-anstallda", "hr"], True),
        (SECOND, ["alla-anstallda", "hr"], False),
        (SECOND, [], False),
    ],
)
def test_the_groups_of_the_document_decide_what_is_visible_whatever_the_hits_say(
    position: int, groups: list[str], *, visible: bool,
) -> None:
    leaked = chunk_document(DOCUMENTS[position], position)[0]

    built = build_trial(case_for(position), DOCUMENTS, groups, [(0.9, leaked)])

    assert built.target_visible is visible


def measurement(
    top_k: int, threshold: float, found: Fraction, silent: Fraction,
) -> Measurement:
    return Measurement(
        top_k=top_k, threshold=threshold, found_share=found, silent_share=silent,
    )


def test_a_tie_goes_to_the_lowest_top_k_and_then_the_highest_threshold() -> None:
    half, less = Fraction(1, 2), Fraction(1, 3)
    winner = measurement(1, 0.45, half, half)
    measurements = [
        measurement(3, 0.60, half, half),
        measurement(1, 0.40, half, half),
        winner,
        measurement(1, 0.50, half, less),
    ]

    assert best_measurement(measurements) is winner
    assert best_measurement(measurements[::-1]) is winner


@pytest.mark.parametrize(
    ("low", "high", "best_top_k"),
    [
        ((Fraction(333, 1000), Fraction(0)), (Fraction(1, 3), Fraction(0)), 3),
        ((Fraction(3, 10), Fraction(0)), (Fraction(1, 10), Fraction(2, 10)), 1),
    ],
    ids=["equal-only-when-rounded", "equal-only-as-fractions"],
)
def test_the_sums_are_compared_as_exact_fractions(
    low: tuple[Fraction, Fraction], high: tuple[Fraction, Fraction], best_top_k: int,
) -> None:
    measurements = [measurement(1, 0.40, *low), measurement(3, 0.40, *high)]

    assert best_measurement(measurements).top_k == best_top_k


@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        ("", "# Mätning\n\n## Svar\n\nnya"),
        ("# Mätning\n\n## Svar\n\nförra", "# Mätning\n\n## Svar\n\nnya"),
        (
            "# Mätning\n\n## Svar\n\nförra\n\n### Mer\n\nförra\n\n## Hämtning\n\na",
            "# Mätning\n\n## Svar\n\nnya\n\n## Hämtning\n\na",
        ),
        (
            "# Mätning\n\n## Hämtning\n\na ## b\n\n### Mer\n\nc\n",
            "# Mätning\n\n## Hämtning\n\na ## b\n\n### Mer\n\nc\n\n## Svar\n\nnya",
        ),
        (
            "# Min rubrik\n\nMin text\n\n## Svar 2025\n\na\n\n## Svar\n\nförra\n",
            "# Min rubrik\n\nMin text\n\n## Svar 2025\n\na\n\n## Svar\n\nnya",
        ),
        ("## Hämtning\n\na", "# Mätning\n\n## Hämtning\n\na\n\n## Svar\n\nnya"),
        (
            "# Mätning\n\n## Not\n\na\n\n## Svar\n\nförra\n\n## Not\n\nb",
            "# Mätning\n\n## Not\n\na\n\n## Svar\n\nnya\n\n## Not\n\nb",
        ),
        (
            "# Mätning\n\n## Svar\n\nförra\n\n# Min rubrik\n\nMin text",
            "# Mätning\n\n## Svar\n\nnya\n\n# Min rubrik\n\nMin text",
        ),
        (
            "# Mätning\n\n## Svar\n\nförra\n\n## Kör\n\n```\n# kör om\neval\n```",
            "# Mätning\n\n## Svar\n\nnya\n\n## Kör\n\n```\n# kör om\neval\n```",
        ),
    ],
    ids=[
        "nothing-saved",
        "only-this-section",
        "this-section-first",
        "a-new-section-goes-last",
        "text-and-a-section-of-your-own",
        "no-title",
        "two-sections-of-your-own-with-the-same-heading",
        "text-under-a-top-heading-of-your-own",
        "a-comment-in-a-code-block-of-your-own",
    ],
)
def test_a_section_replaces_only_the_saved_one_with_the_same_heading(
    saved: str, expected: str,
) -> None:
    assert with_section(saved, "## Svar\n\nnya") == expected
    assert with_section(expected, "## Svar\n\nnya") == expected


def answer_trial(cited: set[str] | None, *, target_visible: bool) -> AnswerTrial:
    return AnswerTrial(
        target_visible=target_visible, target_chunk_ids={TARGET}, cited_chunk_ids=cited,
    )


def test_each_share_of_the_answers_counts_only_its_own_trials_and_outcome() -> None:
    no_support, rejected = None, set[str]()
    when_visible = [{TARGET}, {TARGET, OTHER}, {OTHER}, rejected, no_support]
    when_hidden = [{OTHER}, {OTHER}, rejected, no_support]

    measured = measure_answers([
        *[answer_trial(cited, target_visible=True) for cited in when_visible],
        *[answer_trial(cited, target_visible=False) for cited in when_hidden],
    ])

    assert measured.approved_share == Fraction(3, 5)
    assert measured.target_cited_share == Fraction(2, 5)
    assert measured.no_support_share == Fraction(1, 4)


@pytest.mark.parametrize("cited_position", [FIRST, SECOND])
@pytest.mark.parametrize("target_position", [FIRST, SECOND])
def test_a_citation_from_another_document_with_the_same_id_is_not_the_target(
    target_position: int, cited_position: int,
) -> None:
    last_chunk = chunk_document(DOCUMENTS[cited_position], cited_position)[-1]
    built = build_answer_trial(
        case_for(target_position), DOCUMENTS, ["it"], {last_chunk.chunk_id},
    )

    measured = measure_answers([built, answer_trial(None, target_visible=False)])

    assert measured.approved_share == 1
    assert measured.target_cited_share == int(cited_position == target_position)


OLD_ANSWERS = "## Svar\n\ngamla svaren\n\n### Mer\nrad"
NEW_ANSWERS = "## Svar\n\nnya svaren"
line_breaks = pytest.mark.parametrize(
    "line_break", ["\n", "\r\n", "\r"], ids=["lf", "crlf", "cr"],
)


@pytest.mark.xfail(reason="other text changes", strict=True)
@line_breaks
@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("\n\n# Mätning\n\n\n\n", "\n\n\n\n## Hämtning\n\n\n"),
        ("# Mätning\n", "\n# Eget"),
        ("# Mätning\n\n", "\n  \n\t\n## Hämtning\n"),
        ("# Mätning\n\n", "\n"),
    ],
    ids=["extra-blank-lines", "no-blank-lines", "blank-with-spaces", "at-the-end"],
)
def test_a_section_is_replaced_without_a_change_around_it(
    before: str, after: str, line_break: str,
) -> None:
    saved, expected = [
        f"{before}{section}{after}".replace("\n", line_break)
        for section in (OLD_ANSWERS, NEW_ANSWERS)
    ]

    assert with_section(saved, NEW_ANSWERS) == expected


@pytest.mark.xfail(reason="three of the twelve cases already pass")
@line_breaks
@pytest.mark.parametrize(
    ("saved", "added"),
    [
        ("# Mätning\n\n## Hämtning\nrad", "\n\n"),
        ("# Mätning\n\n## Hämtning\nrad\n", "\n"),
        ("# Mätning\n\n## Hämtning\nrad\n\n", ""),
        ("\n# Mätning\n\n\n## Hämtning\nrad\n\n\n", ""),
    ],
    ids=["no-line-break-last", "one-last", "two-last", "extra-blank-lines"],
)
def test_a_new_section_comes_last_after_a_blank_line(
    saved: str, added: str, line_break: str,
) -> None:
    saved = saved.replace("\n", line_break)

    expected = saved + f"{added}{NEW_ANSWERS}".replace("\n", line_break)
    assert with_section(saved, NEW_ANSWERS) == expected


@pytest.mark.xfail(reason="other text changes", strict=True)
def test_a_section_gets_the_first_line_break_of_a_file_that_mixes_them() -> None:
    saved = f"# Mätning\r\n\n{OLD_ANSWERS}\n\r\n# Eget\n"

    after = with_section(saved, NEW_ANSWERS)

    section = NEW_ANSWERS.replace("\n", "\r\n")
    assert after == f"# Mätning\r\n\n{section}\n\r\n# Eget\n"
