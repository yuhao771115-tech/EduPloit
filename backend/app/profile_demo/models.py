from typing import Annotated, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


Dimension = Literal[
    "academic_background",
    "knowledge_base",
    "learning_goals",
    "learning_difficulties",
    "learning_time",
    "resource_preferences",
    "application_interests",
]
INTERVIEW_DIMENSIONS: tuple[Dimension, ...] = get_args(Dimension)
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
OptionLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]
SelfReportedLevel = Literal["entry", "basic", "proficient", "advanced"]

FOUNDATION_STAGE_LEVELS: dict[str, SelfReportedLevel] = {
    "刚开始接触": "entry",
    "学过基础": "basic",
}


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FoundationOption(Shape):
    subject: OptionLabel
    stage: Literal["刚开始接触", "学过基础", "做过练习", "做过项目或实操"]

    @property
    def label(self) -> str:
        return f"{self.subject} · {self.stage}"


class GoalOption(Shape):
    label: OptionLabel
    goal_type: Literal["course", "goal"]


class QuestionDraft(Shape):
    dimension: Dimension
    scope: Literal["overall", "single_course"] = "overall"
    prompt: ShortText
    options: list[OptionLabel | FoundationOption | GoalOption] = Field(min_length=2, max_length=6)
    multiple: bool

    @property
    def option_labels(self) -> list[str]:
        return [option if isinstance(option, str) else option.label for option in self.options]

    @model_validator(mode="after")
    def check_options(self) -> "QuestionDraft":
        if len({label.casefold() for label in self.option_labels}) != len(self.options):
            raise ValueError("Question options must be distinct.")
        return self


class NextTurn(Shape):
    message: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    question: QuestionDraft | None


class Option(Shape):
    id: str
    label: str
    foundation: FoundationOption | None = None
    goal_type: Literal["course", "goal"] | None = None


class Question(Shape):
    id: UUID
    dimension: Dimension
    message: str
    prompt: str
    options: list[Option]
    multiple: bool


class AnswerRequest(Shape):
    question_id: UUID
    option_ids: list[str] = Field(default_factory=list, max_length=6)
    text: str = Field(default="", max_length=1200)
    skip: bool = False


class Turn(Shape):
    question: Question
    selected: list[str]
    text: str
    skipped: bool


class AcademicBackground(Shape):
    major: ShortText | None = None
    year: ShortText | None = None
    tools: ShortText | None = None


class SubjectKnowledge(Shape):
    subject: ShortText
    stage: ShortText | None = None
    self_reported_level: SelfReportedLevel | None = None
    studied_topics: list[ShortText] = Field(default_factory=list)
    next_topic: ShortText | None = None
    source: Literal["self_reported"] = "self_reported"


class LearningGoals(Shape):
    selected: list[ShortText] = Field(default_factory=list)
    current_courses: list[ShortText] = Field(default_factory=list)
    priority: ShortText | None = None
    other: ShortText | None = None


class AnswerQuote(Shape):
    turn: int = Field(ge=1)
    quote: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=240)]


class CourseGap(Shape):
    subject: ShortText
    topic: ShortText | None = None
    blocker: ShortText | None = None
    evidence: AnswerQuote


class LearningDifficulties(Shape):
    selected: list[ShortText] = Field(default_factory=list)
    example: ShortText | None = None
    course_gaps: list[CourseGap] = Field(default_factory=list)


class LearningTime(Shape):
    minutes: int | None = Field(default=None, ge=1, le=10080)
    period: Literal["每次", "每天", "每周"] | None = None
    uncertain: bool = False


class ResourcePreferences(Shape):
    formats: list[ShortText] = Field(default_factory=list)
    first_choice: ShortText | None = None
    other: ShortText | None = None


class ApplicationInterests(Shape):
    themes: list[ShortText] = Field(default_factory=list)
    other: ShortText | None = None


class Profile(Shape):
    schema_version: Literal[1] = 1
    academic_background: AcademicBackground = Field(default_factory=AcademicBackground)
    knowledge_base: list[SubjectKnowledge] = Field(default_factory=list)
    learning_goals: LearningGoals = Field(default_factory=LearningGoals)
    learning_difficulties: LearningDifficulties = Field(default_factory=LearningDifficulties)
    learning_time: LearningTime = Field(default_factory=LearningTime)
    resource_preferences: ResourcePreferences = Field(default_factory=ResourcePreferences)
    application_interests: ApplicationInterests = Field(default_factory=ApplicationInterests)


class Evidence(AnswerQuote):
    dimension: Dimension


class GeneratedProfile(Shape):
    profile: Profile
    evidence: list[Evidence]


FeedbackPreference = Literal["hint_first", "explain_mistake", "walkthrough"]


class FeedbackPreferenceUpdate(Shape):
    preference: FeedbackPreference | None


class ProfileResult(Profile):
    evidence: list[Evidence] = Field(default_factory=list)
    feedback_preference: FeedbackPreference | None = None


class InterviewView(Shape):
    id: UUID
    question: Question | None
    history: list[Turn]
    max_turns: int
    profile: ProfileResult | None
