"""
Agent 3 - Interview Question Generator

Generates 8 interview questions personalized to ONE candidate's profile:
3 technical, 3 behavioral, 2 gap-focused.

Design choices:
- temperature=0.7: this is the one agent in the pipeline where we WANT
  variation. Two candidates who are both missing "Kubernetes" should not
  get the identical Kubernetes question word-for-word - the questions
  should feel tailored, not templated. Contrast with Agent 2, which wants
  low temperature for reproducible scoring.
- Agent chaining: the input is Agent 2's structured ResumeMatchResult
  (matched_skills, missing_skills, recommendation, reasoning) - not the
  raw resume text. Agent 3 is "smarter" than a from-scratch prompt because
  it's building on Agent 2's analysis instead of re-deriving it.
- Structured categories: technical / behavioral / gap_focused, so an
  interviewer gets a usable, organized question set rather than a flat list.
- Same reliability scaffolding as Agents 1 & 2: LCEL, Pydantic v2 output
  contract, SHA-256 cache, tenacity retry, async + bounded concurrency.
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
    from .interview_model import InterviewGenRequest, InterviewQuestionSet
    from .models import JobRequirements, ResumeMatchResult
else:
    from cache_manager import ResumeMatchCache
    from interview_model import InterviewGenRequest, InterviewQuestionSet
    from models import JobRequirements, ResumeMatchResult

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """You are an expert technical interviewer who designs personalized interview \
plans. You have already been given a screening analysis for this specific candidate - use it, \
don't ignore it and fall back to generic questions.

Rules for good questions:
- TECHNICAL (3 questions): probe the candidate's MATCHED skills in depth. Don't ask "do you know X" \
- ask something that only someone who actually used X in practice could answer well. Reference specifics \
from the candidate's background where possible.
- BEHAVIORAL (3 questions): assess soft skills, collaboration, and culture fit relevant to this role and \
this candidate's apparent seniority/experience level. Avoid cliche phrasing like "tell me about a time" \
for every single one - vary the framing.
- GAP_FOCUSED (2 questions): address the candidate's MISSING skills or concerns from the screening \
reasoning directly. The goal is to find out whether the gap is fatal or bridgeable - e.g. ask about \
adjacent experience, learning ability, or willingness to ramp up.
- Every question must be personalized to what you were told about THIS candidate. If you could paste \
the exact same question into a different candidate's interview with a different skill gap and it would \
still make sense unchanged, it is too generic - make it more specific.
- Vary sentence structure and phrasing across questions - do not follow an identical template for each one.
- Each question needs a one-sentence rationale explaining why it was chosen for this candidate.

Return ONLY valid JSON matching this schema, with no markdown fences and no extra commentary:
{format_instructions}"""

HUMAN_PROMPT = """JOB TITLE: {job_title}

REQUIRED SKILLS:
{required_skills}

CANDIDATE: {candidate_name}

SCREENING ANALYSIS FROM AGENT 2 (use this, not a generic profile):
- Match score: {match_score}/100
- Recommendation: {recommendation}
- Matched skills (ask deeper technical questions about these): {matched_skills}
- Missing skills / concerns (probe these directly): {missing_skills}
- Screener's reasoning: {reasoning}

Generate exactly 8 interview questions for this candidate: 3 technical, 3 behavioral, 2 gap_focused."""


class InterviewQuestionAgent:
    def __init__(
        self,
        model_name: str | None = None,
        temperature: float = 0.7,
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
            temperature=temperature,  # higher temp -> varied, non-templated questions
            google_api_key=api_key,
        )

        self.parser = PydanticOutputParser(pydantic_object=InterviewQuestionSet)

        self.prompt = ChatPromptTemplate.from_messages(
            [("system", SYSTEM_PROMPT), ("human", HUMAN_PROMPT)]
        ).partial(format_instructions=self.parser.get_format_instructions())

        # LCEL chain: prompt -> llm -> structured parser
        self.chain = self.prompt | self.llm | self.parser

        self.cache = ResumeMatchCache(cache_dir=cache_dir)
        self._semaphore = asyncio.Semaphore(max_concurrency)

    @staticmethod
    def _job_repr(job: JobRequirements, match: ResumeMatchResult, candidate_id: str) -> str:
        """
        Cache key includes the match result, not just the job - because the
        questions depend on THIS candidate's specific matched/missing skills,
        not just which job they applied for.
        """
        return (
            f"{job.title}|"
            f"candidate:{candidate_id}|"
            f"score:{match.match_score}|"
            f"matched:{','.join(sorted(match.matched_skills))}|"
            f"missing:{','.join(sorted(match.missing_skills))}"
        )

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    async def _invoke_chain(self, request: InterviewGenRequest) -> InterviewQuestionSet:
        job, match = request.job, request.match_result
        return await self.chain.ainvoke(
            {
                "job_title": job.title,
                "required_skills": "\n".join(f"- {s}" for s in job.required_skills) or "None specified",
                "candidate_name": request.candidate_name,
                "match_score": match.match_score,
                "recommendation": match.recommendation.value,
                "matched_skills": ", ".join(match.matched_skills) or "None identified",
                "missing_skills": ", ".join(match.missing_skills) or "None identified",
                "reasoning": match.reasoning,
            }
        )

    async def generate(
        self, request: InterviewGenRequest, use_cache: bool = True
    ) -> InterviewQuestionSet:
        """Generate the 8-question set for one candidate. Cache-first, but note:
        with temperature=0.7 you may deliberately want use_cache=False if you
        want a fresh set of questions each time (e.g. re-interviewing)."""
        cache_key = self._job_repr(request.job, request.match_result, request.candidate_id)

        if use_cache:
            cached = self.cache.get(cache_key, request.candidate_id)
            if cached is not None:
                return InterviewQuestionSet(**cached)

        async with self._semaphore:
            logger.info(
                "Generating interview questions for candidate=%s (job=%s)",
                request.candidate_id,
                request.job.title,
            )
            try:
                result = await self._invoke_chain(request)
            except Exception:
                logger.exception(
                    "Question generation failed for candidate=%s after retries",
                    request.candidate_id,
                )
                raise

        # Ensure candidate_id is stamped correctly even if the model omits/alters it
        result.candidate_id = request.candidate_id

        if use_cache:
            self.cache.set(cache_key, request.candidate_id, result.model_dump(mode="json"))

        return result

    async def generate_batch(
        self, requests: List[InterviewGenRequest], use_cache: bool = True
    ) -> List[InterviewQuestionSet]:
        """Generate question sets for many candidates concurrently."""
        tasks = [self.generate(r, use_cache=use_cache) for r in requests]
        return await asyncio.gather(*tasks)


__all__ = ["InterviewQuestionAgent", "InterviewGenRequest", "InterviewQuestionSet"]