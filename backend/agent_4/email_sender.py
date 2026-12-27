"""
Agent 4 - Email Sender: DELIVERY half.

Deliberately separate from email_content_agent.py: this file contains NO
LangChain, NO Gemini calls, and NO prompts. It is a plain async HTTP call
to Resend's API. Keeping generation and delivery as two independent
functions means:

- You can unit test delivery with a fake EmailContent and zero LLM cost.
- A retry on the LLM side can never accidentally trigger two sends.
- Swapping email providers later (Resend -> SES -> Postmark) only touches
  this file, not the prompt/schema logic.

Idempotency: unlike the content cache (which just avoids re-generating
identical copy), sending an email is a side effect that must not be
repeated. We keep a small local "sent log" keyed on dedupe_key so re-running
the pipeline (e.g. after a crash) doesn't double-email a candidate.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

if __package__:
    from .email_model import EmailDeliveryRequest, EmailDeliveryResult
else:
    from email_model import EmailDeliveryRequest, EmailDeliveryResult

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"


class SentLog:
    """Tiny local dedupe store: dedupe_key -> resend_id, so re-running the
    pipeline never sends the same candidate the same email twice."""

    def __init__(self, path: str = "cache/sent_log.json") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("{}", encoding="utf-8")

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def has_sent(self, dedupe_key: str) -> bool:
        return dedupe_key in self._load()

    def mark_sent(self, dedupe_key: str, resend_id: str) -> None:
        data = self._load()
        data[dedupe_key] = resend_id
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")


class EmailSender:
    def __init__(self, sent_log_path: str = "cache/sent_log.json") -> None:
        self.api_key = os.getenv("RESEND_API_KEY")
        if not self.api_key:
            raise EnvironmentError(
                "RESEND_API_KEY not found. Copy .env.example to .env and set your key."
            )
        self.sent_log = SentLog(sent_log_path)

    @retry(
        retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.TransportError)),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    async def _call_resend(self, request: EmailDeliveryRequest) -> str:
        payload = {
            "from": f"{request.from_name} <{request.from_email}>",
            "to": [str(request.to_email)],
            "subject": request.content.subject,
            "text": request.content.body,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(RESEND_API_URL, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            return data["id"]

    async def send(self, request: EmailDeliveryRequest) -> EmailDeliveryResult:
        """Send exactly once per dedupe_key. Safe to call repeatedly with the
        same request - subsequent calls short-circuit as a no-op skip."""
        if self.sent_log.has_sent(request.dedupe_key):
            logger.info("Skipping duplicate send for dedupe_key=%s", request.dedupe_key)
            return EmailDeliveryResult(success=True, was_duplicate_skip=True)

        logger.info("Sending shortlist email to %s <%s>", request.to_name, request.to_email)
        try:
            resend_id = await self._call_resend(request)
        except Exception as e:
            logger.exception("Failed to send email to %s", request.to_email)
            return EmailDeliveryResult(success=False, error=str(e))

        self.sent_log.mark_sent(request.dedupe_key, resend_id)
        return EmailDeliveryResult(success=True, resend_id=resend_id)


__all__ = ["EmailSender", "EmailDeliveryRequest", "EmailDeliveryResult"]