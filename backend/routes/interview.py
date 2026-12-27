from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required
from backend.utils.db import candidates_collection, pipeline_collection
from backend.utils.auth_helper import get_current_company
from datetime import datetime, timezone
from bson import ObjectId
from bson.errors import InvalidId

interview_bp = Blueprint("interview", __name__)

@interview_bp.route("/session/start", methods=["POST"])
@jwt_required()
def start_session():
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    body = request.get_json() or {}
    candidate_id = body.get("candidate_id")
    if not candidate_id:
        return jsonify({"error": "Field 'candidate_id' is required"}), 400

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    questions = candidate.get("interview_questions")
    if not questions:
        return jsonify({"error": "Interview questions have not been generated for this candidate yet"}), 400

    # Initialize live_transcripts array in DB if not exists
    candidates_collection.update_one(
        {"_id": candidate["_id"]},
        {
            "$set": {
                "status": "interview_started",
                "interview_started_at": datetime.now(timezone.utc),
                "live_transcripts": []
            }
        }
    )

    # Log to pipeline collection
    pipeline_collection.insert_one({
        "candidate_id": str(candidate["_id"]),
        "company_id": company["company_id"],
        "agent_id": "agent_6",
        "action": "start_session",
        "status": "started",
        "timestamp": datetime.now(timezone.utc)
    })

    return jsonify({
        "message": "AI interview session started",
        "candidate_id": candidate_id,
        "candidate_name": candidate.get("candidate_name"),
        "questions": questions,
        "session_config": {
            "lang": "en-US",
            "silenceTimeoutMs": 4000
        }
    }), 200


@interview_bp.route("/session/transcribe", methods=["POST"])
@jwt_required()
def save_transcript():
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    body = request.get_json() or {}
    candidate_id = body.get("candidate_id")
    question_index = body.get("question_index")
    question = body.get("question")
    transcribed_text = body.get("transcribed_text")

    if not candidate_id or question_index is None or not question or transcribed_text is None:
        return jsonify({"error": "Fields 'candidate_id', 'question_index', 'question', and 'transcribed_text' are required"}), 400

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    transcript_turn = {
        "question_index": question_index,
        "question": question,
        "transcribed_text": transcribed_text,
        "category": body.get("category"),
        "timestamp": datetime.now(timezone.utc)
    }

    # Append to candidate's live_transcripts
    candidates_collection.update_one(
        {"_id": candidate["_id"]},
        {
            "$push": {"live_transcripts": transcript_turn},
            "$set": {"updated_at": datetime.now(timezone.utc)}
        }
    )

    # Log to audit pipeline
    pipeline_collection.insert_one({
        "candidate_id": str(candidate["_id"]),
        "company_id": company["company_id"],
        "agent_id": "agent_6",
        "action": "transcribe_turn",
        "question_index": question_index,
        "status": "success",
        "timestamp": datetime.now(timezone.utc)
    })

    return jsonify({
        "message": "Transcript turn saved successfully",
        "turn": {
            "question_index": question_index,
            "question": question,
            "transcribed_text": transcribed_text,
            "timestamp": transcript_turn["timestamp"].isoformat()
        }
    }), 200
