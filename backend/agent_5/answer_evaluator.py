"""
Agent 5 - Answer Evaluator

Evaluates a candidate's interview answers - regardless of whether they came
from a human-led interview, an AI-led interview (Agent 6's transcription),
or a submitted coding exercise - and produces a final hiring recommendation.

Design choices:
- temperature=0.2: same reasoning as Agent 2. Evaluation needs to be fair
  and reproducible across candidates; a slightly-above-zero temperature
  (rather than 0.0 exactly) still leaves a little room for nuanced
  reasoning text without letting scores drift much between runs.
- answer_type branching: evaluate_answer() takes an AnswerType and selects
  one of two prompt branches - CODE (correctness, time/space complexity,
  code style) or SPEECH (clarity, depth, technical accuracy). Both branches
  share the exact same AnswerEvaluation output schema, so Agent 7 never
  needs to know or care which branch produced a given evaluation.
- Deterministic aggregation, LLM synthesis: the overall_score for a
  candidate is computed as a plain average of per-answer scores (fully
  deterministic, no LLM variance), while the LLM is used once more, at
  low temperature, to synthesize the summary_reasoning and
  overall_recommendation across all answers. This keeps the numeric score
  maximally consistent while still getting readable, holistic reasoning.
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
    from .models import (
        AnswerEvaluation,
        AnswerType,
        EvaluatedAnswer,
        FinalEvaluationResult,
        QuestionAnswerPair,
        Recommendation,
    )
else:
    from cache_manager import ResumeMatchCache
    from models import (
        AnswerEvaluation,
        AnswerType,
        EvaluatedAnswer,
        FinalEvaluationResult,
        QuestionAnswerPair,
        Recommendation,
    )

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


# --- Per-answer-type rubrics, injected into a shared system prompt shape ---

CODE_RUBRIC = """You are evaluating a SUBMITTED CODING EXERCISE. Assess it on:
- Correctness: does it actually solve the stated problem? Trace through at least one non-trivial case mentally.
- Time and space complexity: identify Big-O for time and space, and note whether it's appropriate for the problem's constraints.
- Code style: naming, structure, readability, and whether edge cases (empty input, nulls, boundary values) are handled.
Weight correctness most heavily - clean code that doesn't solve the problem should not score above 40.
90-100 = correct, efficient, clean, handles edge cases.
70-89  = correct and reasonably efficient, minor style or edge-case gaps.
50-69  = mostly correct but with a real bug, inefficiency, or missed edge case.
0-49   = incorrect, or fundamentally broken approach."""

SPEECH_RUBRIC = """You are evaluating a TRANSCRIBED SPOKEN ANSWER from an interview. Assess it on:
- Clarity: is the answer well-organized and easy to follow, or rambling/vague?
- Depth: does the candidate go beyond surface-level statements with specifics, examples, or reasoning?
- Technical accuracy: are the technical claims made in the answer actually correct?
90-100 = clear, deep, technically accurate, uses concrete examples.
70-89  = solid answer, mostly clear and accurate, could use more depth or specificity.
50-69  = superficial or partially correct, lacks concrete detail.
0-49   = vague, evasive, or contains significant technical inaccuracies."""

SYSTEM_PROMPT = """You are an expert technical interviewer evaluating one candidate answer at a time. \
Be strict, fair, and consistent - apply the exact same standard you would apply to any other candidate \
answering this same question. Do not give credit for confidence or politeness alone.

{rubric}

Return ONLY valid JSON matching this schema, with no markdown fences and no extra commentary:
{format_instructions}"""

HUMAN_PROMPT = """QUESTION ASKED: {question}
QUESTION CATEGORY: {category}

CANDIDATE'S ANSWER ({answer_type}):
{answer_text}

Evaluate this single answer now."""


SYNTHESIS_SYSTEM_PROMPT = """You are synthesizing a final hiring recommendation from a set of \
already-scored interview answers. You are NOT re-scoring individual answers - you are writing a \
holistic summary and picking one overall recommendation that reflects the pattern across all answers, \
not just the average.

Guidance:
- If technical answers/code are strong but behavioral answers show real concerns (or vice versa), say so explicitly.
- A candidate with one weak answer surrounded by strong ones should generally still get a positive \
recommendation - don't over-index on a single low score.
- A candidate who is consistently mediocre across everything should not get "yes" just because no \
single answer was disastrous.

Return ONLY valid JSON matching this schema, with no markdown fences and no extra commentary:
{format_instructions}"""

SYNTHESIS_HUMAN_PROMPT = """AVERAGE SCORE ACROSS ALL ANSWERS: {average_score}/100

PER-ANSWER RESULTS:
{per_answer_summary}

Write the overall_recommendation and summary_reasoning now."""


class _SynthesisOutput(AnswerEvaluation):
    """Reuses AnswerEvaluation's shape (score/reasoning/recommendation) for the
    synthesis call, so we don't need a third schema just for this step."""

    pass


