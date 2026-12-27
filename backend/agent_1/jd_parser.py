"""
jd_parser.py
Agent 1 -- JD Parser

Converts unstructured job description text into structured JSON
(title, skills, experience, responsibilities, ...).

Design decisions:
- LCEL pipe syntax exclusively: prompt | llm | parser
- Temperature 0.1 -> consistent, near-deterministic extraction. The same
  JD given twice should produce nearly identical output.
- The exact JSON schema is shown INLINE in the prompt via
  PydanticOutputParser.get_format_instructions() -- this is the single
  most important prompting technique here: show the model the shape you
  want, don't describe it in prose.
- File-based persistent cache: identical JD text never hits the API twice.
- Batch runs use a bounded asyncio.Semaphore over async LCEL calls, so
  throughput scales with concurrency without overrunning API rate limits.
- tenacity retries transient failures with exponential backoff.
- tqdm.asyncio shows live progress on batch runs.
"""

import asyncio
import sys
from pathlib import Path
from typing import List, Optional

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*args, **kwargs):
        pass

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import ValidationError
from tenacity import retry, stop_after_attempt, wait_exponential
from tqdm.asyncio import tqdm_asyncio

if __package__:
    from .config import Config
    from .schema import JDSchema
    from .cache_util import FileCache
else:
    from config import Config
    from schema import JDSchema
    from cache_util import FileCache

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()


class JDParserAgent:
    """Agent 1: parses raw JD text into a validated JDSchema object."""

    def __init__(self):
        Config.validate()

        self.parser = PydanticOutputParser(pydantic_object=JDSchema)
        self.cache = FileCache(Config.CACHE_DIR)

        self.llm = ChatGoogleGenerativeAI(
            model=Config.MODEL_NAME,
            temperature=Config.TEMPERATURE,
            google_api_key=Config.GOOGLE_API_KEY,
        )

        self.prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You are a precise job description parsing engine. "
                    "Extract structured data from the job description provided by the user. "
                    "Return ONLY valid JSON matching this exact schema -- "
                    "no markdown code fences, no commentary, no extra keys, no missing keys:\n\n"
                    "{format_instructions}",
                ),
                ("human", "Job Description:\n\n{jd_text}"),
            ]
        ).partial(format_instructions=self.parser.get_format_instructions())

        # LCEL: the entire agent is one pipe.
        self.chain = self.prompt | self.llm | self.parser

    @retry(
        stop=stop_after_attempt(Config.MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    async def _ainvoke_with_retry(self, jd_text: str) -> JDSchema:
        return await self.chain.ainvoke({"jd_text": jd_text})

    async def parse_one(self, jd_text: str, use_cache: bool = True) -> JDSchema:
        """Parse a single JD. Cache hit returns instantly with zero API cost."""
        if use_cache:
            cached = self.cache.get(jd_text)
            if cached is not None:
                return JDSchema(**cached)

        result = await self._ainvoke_with_retry(jd_text)

        if use_cache:
            self.cache.set(jd_text, result.model_dump())

        return result

    def parse_one_sync(self, jd_text: str, use_cache: bool = True) -> JDSchema:
        """Convenience sync wrapper for simple scripts / notebooks."""
        return asyncio.run(self.parse_one(jd_text, use_cache=use_cache))

    async def parse_batch(
        self,
        jd_texts: List[str],
        use_cache: bool = True,
        max_concurrency: Optional[int] = None,
        show_progress: bool = True,
    ) -> List[Optional[JDSchema]]:
        """
        Parse many JDs concurrently, preserving input order in the output list.

        Scalability strategy:
          1. Resolve every cache hit first -- instant, no API cost.
          2. Send only the uncached JDs through the LLM, bounded by a
             semaphore so concurrency never exceeds max_concurrency
             (protects against rate-limit errors while still parallelizing).
          3. A failed item becomes None in the output rather than aborting
             the whole batch.
        """
        max_concurrency = max_concurrency or Config.MAX_CONCURRENCY
        results: List[Optional[JDSchema]] = [None] * len(jd_texts)
        pending_idx: List[int] = []

        for i, text in enumerate(jd_texts):
            cached = self.cache.get(text) if use_cache else None
            if cached is not None:
                results[i] = JDSchema(**cached)
            else:
                pending_idx.append(i)

        if not pending_idx:
            return results

        sem = asyncio.Semaphore(max_concurrency)
        pbar = tqdm_asyncio(total=len(pending_idx), desc="Parsing JDs") if show_progress else None

        async def _bounded(idx: int):
            async with sem:
                try:
                    parsed = await self._ainvoke_with_retry(jd_texts[idx])
                    if use_cache:
                        self.cache.set(jd_texts[idx], parsed.model_dump())
                    results[idx] = parsed
                except (ValidationError, Exception) as e:
                    print(f"\n[jd_parser] Failed on item {idx}: {e}", file=sys.stderr)
                    results[idx] = None
                finally:
                    if pbar is not None:
                        pbar.update(1)

        await asyncio.gather(*[_bounded(i) for i in pending_idx])

        if pbar is not None:
            pbar.close()

        return results

    def parse_batch_sync(
        self,
        jd_texts: List[str],
        use_cache: bool = True,
        max_concurrency: Optional[int] = None,
    ) -> List[Optional[JDSchema]]:
        """Convenience sync wrapper around parse_batch."""
        return asyncio.run(
            self.parse_batch(jd_texts, use_cache=use_cache, max_concurrency=max_concurrency)
        )


async def _demo():
    agent = JDParserAgent()

    sample_jds = [
        """We are hiring a Senior Backend Engineer with 5+ years of experience in
        Python, Django, and PostgreSQL. Must have strong knowledge of REST APIs,
        Docker, and AWS. Responsibilities include designing scalable microservices,
        mentoring junior engineers, and leading code reviews. Bachelor's degree in
        Computer Science preferred. Full-time role.""",
        """Looking for a Data Scientist proficient in Python, SQL, and machine
        learning frameworks like scikit-learn and PyTorch. 2-4 years experience
        required. Will build predictive models and present insights to stakeholders.
        Master's degree preferred.""",
    ]

    results = await agent.parse_batch(sample_jds)
    for i, r in enumerate(results):
        print(f"\n--- JD {i + 1} ---")
        print(r.model_dump_json(indent=2) if r else "FAILED")


if __name__ == "__main__":
    asyncio.run(_demo())