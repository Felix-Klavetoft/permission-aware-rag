import re
from dataclasses import dataclass
from fractions import Fraction
lazy from collections.abc import Sequence

from permission_aware_rag.chunking import chunk_document
from permission_aware_rag.embeddings import EMBEDDING_MODEL
from permission_aware_rag.llm import LLM_MODEL
lazy from permission_aware_rag.models import Chunk, Document, EvalCase

TITLE = "# Mätning"
LINE_BREAK = re.compile(r"\r\n?|\n")
LINE_START = r"(?<![^\r\n])"
LINE_END = r"(?![^\r\n])"
NEXT_LINE_WITH_TEXT = r"\s*[\r\n](?!##? )[^\r\n]*\S[^\r\n]*"
TOP_KS = (1, 3, 5)
THRESHOLDS = (0.40, 0.45, 0.50, 0.55, 0.60)


@dataclass(slots=True, kw_only=True)
class Trial:
    target_visible: bool
    target_chunk_ids: set[str]
    hits: list[tuple[float, Chunk]]


@dataclass(slots=True, kw_only=True)
class Measurement:
    top_k: int
    threshold: float
    found_share: Fraction
    silent_share: Fraction

    @property
    def total(self) -> Fraction:
        return self.found_share + self.silent_share


@dataclass(slots=True, kw_only=True)
class AnswerTrial:
    target_visible: bool
    target_chunk_ids: set[str]
    cited_chunk_ids: set[str] | None

    @property
    def has_no_support(self) -> bool:
        return self.cited_chunk_ids is None

    @property
    def is_approved(self) -> bool:
        return bool(self.cited_chunk_ids)

    @property
    def cites_target(self) -> bool:
        return bool(self.target_chunk_ids & (self.cited_chunk_ids or set()))


@dataclass(slots=True, kw_only=True)
class AnswerMeasurement:
    approved_share: Fraction
    target_cited_share: Fraction
    no_support_share: Fraction


def may_see_target(
    case: EvalCase, documents: list[Document], user_groups: list[str],
) -> bool:
    target = documents[case.document_position]
    return bool(set(user_groups) & set(target.allowed_groups))


def _target_chunk_ids(case: EvalCase, documents: list[Document]) -> set[str]:
    position = case.document_position
    return {chunk.chunk_id for chunk in chunk_document(documents[position], position)}


def build_trial(
    case: EvalCase,
    documents: list[Document],
    user_groups: list[str],
    hits: list[tuple[float, Chunk]],
) -> Trial:
    return Trial(
        target_visible=may_see_target(case, documents, user_groups),
        target_chunk_ids=_target_chunk_ids(case, documents),
        hits=hits,
    )


def build_answer_trial(
    case: EvalCase,
    documents: list[Document],
    user_groups: list[str],
    cited_chunk_ids: set[str] | None,
) -> AnswerTrial:
    return AnswerTrial(
        target_visible=may_see_target(case, documents, user_groups),
        target_chunk_ids=_target_chunk_ids(case, documents),
        cited_chunk_ids=cited_chunk_ids,
    )


def _is_found(trial: Trial, top_k: int, threshold: float) -> bool:
    return any(
        score > threshold and chunk.chunk_id in trial.target_chunk_ids
        for score, chunk in trial.hits[:top_k]
    )


def _is_silent(trial: Trial, top_k: int, threshold: float) -> bool:
    return not any(score > threshold for score, _chunk in trial.hits[:top_k])


def measure(trials: list[Trial]) -> list[Measurement]:
    visible = [trial for trial in trials if trial.target_visible]
    hidden = [trial for trial in trials if not trial.target_visible]
    return [
        Measurement(
            top_k=top_k,
            threshold=threshold,
            found_share=Fraction(
                sum(_is_found(trial, top_k, threshold) for trial in visible),
                len(visible),
            ),
            silent_share=Fraction(
                sum(_is_silent(trial, top_k, threshold) for trial in hidden),
                len(hidden),
            ),
        )
        for top_k in TOP_KS
        for threshold in THRESHOLDS
    ]


