import re
from dataclasses import dataclass
from fractions import Fraction

from permission_aware_rag.chunking import chunk_document
from permission_aware_rag.embeddings import EMBEDDING_MODEL
lazy from permission_aware_rag.models import Chunk, Document, EvalCase

TITLE = "# Mätning"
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


def _count_lines(questions: int, users: int, trials: list[Trial]) -> list[str]:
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


def with_section(saved: str, section: str) -> str:
    before, *saved_sections = re.split(r"^(?=## )", saved, flags=re.MULTILINE)
    parts = [
        before.rstrip("\n") or TITLE, *[part.rstrip("\n") for part in saved_sections],
    ]
    headings = [part.partition("\n")[0] for part in parts]
    heading = section.partition("\n")[0]
    position = headings.index(heading) if heading in headings else len(parts)
    return "\n\n".join([*parts[:position], section, *parts[position + 1 :]])
