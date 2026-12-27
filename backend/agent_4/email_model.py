"""
Pydantic v2 schemas for Agent 4 - Email Sender.

Deliberately split into two concerns that mirror the two functions in this
agent:
- EmailContent: what Gemini generates (subject + body only)
- EmailDeliveryRequest: what the (non-AI) Resend send step needs

Notice EmailGenRequest does NOT include match_score, missing_skills, or
interview questions. That's intentional - those are internal HireFlow/
Agent 2/Agent 3 artifacts, not things a candidate should ever see in their
inbox. Keeping them out of the schema that feeds the prompt is a stronger
guarantee than just telling the model not to mention them.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, EmailStr, Field


class EmailGenRequest(BaseModel):
    """Input to the CONTENT GENERATION step only - no scoring/gap data on purpose."""

    candidate_name: str
    job_title: str
    company_name: str = Field(..., description="The HIRING company's name - emails go out under this, never HireFlow AI")
    hiring_manager_name: str = Field(..., description="Who the email is signed by")
    next_step: str = Field(
        default="a short interview",
        description="What happens next, kept vague/high-level, e.g. 'a 30-minute video interview'",
    )
    scheduling_link: str = Field(..., description="Calendly/scheduling URL the candidate uses to pick a time")


class EmailContent(BaseModel):
    """Output of the LLM generation step."""

    subject: str = Field(..., description="Email subject line")
    body: str = Field(..., description="Full email body, plain text, ready to send")


class EmailDeliveryRequest(BaseModel):
    """Input to the (non-AI) SEND step. Combines generated content + delivery details."""

    to_email: EmailStr
    to_name: str
    from_email: EmailStr
    from_name: str
    content: EmailContent
    dedupe_key: str = Field(
        ..., description="Stable key (e.g. candidate_id+job_id) used to prevent duplicate sends"
    )


class EmailDeliveryResult(BaseModel):
    """Output of the send step."""

    success: bool
    resend_id: Optional[str] = None
    error: Optional[str] = None
    was_duplicate_skip: bool = False