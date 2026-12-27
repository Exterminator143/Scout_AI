"""
Agent 3 - Interview Question Generator schemas.

Builds on top of the shared models.py (same schemas Agent 2 uses for
JobRequirements / ResumeMatchResult). This is the "agent chaining" part:
Agent 3's input is Agent 2's structured OUTPUT, not the raw resume text.
That's what lets it ask about specific gaps and strengths instead of
generic questions.
"""

from __future__ import annotations

from enum import Enum
from typing import List

from pydantic import BaseModel, Field

if __package__:
    from .models import JobRequirements, ResumeMatchResult
else:
    from models import JobRequirements, ResumeMatchResult


class QuestionCategory(str, Enum):
    TECHNICAL = "technical"
    BEHAVIORAL = "behavioral"
    GAP_FOCUSED = "gap_focused"


class InterviewQuestion(BaseModel):
    category: QuestionCategory
    question: str = Field(..., description="The interview question itself")
    rationale: str = Field(
        ..., description="One sentence: why this question, tied to this candidate's specific profile"
    )


class InterviewQuestionSet(BaseModel):
    """Output: exactly 8 questions - 3 technical, 3 behavioral, 2 gap-focused... 8 total."""

    candidate_id: str
    questions: List[InterviewQuestion] = Field(
        ..., min_length=8, max_length=8, description="Exactly 8 questions total"
    )

    def by_category(self, category: QuestionCategory) -> List[InterviewQuestion]:
        return [q for q in self.questions if q.category == category]


class InterviewGenRequest(BaseModel):
    """Input: chained from Agent 1 (job) + Agent 2 (match_result), not the raw resume."""

    job: JobRequirements
    match_result: ResumeMatchResult  # Agent 2's structured analysis
    candidate_id: str = "unknown"
    candidate_name: str = "the candidate"