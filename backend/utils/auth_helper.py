"""
backend/utils/auth_helper.py

Central place for turning the JWT identity on the current request into the
company record it belongs to. Every @jwt_required() route across all 7
agent blueprints calls get_current_company() exactly once, right after the
decorator, so multi-tenant scoping stays consistent everywhere.
"""

from flask_jwt_extended import get_jwt_identity, get_jwt
from backend.utils.db import companies_collection
from bson import ObjectId
from bson.errors import InvalidId


def get_current_company() -> dict | None:
    """
    Resolve the authenticated company from the JWT on the current request.

    Expects the access token to have been issued with the company's Mongo
    _id as the JWT subject (identity), e.g.:
        create_access_token(identity=str(company["_id"]))

    Returns:
        {"company_id": str, "company_name": str, "email": str, ...} or None
        if the token is missing/invalid or the company no longer exists.
    """
    identity = get_jwt_identity()
    if not identity:
        return None

    try:
        company_oid = ObjectId(identity)
    except (InvalidId, TypeError):
        return None

    company = companies_collection.find_one({"_id": company_oid})
    if not company:
        return None

    return {
        "company_id": str(company["_id"]),
        "company_name": company.get("company_name", ""),
        "email": company.get("email", ""),
        "plan": company.get("plan", "free"),
    }


def get_current_claims() -> dict:
    """
    Convenience accessor for any extra claims stuffed into the JWT
    (e.g. role, plan tier) without a DB round trip. Use this in routes
    that only need to gate on a claim rather than full company data.
    """
    return get_jwt() or {}
