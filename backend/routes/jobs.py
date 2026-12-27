import re
from datetime import datetime, timezone
from bson import ObjectId
from bson.errors import InvalidId
from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from backend.agent_1.jd_parser import JDParserAgent
from backend.utils.auth_helper import get_current_company
from backend.utils.db import jobs_collection
from backend.utils.file_extractor import extract_text_from_file

jobs_bp = Blueprint("jobs", __name__)


def _parse_min_years(experience_years: str | None) -> int:
    """Convert free-form experience string like '3-5 years' or '5+' into an int."""
    if not experience_years:
        return 0
    match = re.search(r"\d+", str(experience_years))
    return int(match.group(0)) if match else 0


def parse_jd(jd_text: str) -> dict:
    try:
        agent = JDParserAgent()
        parsed_schema = agent.parse_one_sync(jd_text)
        data = parsed_schema.model_dump()
        # Normalize fields so Agents 2 and 3 can consume jobs directly
        data["required_skills"] = data.get("skills", [])
        data.setdefault("nice_to_have_skills", [])
        data["min_years_experience"] = _parse_min_years(data.get("experience_years"))
        return {"success": True, "data": data}
    except Exception as e:
        return {"success": False, "error": str(e)}


def serialize_job(job: dict) -> dict:
    job = dict(job)
    job["_id"] = str(job["_id"])
    if "company_id" in job:
        job["company_id"] = str(job["company_id"])
    if "created_at" in job and isinstance(job["created_at"], datetime):
        job["created_at"] = job["created_at"].isoformat()
    if "updated_at" in job and isinstance(job["updated_at"], datetime):
        job["updated_at"] = job["updated_at"].isoformat()
    return job


@jobs_bp.route("/", methods=["POST"])
@jwt_required()
def create_job():
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401
    jd_text = None

    if "file" in request.files:
        file = request.files["file"]
        extraction = extract_text_from_file(file)
        if not extraction["success"]:
            return jsonify({"error": extraction["error"]}), 400
        jd_text = extraction["text"]
    elif request.is_json:
        body = request.get_json() or {}
        jd_text = (body.get("jd_text") or "").strip()

    if not jd_text:
        return jsonify({"error": "Provide either jd_text or upload a file"}), 400

    result = parse_jd(jd_text)
    if not result["success"]:
        return jsonify({"error": result["error"]}), 500

    now = datetime.now(timezone.utc)
    job_doc = {
        **result["data"],
        "company_id": company["company_id"],
        "company_name": company["company_name"],
        "raw_jd_text": jd_text,
        "status": "active",
        "candidates_count": 0,
        "created_at": now,
        "updated_at": now,
    }

    inserted = jobs_collection.insert_one(job_doc)
    job_doc["_id"] = inserted.inserted_id

    return jsonify({
        "message": "Job created successfully",
        "job_id": str(inserted.inserted_id),
        "job": serialize_job(job_doc),
    }), 201


@jobs_bp.route("/", methods=["GET"])
@jwt_required()
def get_jobs():
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401
    jobs = list(
        jobs_collection.find({"company_id": company["company_id"]}).sort("created_at", -1)
    )
    return jsonify({"jobs": [serialize_job(j) for j in jobs], "total": len(jobs)}), 200


@jobs_bp.route("/<job_id>", methods=["GET"])
@jwt_required()
def get_job(job_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401
    try:
        job_oid = ObjectId(job_id)
    except InvalidId:
        return jsonify({"error": "Invalid job_id"}), 400

    job = jobs_collection.find_one({
        "_id": job_oid,
        "company_id": company["company_id"],
    })
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(serialize_job(job)), 200
