"""
Example usage of Agent 4 - Email Sender.

Shows the two-function design explicitly: generate() and send() are called
separately, with a human-reviewable EmailContent object in between. In a
real pipeline you might insert a manual approval step, a leak-check gate,
or an A/B test right at that boundary.

Run:
    python main.py
"""

import asyncio

from email_content import EmailContentAgent
from email_model import EmailDeliveryRequest, EmailGenRequest
from email_sender import EmailSender


async def main() -> None:
    # --- Step 1: generate content (Gemini, temperature 0.7) ---
    content_agent = EmailContentAgent()

    gen_request = EmailGenRequest(
        candidate_name="Jane Doe",
        job_title="Backend Engineer",
        company_name="Northwind Analytics",          # hiring company's name
        hiring_manager_name="Priya Anand",
        next_step="a 30-minute video interview",
        scheduling_link="https://cal.com/priya-anand/interview",
    )

    content = await content_agent.generate(gen_request)
    print("=== Generated email content ===")
    print(f"Subject: {content.subject}\n")
    print(content.body)

    # --- Step 2: send it (Resend, no AI involved) ---
    sender = EmailSender()

    delivery_request = EmailDeliveryRequest(
        to_email="jane.doe@example.com",
        to_name="Jane Doe",
        from_email="priya@northwindanalytics.com",     # must be a Resend-verified sending domain
        from_name="Priya Anand",
        content=content,
        dedupe_key="jane_doe__backend_engineer__northwind",
    )

    result = await sender.send(delivery_request)
    print("\n=== Delivery result ===")
    print(result.model_dump())


if __name__ == "__main__":
    asyncio.run(main())