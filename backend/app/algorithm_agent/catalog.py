from contextlib import nullcontext
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database


Language = Literal["python", "cpp"]
LANGUAGE_NAMES = {"python": "Python", "cpp": "C/C++"}


@dataclass(frozen=True)
class Choice:
    topic: str
    prompt: str
    options: tuple[str, ...]
    correct: int
    explanation: str
    source_url: str


@dataclass(frozen=True)
class Case:
    inputs: tuple[list[int] | int, ...]
    expected: int


@dataclass(frozen=True)
class Problem:
    title: str
    topic: str
    difficulty: int
    prompt: str
    starter: str
    cases: tuple[Case, ...]
    parameters: tuple[str, ...]
    language: Language
    source_url: str

    def public(self, problem_id: str) -> dict:
        return {
            "id": problem_id, "title": self.title, "topic": self.topic, "difficulty": self.difficulty,
            "language": self.language, "prompt": self.prompt, "starter": self.starter, "example": self.cases[0],
            "parameters": self.parameters, "source_url": self.source_url,
        }


def parameter_names(parameters: tuple[str, ...], language: Language) -> list[str]:
    names = []
    for parameter in parameters:
        name = parameter.removesuffix("[]")
        names.append(name)
        if language == "cpp" and parameter.endswith("[]"):
            names.append(f"{name}_len")
    return names


def starter_code(parameters: tuple[str, ...], language: Language) -> str:
    if language == "python":
        return f"def solve({', '.join(parameter_names(parameters, language))}):\n    pass\n"
    declarations = []
    for parameter in parameters:
        declarations.append(f"int {parameter}")
        if parameter.endswith("[]"):
            declarations.append(f"int {parameter[:-2]}_len")
    return f"long long solve({', '.join(declarations)}) {{\n    // 在这里实现算法\n}}\n"


def read_bank(bank: Literal["python", "cpp", "training"], language: Language, *, problem_id: str | None = None,
              connection: Connection | None = None) -> tuple[dict[str, Choice], dict[str, Problem]]:
    matching = "AND id = :id" if problem_id is not None else ""
    with nullcontext(connection) if connection is not None else database.get_engine().connect() as conn:
        rows = conn.execute(text(f"""
            SELECT id, kind, title, topic, difficulty, source_url, content
            FROM algorithm_questions WHERE bank = :bank {matching} ORDER BY position
        """), {"bank": bank, "id": problem_id}).all()
    choices = {}
    coding = {}
    for row in rows:
        details = row.content
        if row.kind == "choice":
            choices[row.id] = Choice(row.topic, details["prompt"], tuple(details["options"]), details["correct"],
                                     details["explanation"], row.source_url)
        else:
            parameters = tuple(details["parameters"])
            coding[row.id] = Problem(
                row.title, row.topic, row.difficulty, details["prompt"],
                details.get("starter") or starter_code(parameters, language),
                tuple(Case(tuple(inputs), expected) for inputs, expected in details["cases"]),
                parameters, language, row.source_url,
            )
    return choices, coding
