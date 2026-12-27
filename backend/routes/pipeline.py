from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required
from backend.utils.db import candidates_collection, pipeline_collection
from backend.utils.auth_helper import get_current_company
from backend.agent_4.email_sender import EmailSender
from backend.agent_4.email_model import EmailDeliveryRequest, EmailContent
from datetime import datetime, timezone
import asyncio
from bson import ObjectId
from bson.errors import InvalidId

pipeline_bp = Blueprint("pipeline", __name__)

@pipeline_bp.route("/notify", methods=["POST"])
@jwt_required()
def notify_status():
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    body = request.get_json() or {}
    candidate_id = body.get("candidate_id")
    agent_id = body.get("agent_id")
    status = body.get("status")
    message = body.get("message")
    recipient_email = body.get("recipient_email")

    if not candidate_id or not agent_id or not status or not message:
        return jsonify({"error": "Fields 'candidate_id', 'agent_id', 'status', and 'message' are required"}), 400

    try:
        candidate_oid = ObjectId(candidate_id)
        candidate = candidates_collection.find_one({
            "_id": candidate_oid,
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    # Log execution audit to pipeline collection
    audit_doc = {
        "candidate_id": str(candidate_oid),
        "company_id": company["company_id"],
        "agent_id": agent_id,
        "status": status,
        "message": message,
        "timestamp": datetime.now(timezone.utc)
    }
    inserted = pipeline_collection.insert_one(audit_doc)
    audit_doc["_id"] = inserted.inserted_id

    # Optional email delivery via Resend if recipient_email is provided
    email_delivery_result = None
    if recipient_email:
        try:
            sender = EmailSender()
            req_obj = EmailDeliveryRequest(
                to_email=recipient_email,
                to_name=candidate.get("candidate_name", "Recipient"),
                from_email=company.get("email") or "alerts@scoutai.com",
                from_name="ScoutAI Pipeline Alerts",
                content=EmailContent(
                    subject=f"ScoutAI Alert: {agent_id.upper()} status update",
                    body=f"Hello,\n\nThe pipeline status for candidate {candidate.get('candidate_name', 'Unknown')} has been updated.\n\nAgent: {agent_id}\nStatus: {status}\nDetails: {message}\n\nThank you,\nScoutAI System"
                ),
                dedupe_key=f"alert_{candidate_id}_{agent_id}_{status}_{int(datetime.now(timezone.utc).timestamp())}"
            )
            send_result = asyncio.run(sender.send(req_obj))
            email_delivery_result = send_result.model_dump(mode="json")
        except Exception as e:
            email_delivery_result = {"success": False, "error": str(e)}

    # Stringify ObjectId in response
    audit_doc["_id"] = str(audit_doc["_id"])
    audit_doc["timestamp"] = audit_doc["timestamp"].isoformat()

    return jsonify({
        "message": "Pipeline alert processed successfully",
        "audit_log": audit_doc,
        "email_delivery": email_delivery_result
    }), 200