def best_measurement(measurements: list[Measurement]) -> Measurement:
    return max(
        measurements, key=lambda item: (item.total, -item.top_k, item.threshold),
    )


def measure_answers(trials: list[AnswerTrial]) -> AnswerMeasurement:
    visible = [trial for trial in trials if trial.target_visible]
    hidden = [trial for trial in trials if not trial.target_visible]
    return AnswerMeasurement(
        approved_share=Fraction(
            sum(trial.is_approved for trial in visible), len(visible),
        ),
        target_cited_share=Fraction(
            sum(trial.cites_target for trial in visible), len(visible),
        ),
        no_support_share=Fraction(
            sum(trial.has_no_support for trial in hidden), len(hidden),
        ),
    )


def _count_lines(
    questions: int, users: int, trials: Sequence[Trial | AnswerTrial],
) -> list[str]:
    visible = sum(trial.target_visible for trial in trials)
    return [
        f"- Frågor: {questions}",
        f"- Användare: {users}",
        f"- Fall med synligt måldokument: {visible}",
        f"- Fall med osynligt måldokument: {len(trials) - visible}",
    ]


def build_retrieval_section(questions: int, users: int, trials: list[Trial]) -> str:
    measurements = measure(trials)
    best = best_measurement(measurements)
    lines = [
        "## Hämtning",
        "",
        f"- Embeddingsmodell: {EMBEDDING_MODEL}",
        *_count_lines(questions, users, trials),
        "",
        (
            "| top_k | Tröskel | Synliga måldokument som hittas "
            "| Osynliga måldokument utan träff | Summa |"
        ),
        "| ---: | ---: | ---: | ---: | ---: |",
        *(
            f"| {item.top_k} | {item.threshold:.2f} | {item.found_share:.3f} "
            f"| {item.silent_share:.3f} | {item.total:.3f} |"
            for item in measurements
        ),
        "",
        f"Bäst: top_k {best.top_k} och tröskel {best.threshold:.2f}",
    ]
    return "\n".join(lines)


def build_answer_section(
    questions: int, users: int, trials: list[AnswerTrial], top_k: int, threshold: float,
) -> str:
    measurement = measure_answers(trials)
    lines = [
        "## Svar",
        "",
        f"- Svarsmodell: {LLM_MODEL}",
        f"- Embeddingsmodell: {EMBEDDING_MODEL}",
        f"- top_k: {top_k}",
        f"- Tröskel: {threshold:.2f}",
        *_count_lines(questions, users, trials),
        "",
        "| Mått | Andel |",
        "| --- | ---: |",
        (
            "| Godkända svar när måldokumentet är synligt "
            f"| {measurement.approved_share:.3f} |"
        ),
        (
            "| Godkända svar som citerar måldokumentet när det är synligt "
            f"| {measurement.target_cited_share:.3f} |"
        ),
        (
            '| "Inget underlag för frågan" när måldokumentet är osynligt '
            f"| {measurement.no_support_share:.3f} |"
        ),
    ]
    return "\n".join(lines)


def with_section(saved: str, section: str, line_break_if_none: str = "\n") -> str:
    first_break = LINE_BREAK.search(saved)
    line_break = first_break[0] if first_break else line_break_if_none
    new_section = section.replace("\n", line_break)
    heading = re.escape(section.partition("\n")[0])
    saved_section = re.search(
        rf"{LINE_START}{heading}{LINE_END}(?:{NEXT_LINE_WITH_TEXT})*", saved,
    )
    if saved_section:
        before, after = saved[: saved_section.start()], saved[saved_section.end() :]
        text = f"{before}{new_section}{after}"
    else:
        content = saved.rstrip("\r\n")
        last_breaks = LINE_BREAK.findall(saved.removeprefix(content))
        missing_breaks = max(0, 2 - len(last_breaks)) if content else 0
        text = f"{saved}{line_break * missing_breaks}{new_section}"
    if text.lstrip("\r\n").startswith("## "):
        return f"{TITLE}{line_break * 2}{text}"
    return text
