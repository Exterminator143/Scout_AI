"""
schemas.py
Pydantic v2 models for Agent 1 (JD Parser).

This is the single source of truth for the JSON shape the LLM must return.
PydanticOutputParser turns this model into format instructions that get
embedded directly in the prompt -- showing Gemini the exact schema instead
of describing it in prose.
"""

from typing import List, Optional

from pydantic import BaseModel, Field


class JDSchema(BaseModel):
    """Structured representation of a parsed job description."""

    title: str = Field(
        description="The job title, cleaned and normalized (e.g. 'Senior Backend Engineer')"
    )
    skills: List[str] = Field(
        default_factory=list,
        description="Required technical and soft skills, as short individual strings",
    )
    experience_years: Optional[str] = Field(
        default=None,
        description="Required years of experience as stated, e.g. '3-5 years'. Null if not mentioned.",
    )
    responsibilities: List[str] = Field(
        default_factory=list,
        description="Key job responsibilities, as short individual bullet strings",
    )
    education: Optional[str] = Field(
        default=None,
        description="Minimum education requirement if mentioned, else null",
    )
    employment_type: Optional[str] = Field(
        default=None,
        description="Full-time, Part-time, Contract, Internship, etc., if mentioned, else null",
    )