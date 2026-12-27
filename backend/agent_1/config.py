"""
config.py
Centralized, .env-driven configuration for the JD Parser agent.

Create a .env file next to this one with at minimum:
    GOOGLE_API_KEY=your_key_here

All other settings have sane defaults and can be overridden via .env
without touching any code.
"""

import os
from pathlib import Path
try:
    from dotenv import load_dotenv
except Exception:  # dotenv may not be installed in some environments
    def load_dotenv(*args, **kwargs):
        """No-op fallback if python-dotenv isn't available."""
        return None


load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()


class Config:
    GOOGLE_API_KEY: str = os.environ.get("GOOGLE_API_KEY", "")

    MODEL_NAME: str = os.environ.get("JD_PARSER_MODEL", "gemini-2.5-flash")
    TEMPERATURE: float = float(os.environ.get("JD_PARSER_TEMPERATURE", "0.1"))

    # How many JDs are in-flight to the API at once during batch runs.
    MAX_CONCURRENCY: int = int(os.environ.get("JD_PARSER_MAX_CONCURRENCY", "5"))

    # Where parsed results are cached on disk, keyed by a hash of the JD text.
    CACHE_DIR: str = os.environ.get("JD_PARSER_CACHE_DIR", ".cache/jd_parser")

    # Retry attempts per JD on transient failures (network blips, malformed JSON, etc.)
    MAX_RETRIES: int = int(os.environ.get("JD_PARSER_MAX_RETRIES", "3"))

    @classmethod
    def validate(cls) -> None:
        if not cls.GOOGLE_API_KEY:
            raise EnvironmentError(
                "GOOGLE_API_KEY not found. Add it to a .env file in this directory:\n"
                "GOOGLE_API_KEY=your_key_here"
            )