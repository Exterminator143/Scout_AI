"""
Example usage of Agent 5 - Answer Evaluator.

Demonstrates the key design point: a mix of SPEECH answers (e.g. from a
human-led interview or Agent 6's AI-led interview transcript) and a CODE
answer (a submitted coding exercise) are evaluated through different
prompt branches, but all come back as the same AnswerEvaluation shape -
so evaluate_interview() can aggregate them together with no special-casing.

Run:
    python main.py
"""

import asyncio
import json

from answer_evaluator import AnswerEvaluatorAgent
from models import AnswerType, QuestionAnswerPair

SAMPLE_ANSWERS = [
    QuestionAnswerPair(
        question="Walk me through how you designed the caching layer in your last backend project.",
        answer_text=(
            "We used Redis as a write-through cache in front of Postgres. Keys were namespaced by "
            "resource type and invalidated on write via a pub/sub channel so all instances stayed in "
            "sync. We saw p95 latency drop from about 180ms to 30ms on our hottest read endpoints."
        ),
        answer_type=AnswerType.SPEECH,
        category="technical",
    ),
    QuestionAnswerPair(
        question="Tell me about a time you disagreed with a teammate's technical decision.",
        answer_text=(
            "Honestly I don't remember a specific time, I usually just go with whatever the team decides."
        ),
        answer_type=AnswerType.SPEECH,
        category="behavioral",
    ),
    QuestionAnswerPair(
        question="Write a function that returns the k most frequent elements in an integer array.",
        answer_text="""
def top_k_frequent(nums, k):
    from collections import Counter
    counts = Counter(nums)
    return [item for item, _ in counts.most_common(k)]
""",
        answer_type=AnswerType.CODE,
        category="gap_focused",
        code_language="python",
    ),
]


async def main() -> None:
    agent = AnswerEvaluatorAgent()

    result = await agent.evaluate_interview(candidate_id="jane_doe", pairs=SAMPLE_ANSWERS)

    print("=== Final evaluation result ===")
    print(json.dumps(result.model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    asyncio.run(main())