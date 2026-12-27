"""
Example usage of Agent 3 - Interview Question Generator.

Shows the agent-chaining pattern: we start from a ResumeMatchResult
(exactly what Agent 2 would output) rather than raw resume text, and use
it to drive personalized question generation for two different candidates
who happen to share the same missing skill - to show the questions differ.

Run:
    python main.py
"""

import asyncio
import json

from interview_model import InterviewGenRequest
from interview_question import InterviewQuestionAgent
from models import JobRequirements, Recommendation, ResumeMatchResult

SAMPLE_JOB = JobRequirements(
    title="Backend Engineer (Python)",
    required_skills=[
        "Python",
        "FastAPI or Flask",
        "PostgreSQL",
        "Docker",
        "REST API design",
        "Unit testing",
        "Kubernetes",
    ],
    nice_to_have_skills=["AWS", "LangChain"],
    min_years_experience=3,
)

# These would normally come directly from Agent 2's output - hand-built here
# only so the example is runnable standalone.
MATCH_RESULT_A = ResumeMatchResult(
    match_score=78,
    matched_skills=["Python", "FastAPI", "PostgreSQL", "Docker", "Unit testing"],
    missing_skills=["Kubernetes"],
    recommendation=Recommendation.YES,
    reasoning=(
        "Strong hands-on backend experience with the core stack and solid testing discipline. "
        "No direct Kubernetes experience, but has deployed containerized services with Docker "
        "and worked with AWS ECS, which is adjacent."
    ),
)

MATCH_RESULT_B = ResumeMatchResult(
    match_score=61,
    matched_skills=["Python", "PostgreSQL", "REST API design"],
    missing_skills=["Kubernetes", "Docker", "Unit testing"],
    recommendation=Recommendation.MAYBE,
    reasoning=(
        "Decent Python and database fundamentals from academic and small-scale projects, "
        "but no evidence of containerization, orchestration, or a testing practice in production "
        "settings. Experience level is on the lower end for this role."
    ),
)


async def main() -> None:
    agent = InterviewQuestionAgent()

    request_a = InterviewGenRequest(
        job=SAMPLE_JOB,
        match_result=MATCH_RESULT_A,
        candidate_id="jane_doe",
        candidate_name="Jane Doe",
    )
    request_b = InterviewGenRequest(
        job=SAMPLE_JOB,
        match_result=MATCH_RESULT_B,
        candidate_id="alex_kim",
        candidate_name="Alex Kim",
    )

    # Both candidates are missing Kubernetes - the gap-focused questions
    # should NOT be identical, because their overall profiles differ.
    results = await agent.generate_batch([request_a, request_b])

    for req, result in zip([request_a, request_b], results):
        print(f"\n=== Interview questions for {req.candidate_name} ===")
        print(json.dumps(result.model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    asyncio.run(main())