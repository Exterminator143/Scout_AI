"""
config.py

Central place for every environment variable HireFlow AI's backend needs.
Nothing else in the codebase should call os.getenv() directly - always go
through Config.SOMETHING, so there's exactly one place to check when you're
wondering "where does this value come from."

Lives at backend/config.py - one level above utils/, which is why db.py's
sys.path fix walks up one directory to find this file.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Loads backend/.env into the process's environment variables. Must happen
# before any os.getenv() calls below, or they'll all return None.
load_dotenv(Path(__file__).resolve().parent / ".env")
load_dotenv()


class Config:
    # --- MongoDB ---
    MONGODB_URI = os.getenv("MONGODB_URI")
    DB_NAME = os.getenv("DB_NAME", "hireflow")

    # --- Gemini (Agents 1-3, 5, 7's notification step) ---
    GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    # --- Resend (Agent 4 + Agent 7 delivery) ---
    RESEND_API_KEY = os.getenv("RESEND_API_KEY")

    # --- Flask ---
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-change-in-production")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-jwt-secret-change-in-production")

    @classmethod
    def validate(cls):
        """Call this once at server startup to fail loudly instead of
        quietly running with a missing/None config value."""
        required = ["MONGODB_URI", "GOOGLE_API_KEY"]
        missing = [name for name in required if not getattr(cls, name)]
        if missing:
            raise EnvironmentError(
                f"Missing required environment variables: {', '.join(missing)}. "
                f"Check your backend/.env file."
            )
