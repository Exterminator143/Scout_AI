from datetime import datetime, timezone
from flask import Blueprint, jsonify, request
from flask_jwt_extended import create_access_token, jwt_required
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

from backend.utils.auth_helper import get_current_company
from backend.utils.db import companies_collection

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/register", methods=["POST"])
def register():
    body = request.get_json() or {}
    company_name = (body.get("company_name") or "").strip()
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""

    if not company_name or not email or not password:
        return jsonify({"error": "Fields 'company_name', 'email', and 'password' are required"}), 400

    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400

    company_doc = {
        "company_name": company_name,
        "email": email,
        "password_hash": generate_password_hash(password),
        "plan": body.get("plan", "free"),
        "created_at": datetime.now(timezone.utc),
    }

    try:
        inserted = companies_collection.insert_one(company_doc)
    except DuplicateKeyError:
        return jsonify({"error": "A company with this email is already registered"}), 409

    company_id = str(inserted.inserted_id)
    token = create_access_token(identity=company_id)

    return jsonify({
        "message": "Company registered successfully",
        "access_token": token,
        "company": {
            "company_id": company_id,
            "company_name": company_name,
            "email": email,
            "plan": company_doc["plan"],
        },
    }), 201


@auth_bp.route("/login", methods=["POST"])
def login():
    body = request.get_json() or {}
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Fields 'email' and 'password' are required"}), 400

    company = companies_collection.find_one({"email": email})
    if not company or not check_password_hash(company.get("password_hash", ""), password):
        return jsonify({"error": "Invalid email or password"}), 401

    company_id = str(company["_id"])
    token = create_access_token(identity=company_id)

    return jsonify({
        "message": "Login successful",
        "access_token": token,
        "company": {
            "company_id": company_id,
            "company_name": company.get("company_name", ""),
            "email": company.get("email", ""),
            "plan": company.get("plan", "free"),
        },
    }), 200


@auth_bp.route("/demo", methods=["POST"])
def demo_login():
    """Convenience endpoint to get or create a demo company token in one click."""
    demo_email = "demo@scoutai.local"
    company = companies_collection.find_one({"email": demo_email})
    if not company:
        company_doc = {
            "company_name": "Northwind Analytics",
            "email": demo_email,
            "password_hash": generate_password_hash("scoutai-demo"),
            "plan": "pro",
            "created_at": datetime.now(timezone.utc),
        }
        inserted = companies_collection.insert_one(company_doc)
        company_id = str(inserted.inserted_id)
        company = {**company_doc, "_id": inserted.inserted_id}
    else:
        company_id = str(company["_id"])

    token = create_access_token(identity=company_id)
    return jsonify({
        "message": "Demo login successful",
        "access_token": token,
        "company": {
            "company_id": company_id,
            "company_name": company.get("company_name", "Northwind Analytics"),
            "email": company.get("email", demo_email),
            "plan": company.get("plan", "pro"),
        },
    }), 200


@auth_bp.route("/me", methods=["GET"])
@jwt_required()
def me():
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401
    return jsonify({"company": company}), 200