class AnswerEvaluatorAgent:
    def __init__(
        self,
        model_name: str | None = None,
        temperature: float = 0.2,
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
            temperature=temperature,  # low-moderate -> fair, reproducible scoring
            google_api_key=api_key,
        )

        self.parser = PydanticOutputParser(pydantic_object=AnswerEvaluation)

        self.prompt = ChatPromptTemplate.from_messages(
            [("system", SYSTEM_PROMPT), ("human", HUMAN_PROMPT)]
        ).partial(format_instructions=self.parser.get_format_instructions())

        self.synthesis_prompt = ChatPromptTemplate.from_messages(
            [("system", SYNTHESIS_SYSTEM_PROMPT), ("human", SYNTHESIS_HUMAN_PROMPT)]
        ).partial(format_instructions=self.parser.get_format_instructions())

        # LCEL chains: prompt -> llm -> structured parser
        self.chain = self.prompt | self.llm | self.parser
        self.synthesis_chain = self.synthesis_prompt | self.llm | self.parser

        self.cache = ResumeMatchCache(cache_dir=cache_dir)
        self._semaphore = asyncio.Semaphore(max_concurrency)

    @staticmethod
    def _rubric_for(answer_type: AnswerType) -> str:
        return CODE_RUBRIC if answer_type == AnswerType.CODE else SPEECH_RUBRIC

    @staticmethod
    def _cache_key(pair: QuestionAnswerPair) -> str:
        return f"{pair.answer_type.value}|{pair.question}|{pair.answer_text}"

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    async def _invoke_chain(self, pair: QuestionAnswerPair) -> AnswerEvaluation:
        return await self.chain.ainvoke(
            {
                "rubric": self._rubric_for(pair.answer_type),
                "question": pair.question,
                "category": pair.category or "unspecified",
                "answer_type": pair.answer_type.value,
                "answer_text": pair.answer_text,
            }
        )

    async def evaluate_answer(
        self, pair: QuestionAnswerPair, use_cache: bool = True
    ) -> AnswerEvaluation:
        """
        Evaluate a single answer. Branches the PROMPT on pair.answer_type
        (code vs. speech rubric) but always returns an AnswerEvaluation -
        the same shape regardless of branch.
        """
        key = self._cache_key(pair)

        if use_cache:
            cached = self.cache.get(key, pair.answer_type.value)
            if cached is not None:
                return AnswerEvaluation(**cached)

        async with self._semaphore:
            logger.info("Evaluating %s answer for question: %.60s...", pair.answer_type.value, pair.question)
            try:
                result = await self._invoke_chain(pair)
            except Exception:
                logger.exception("Answer evaluation failed for question: %.60s", pair.question)
                raise

        if use_cache:
            self.cache.set(key, pair.answer_type.value, result.model_dump(mode="json"))

        return result

    async def evaluate_interview(
        self,
        candidate_id: str,
        pairs: List[QuestionAnswerPair],
        use_cache: bool = True,
    ) -> FinalEvaluationResult:
        """
        Evaluate every question/answer pair for a candidate (concurrently,
        each branching its own prompt by answer_type), then synthesize a
        single final hiring recommendation across all of them.
        """
        if not pairs:
            raise ValueError("Cannot evaluate an interview with zero answers.")

        evaluations = await asyncio.gather(
            *[self.evaluate_answer(p, use_cache=use_cache) for p in pairs]
        )

        per_answer_results = [
            EvaluatedAnswer(
                question=pair.question,
                answer_type=pair.answer_type,
                category=pair.category,
                evaluation=ev,
            )
            for pair, ev in zip(pairs, evaluations)
        ]

        # Deterministic numeric aggregate - not left to the LLM, for consistency.
        average_score = round(sum(ev.score for ev in evaluations) / len(evaluations))

        per_answer_summary = "\n".join(
            f"- [{r.evaluation.recommendation.value.upper()}] "
            f"({r.category or 'unspecified'}/{r.answer_type.value}) score={r.evaluation.score}: "
            f"{r.question} -> {r.evaluation.reasoning}"
            for r in per_answer_results
        )

        synthesis: AnswerEvaluation = await self.synthesis_chain.ainvoke(
            {
                "average_score": average_score,
                "per_answer_summary": per_answer_summary,
            }
        )

        return FinalEvaluationResult(
            candidate_id=candidate_id,
            overall_score=average_score,
            overall_recommendation=synthesis.recommendation,
            summary_reasoning=synthesis.reasoning,
            per_answer_results=per_answer_results,
        )


__all__ = [
    "AnswerEvaluatorAgent",
    "AnswerType",
    "QuestionAnswerPair",
    "AnswerEvaluation",
    "FinalEvaluationResult",
    "Recommendation",
]