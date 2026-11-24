from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import floor, isfinite, sqrt
from typing import Literal

from pydantic import BaseModel


EvidenceAxis = Literal["concept_understanding", "problem_solving", "practical_application", "transfer", "retention"]
Axis = EvidenceAxis | Literal["plan_execution"]
REQUIREMENTS: dict[EvidenceAxis, tuple[int, int]] = {
    "concept_understanding": (3, 2),
    "problem_solving": (3, 2),
    "practical_application": (2, 1),
    "transfer": (2, 1),
    "retention": (2, 2),
}


@dataclass(frozen=True)
class ScoredEvidence:
    source_id: str
    axis: EvidenceAxis
    skill: str
    evaluated_at: datetime
    earned: float
    maximum: float
    first_independent_attempt: bool
    first_passed_at: datetime | None = None


@dataclass(frozen=True)
class PlanStep:
    id: str
    due_at: datetime
    completed_at: datetime | None = None


class AxisScore(BaseModel):
    axis: Axis
    status: Literal["pending", "insufficient", "assessed"]
    score: int | None
    samples: int
    skills: list["SkillContribution"] = []
    on_time: int | None = None


class SkillContribution(BaseModel):
    skill: str
    samples: int
    average: float
    weight: float


class Assessment(BaseModel):
    rule_version: int = 2
    as_of: datetime
    axes: list[AxisScore]


def axis_score(axis: Axis, samples: int, ratio: float | None) -> AxisScore:
    status = "assessed" if ratio is not None else "insufficient" if samples else "pending"
    return AxisScore(axis=axis, status=status, score=None if ratio is None else floor(ratio * 100 + 0.5), samples=samples)


def evaluate(evidence: Iterable[ScoredEvidence], steps: Iterable[PlanStep], as_of: datetime) -> Assessment:
    groups: dict[EvidenceAxis, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    seen_sources: set[tuple[EvidenceAxis, str]] = set()
    seen_reviews: set[tuple[str, datetime]] = set()
    for event in sorted(evidence, key=lambda item: item.evaluated_at):
        if not event.first_independent_attempt or not as_of - timedelta(days=30) <= event.evaluated_at <= as_of:
            continue
        if not isfinite(event.maximum) or event.maximum <= 0 or not 0 <= event.earned <= event.maximum:
            continue
        source = (event.axis, event.source_id)
        if source in seen_sources:
            continue
        if event.axis == "retention":
            if event.first_passed_at is None:
                continue
            review = (event.skill, event.first_passed_at)
            delay = event.evaluated_at - event.first_passed_at
            if review in seen_reviews or not timedelta(days=2) <= delay <= timedelta(days=14):
                continue
            seen_reviews.add(review)
        seen_sources.add(source)
        groups[event.axis][event.skill].append(event.earned / event.maximum)

    axes = []
    for axis, (min_samples, min_skills) in REQUIREMENTS.items():
        skills = groups[axis]
        samples = sum(map(len, skills.values()))
        ratio = None
        contributions = []
        if samples >= min_samples and len(skills) >= min_skills:
            total_weight = sum(sqrt(len(scores)) for scores in skills.values())
            contributions = [SkillContribution(
                skill=skill, samples=len(scores), average=sum(scores) / len(scores), weight=sqrt(len(scores)) / total_weight,
            ) for skill, scores in sorted(skills.items())]
            ratio = sum(item.average * item.weight for item in contributions)
        result = axis_score(axis, samples, ratio)
        result.skills = contributions
        axes.append(result)

    confirmed = {item.id: item for item in steps}
    due = [item for item in confirmed.values() if as_of - timedelta(days=14) <= item.due_at <= as_of]
    completed_on_time = sum(item.completed_at is not None and item.completed_at <= item.due_at for item in due)
    plan = axis_score("plan_execution", len(due), completed_on_time / len(due) if len(due) >= 3 else None)
    plan.on_time = completed_on_time
    axes.append(plan)
    return Assessment(as_of=as_of, axes=axes)
