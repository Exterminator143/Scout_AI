"""
Agent 4 - Email Sender: CONTENT GENERATION half.

This file only generates email subject + body via Gemini. It never sends
anything - see email_sender.py for the separate, non-AI delivery step.
Keeping these separate means a bug or hallucination in generation can never
accidentally trigger a send, and the send step can be unit-tested with zero
API calls to Gemini.

Design choices:
- temperature=0.7: warm, human-sounding copy benefits from variation, same
  as Agent 3. A shortlist email that reads like a form letter undermines
  the "warm and personalized" goal even if the facts are all correct.
- The prompt explicitly forbids revealing interview questions, mentioning
  match scores or skill gaps, or naming HireFlow AI / any AI tool - the
  email must read as if it came directly from a human at the hiring company.
- EmailGenRequest (see email_models.py) structurally excludes score/gap
  data, so there's nothing sensitive in the prompt to begin with - the
  "don't mention this" instruction is a second layer of defense, not the
  only one.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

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
    from .email_model import EmailContent, EmailGenRequest
else:
    from cache_manager import ResumeMatchCache
    from email_model import EmailContent, EmailGenRequest

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """You are writing a shortlist notification email on behalf of a hiring company, \
signed by a real hiring manager at that company. The candidate must believe this email was written \
by a human at {company_name} - never mention AI, automation, screening software, or any tool name.

Hard rules - never break these:
- Do NOT reveal, hint at, list, or preview any interview questions. Real recruiters never send \
questions in advance; they send an invitation and ask the candidate to confirm availability.
- Do NOT mention a match score, percentage, ranking, or how the candidate compares to other applicants.
- Do NOT mention any skill gaps, missing skills, or concerns from screening. If a gap needs to be \
addressed, that happens live in the interview, not in this email.
- Do NOT mention HireFlow, any AI tool, or that the shortlisting/screening process was automated.
- Sign the email as {hiring_manager_name} from {company_name}, not as HireFlow AI or an assistant.

Tone: warm, genuinely enthusiastic about this specific candidate, professional but not stiff. \
Keep it concise - a candidate should be able to read it in under 30 seconds. Include a clear call \
to action to book time via the scheduling link.

Return ONLY valid JSON matching this schema, with no markdown fences and no extra commentary:
{format_instructions}"""

HUMAN_PROMPT = """CANDIDATE NAME: {candidate_name}
JOB TITLE: {job_title}
COMPANY NAME: {company_name}
HIRING MANAGER NAME: {hiring_manager_name}
NEXT STEP: {next_step}
SCHEDULING LINK: {scheduling_link}

Write the shortlist notification email now."""


class EmailContentAgent:
    def __init__(
        self,
        model_name: str | None = None,
        temperature: float = 0.7,
        cache_dir: str = "cache",
    ) -> None:
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise EnvironmentError(
                "GOOGLE_API_KEY not found. Copy .env.example to .env and set your key."
            )

        self.model_name = model_name or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.llm = ChatGoogleGenerativeAI(
            model=self.model_name,
            temperature=temperature,  # higher temp -> natural, non-templated copy
            google_api_key=api_key,
        )

        self.parser = PydanticOutputParser(pydantic_object=EmailContent)

        self.prompt = ChatPromptTemplate.from_messages(
            [("system", SYSTEM_PROMPT), ("human", HUMAN_PROMPT)]
        ).partial(format_instructions=self.parser.get_format_instructions())

        # LCEL chain: prompt -> llm -> structured parser
        self.chain = self.prompt | self.llm | self.parser

        # Caching here just avoids re-generating identical copy on retries/
        # reruns before send - it is NOT a substitute for send-side dedupe,
        # which lives in email_sender.py and guards against double-sending.
        self.cache = ResumeMatchCache(cache_dir=cache_dir)

    @staticmethod
    def _cache_key(request: EmailGenRequest) -> str:
        return (
            f"{request.candidate_name}|{request.job_title}|{request.company_name}|"
            f"{request.hiring_manager_name}|{request.next_step}|{request.scheduling_link}"
        )

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    async def _invoke_chain(self, request: EmailGenRequest) -> EmailContent:
        return await self.chain.ainvoke(
            {
                "candidate_name": request.candidate_name,
                "job_title": request.job_title,
                "company_name": request.company_name,
                "hiring_manager_name": request.hiring_manager_name,
                "next_step": request.next_step,
                "scheduling_link": request.scheduling_link,
            }
        )

    async def generate(self, request: EmailGenRequest, use_cache: bool = True) -> EmailContent:
        key = self._cache_key(request)

        if use_cache:
            cached = self.cache.get(key, request.candidate_name)
            if cached is not None:
                return EmailContent(**cached)

        logger.info(
            "Generating shortlist email for candidate=%s, company=%s",
            request.candidate_name,
            request.company_name,
        )
        try:
            content = await self._invoke_chain(request)
        except Exception:
            logger.exception("Email generation failed for candidate=%s", request.candidate_name)
            raise

        self._validate_no_leaks(content)

        if use_cache:
            self.cache.set(key, request.candidate_name, content.model_dump(mode="json"))

        return content

    @staticmethod
    def _validate_no_leaks(content: EmailContent) -> None:
        """
        Cheap guardrail on top of the prompt instructions: flag (don't silently
        pass) obvious leak patterns before this ever reaches the send step.
        This is a heuristic safety net, not a substitute for the prompt rules.
        """
        banned_terms = ["hireflow", "match score", "ai-generated", "screening algorithm"]
        combined = f"{content.subject}\n{content.body}".lower()
        for term in banned_terms:
            if term in combined:
                logger.warning(
                    "Generated email contains banned term '%s' - review before sending.", term
                )


__all__ = ["EmailContentAgent", "EmailGenRequest", "EmailContent"]