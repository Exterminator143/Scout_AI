
"""
Example usage of Agent 2 - Resume Screener.

Run:
    python main.py
"""

import asyncio
import json

from models import JobRequirements, ScoringRequest
from resume_matcher import ResumeMatcherAgent

SAMPLE_JOB = JobRequirements(
    title="Backend Engineer (Python)",
    required_skills=[
        "Python",
        "FastAPI or Flask",
        "PostgreSQL",
        "Docker",
        "REST API design",
        "Unit testing",
    ],
    nice_to_have_skills=["AWS", "LangChain", "Kubernetes"],
    min_years_experience=3,
)

SAMPLE_RESUME = """
Jane Doe - Software Engineer

Experience:
- Backend Engineer at Acme Corp (2021-2026): Built and maintained REST APIs using
  FastAPI and PostgreSQL, serving 2M+ requests/day. Wrote unit and integration
  tests with pytest, maintained >85% coverage. Containerized all services with
  Docker and deployed on AWS ECS.
- Junior Developer at StartupX (2019-2021): Worked on internal tools in Python
  and Flask.

Skills: Python, FastAPI, Flask, PostgreSQL, Docker, AWS, pytest, Git
"""

SAMPLE_RESUME_WEAK = """
John Smith - Frontend Developer

Experience:
- Frontend Developer at PixelCo (2022-2026): Built responsive UIs in React and
  TypeScript. Styled with Tailwind CSS. Some exposure to Node.js for small
  scripting tasks.

Skills: React, TypeScript, HTML, CSS, Tailwind, Figma
"""


async def main() -> None:
    agent = ResumeMatcherAgent()

    # Single resume scoring
    result = await agent.score(
        ScoringRequest(job=SAMPLE_JOB, resume_text=SAMPLE_RESUME, candidate_id="jane_doe")
    )
    print("=== Single score ===")
    print(json.dumps(result.model_dump(mode="json"), indent=2))

    # Batch scoring (runs concurrently, bounded by max_concurrency)
    batch_requests = [
        ScoringRequest(job=SAMPLE_JOB, resume_text=SAMPLE_RESUME, candidate_id="jane_doe"),
        ScoringRequest(job=SAMPLE_JOB, resume_text=SAMPLE_RESUME_WEAK, candidate_id="john_smith"),
    ]
    results = await agent.score_batch(batch_requests)

    print("\n=== Batch scores ===")
    for req, res in zip(batch_requests, results):
        print(f"{req.candidate_id}: {res.match_score} ({res.recommendation.value})")


if __name__ == "__main__":
    asyncio.run(main())