"""
Agent 2 - Resume Screener / Matcher

Compares a resume against a job's required skills and returns a 0-100
match score with structured reasoning. Built to slot directly into the
HireFlow AI pipeline after Agent 1 (JD Parser).

Design choices:
- temperature=0.1: scoring needs to be reproducible. Same resume run twice
  should land in the same rubric band, ideally within a couple points.
- Explicit scoring rubric baked into the prompt: without concrete bands,
  the model's internal notion of "what is an 80" drifts across candidates,
  which makes scores incomparable across a candidate pool. The rubric acts
  as a shared anchor.
- LCEL pipe syntax (prompt | llm | parser), matching Agent 1's scaffolding.
- PydanticOutputParser enforces the JSON contract in models.py.
- tenacity retry wraps the LLM call for transient API failures.
- SHA-256 file cache avoids re-scoring identical (job, resume) pairs.
- Async + a bounded semaphore lets you score a whole candidate pool
  concurrently without hammering the API past rate limits.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import List

from dotenv import load_dotenv
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

if __package__:
    from .cache_manager import ResumeMatchCache
    from .models import JobRequirements, Recommendation, ResumeMatchResult, ScoringRequest
else:
    from cache_manager import ResumeMatchCache
    from models import JobRequirements, Recommendation, ResumeMatchResult, ScoringRequest

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


SCORING_RUBRIC = """Scoring guide (anchor every score to these bands):
- 90-100 = Exceptional match: has virtually all required skills plus relevant nice-to-haves and meets/exceeds experience.
- 70-89  = Strong match: has most required skills, minor gaps that training could close, experience close to the bar.
- 50-69  = Partial match: has some required skills but meaningful gaps in core requirements or experience.
- 0-49   = Weak match: missing multiple core requirements or experience far below the bar.

Be strict and consistent. Do not inflate scores out of politeness. A resume with 3 of 6 required skills and no matching experience should NOT score above 50."""

SYSTEM_PROMPT = """You are an expert technical recruiter with 15 years of experience screening resumes \
for engineering roles. You evaluate candidates objectively against explicit job requirements, \
not against how well-written or polished the resume is.

Rules:
- Only count a skill as "matched" if the resume provides real evidence (project, role, tool used, certification) \
- not just because a keyword appears in a skills list with no context.
- Treat closely related/transferable skills as partial credit, not full credit (mention this in reasoning).
- Be consistent: apply the same standard you would apply to any other candidate for this same role.

{rubric}

Return ONLY valid JSON matching this schema, with no markdown fences and no extra commentary:
{format_instructions}"""

HUMAN_PROMPT = """JOB TITLE: {job_title}

REQUIRED SKILLS:
{required_skills}

NICE-TO-HAVE SKILLS:
{nice_to_have_skills}

MINIMUM YEARS OF EXPERIENCE: {min_years_experience}

RESUME:
{resume_text}

Evaluate this resume against the job above. Return match_score, matched_skills, missing_skills, \
recommendation, and reasoning as specified."""


class ResumeMatcherAgent:
    def __init__(
        self,
        model_name: str | None = None,
        temperature: float = 0.1,
        cache_dir: str = "cache",
        max_concurrency: int = 5,
    ) -> None:
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise EnvironmentError(
                "GOOGLE_API_KEY not found. Copy .env.example to .env and set your key."
            )

        self.model_name = model_name or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.llm = ChatGoogleGenerativeAI(
            model=self.model_name,
            temperature=temperature,  # low temp -> reproducible scores
            google_api_key=api_key,
        )

        self.parser = PydanticOutputParser(pydantic_object=ResumeMatchResult)

        self.prompt = ChatPromptTemplate.from_messages(
            [("system", SYSTEM_PROMPT), ("human", HUMAN_PROMPT)]
        ).partial(
            rubric=SCORING_RUBRIC,
            format_instructions=self.parser.get_format_instructions(),
        )

        # LCEL chain: prompt -> llm -> structured parser
        self.chain = self.prompt | self.llm | self.parser

        self.cache = ResumeMatchCache(cache_dir=cache_dir)
        self._semaphore = asyncio.Semaphore(max_concurrency)

    @staticmethod
    def _job_repr(job: JobRequirements) -> str:
        """Stable string representation of the job, used for cache-key hashing."""
        return (
            f"{job.title}|"
            f"req:{','.join(sorted(job.required_skills))}|"
            f"nice:{','.join(sorted(job.nice_to_have_skills))}|"
            f"years:{job.min_years_experience}"
        )

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    async def _invoke_chain(self, job: JobRequirements, resume_text: str) -> ResumeMatchResult:
        return await self.chain.ainvoke(
            {
                "job_title": job.title,
                "required_skills": "\n".join(f"- {s}" for s in job.required_skills) or "None specified",
                "nice_to_have_skills": "\n".join(f"- {s}" for s in job.nice_to_have_skills) or "None specified",
                "min_years_experience": job.min_years_experience,
                "resume_text": resume_text,
            }
        )

    async def score(self, request: ScoringRequest, use_cache: bool = True) -> ResumeMatchResult:
        """Score a single resume against a single job. Cache-first."""
        job_repr = self._job_repr(request.job)

        if use_cache:
            cached = self.cache.get(job_repr, request.resume_text)
            if cached is not None:
                return ResumeMatchResult(**cached)

        async with self._semaphore:
            logger.info(
                "Scoring candidate=%s against job=%s", request.candidate_id, request.job.title
            )
            try:
                result = await self._invoke_chain(request.job, request.resume_text)
            except Exception:
                logger.exception(
                    "Scoring failed for candidate=%s after retries", request.candidate_id
                )
                raise

        if use_cache:
            self.cache.set(job_repr, request.resume_text, result.model_dump(mode="json"))

        return result

    async def score_batch(
        self, requests: List[ScoringRequest], use_cache: bool = True
    ) -> List[ResumeMatchResult]:
        """
        Score many resumes concurrently against (potentially different) jobs.
        Concurrency is bounded by max_concurrency via the internal semaphore,
        so this is safe to call with a large candidate pool.
        """
        tasks = [self.score(r, use_cache=use_cache) for r in requests]
        return await asyncio.gather(*tasks)


__all__ = ["ResumeMatcherAgent", "JobRequirements", "ScoringRequest", "ResumeMatchResult", "Recommendation"]