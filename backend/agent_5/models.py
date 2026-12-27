"""
Pydantic v2 schemas for Agent 5 - Answer Evaluator.

Key design point: AnswerType branches the PROMPT (different rubric for
speech vs. code), but both branches produce the exact same
AnswerEvaluation shape. That's what lets Agent 7 downstream consume
evaluations without caring whether a given answer came from a human-led
interview, an AI-led interview (Agent 6's transcription), or a submitted
coding exercise.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class AnswerType(str, Enum):
    SPEECH = "speech"  # transcribed spoken answer (human-led or Agent 6 AI-led interview)
    CODE = "code"  # submitted coding exercise


class Recommendation(str, Enum):
    STRONG_YES = "strong_yes"
    YES = "yes"
    MAYBE = "maybe"
    NO = "no"


class QuestionAnswerPair(BaseModel):
    """One question + the candidate's answer to it, tagged with its source type."""

    question: str
    answer_text: str = Field(
        ..., description="Transcribed speech, or raw submitted source code"
    )
    answer_type: AnswerType
    category: Optional[str] = Field(
        default=None, description="e.g. technical / behavioral / gap_focused, from Agent 3"
    )
    code_language: Optional[str] = Field(
        default=None, description="Required when answer_type is 'code', e.g. 'python'"
    )

    @field_validator("code_language")
    @classmethod
    def require_language_for_code(cls, v, info):
        # Soft validation only - a missing language shouldn't hard-fail the
        # pipeline, the prompt can still ask the model to infer it.
        return v


class AnswerEvaluation(BaseModel):
    """
    The SHARED output shape for both branches (speech and code).
    Agent 7 only ever needs to look at this shape - never at answer_type.
    """

    score: int = Field(..., ge=0, le=100, description="0-100 score for this single answer")
    reasoning: str = Field(..., description="2-4 sentences explaining the score")
    recommendation: Recommendation = Field(
        ..., description="Categorical verdict for this single answer"
    )

    @field_validator("score")
    @classmethod
    def clamp_score(cls, v: int) -> int:
        return max(0, min(100, v))


class EvaluatedAnswer(BaseModel):
    """One QuestionAnswerPair paired with its resulting evaluation - for reporting."""

    question: str
    answer_type: AnswerType
    category: Optional[str] = None
    evaluation: AnswerEvaluation


class FinalEvaluationResult(BaseModel):
    """
    Aggregated result across ALL of a candidate's answers - the final hiring
    recommendation this agent is responsible for producing.
    """

    candidate_id: str
    overall_score: int = Field(..., ge=0, le=100)
    overall_recommendation: Recommendation
    summary_reasoning: str = Field(
        ..., description="2-4 sentences synthesizing performance across all answers"
    )
    per_answer_results: List[EvaluatedAnswer]