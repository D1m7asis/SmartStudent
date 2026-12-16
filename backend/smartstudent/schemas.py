from typing import Literal

from pydantic import BaseModel, Field


class CourseInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class SessionInput(BaseModel):
    course_id: str | None = None
    title: str = Field(default="Лекция", min_length=1, max_length=200)


class QuestionInput(BaseModel):
    telemost: bool = False
    remote: bool = False
    text: str = Field(min_length=1, max_length=2000)


class Analysis(BaseModel):
    kind: Literal["question", "explanation", "topic_change", "organizational", "rhetorical"]
    question: str = Field(default="", max_length=2000)
    topic: str = Field(default="", max_length=200)
    answered: bool = False


class Preparation(BaseModel):
    topic: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=4000)
    questions: list[str] = Field(default_factory=list, max_length=3)


class Answer(BaseModel):
    short: str = Field(min_length=1, max_length=3000)
    explanation: str = Field(default="", max_length=6000)
    example: str = Field(default="", max_length=2000)
    source_ids: list[str] = Field(default_factory=list, max_length=10)
    limitation: str = Field(default="", max_length=1500)
