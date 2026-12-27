"""
Pydantic v2 schemas for Agent 2 - Resume Screener.

These models define the exact structured output we force the LLM to
produce. Using a schema (rather than trusting free-form JSON) means
downstream agents in the HireFlow pipeline can rely on a stable contract.
"""

from __future__ import annotations

from enum import Enum
from typing import List

from pydantic import BaseModel, Field, field_validator


class Recommendation(str, Enum):
    STRONG_YES = "strong_yes"
    YES = "yes"
    MAYBE = "maybe"
    NO = "no"


class JobRequirements(BaseModel):
    """Input: the skills/requirements a job posting demands."""

    title: str = Field(..., description="Job title, e.g. 'Senior Backend Engineer'")
    required_skills: List[str] = Field(
        ..., description="Hard requirements the candidate must have"
    )
    nice_to_have_skills: List[str] = Field(
        default_factory=list, description="Bonus skills, not mandatory"
    )
    min_years_experience: int = Field(
        default=0, ge=0, description="Minimum years of relevant experience"
    )


class ResumeMatchResult(BaseModel):
    """Output: the structured verdict for one resume against one job."""

    match_score: int = Field(
        ..., ge=0, le=100, description="Overall fit score from 0-100"
    )
    matched_skills: List[str] = Field(
        default_factory=list, description="Required/nice-to-have skills found in the resume"
    )
    missing_skills: List[str] = Field(
        default_factory=list, description="Required skills NOT found in the resume"
    )
    recommendation: Recommendation = Field(
        ..., description="Categorical hiring recommendation"
    )
    reasoning: str = Field(
        ..., description="2-4 sentence explanation grounded in the rubric"
    )

    @field_validator("match_score")
    @classmethod
    def clamp_score(cls, v: int) -> int:
        # Defensive clamp in case the model drifts slightly outside range
        return max(0, min(100, v))


class ScoringRequest(BaseModel):
    """Convenience wrapper bundling one job + one resume for the pipeline."""

    job: JobRequirements
    resume_text: str
    candidate_id: str = Field(
        default="unknown", description="Used for logging / cache keys / reporting"
    )