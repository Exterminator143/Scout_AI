from flask import Blueprint, request, jsonify
# pyrefly: ignore [missing-import]
from flask_jwt_extended import jwt_required
from backend.agent_2.resume_matcher import ResumeMatcherAgent
from backend.agent_2.models import JobRequirements, ScoringRequest
from backend.utils.file_extractor import extract_text_from_file
from backend.utils.db import jobs_collection, candidates_collection
from backend.utils.auth_helper import get_current_company
from datetime import datetime, timezone
import asyncio
from bson import ObjectId
from bson.errors import InvalidId

# Imports for Agent 3 (Interview Question Generator)
from backend.agent_3.interview_question import InterviewQuestionAgent
from backend.agent_3.interview_model import InterviewGenRequest, QuestionCategory
from backend.agent_3.models import (
    JobRequirements as Agent3JobRequirements,
    ResumeMatchResult as Agent3ResumeMatchResult
)

# Imports for Agent 4 (Email Sender / Content Generator)
from backend.agent_4.email_content import EmailContentAgent
from backend.agent_4.email_sender import EmailSender
from backend.agent_4.email_model import EmailGenRequest, EmailDeliveryRequest, EmailContent

# Imports for Agent 5 (Answer Evaluator)
from backend.agent_5.answer_evaluator import AnswerEvaluatorAgent
from backend.agent_5.models import AnswerType, QuestionAnswerPair

candidates_bp = Blueprint("candidates", __name__)


def _parse_min_years(job_doc: dict) -> int:
    if job_doc.get("min_years_experience") is not None:
        return int(job_doc["min_years_experience"])
    exp = job_doc.get("experience_years")
    if exp:
        import re
        m = re.search(r"\d+", str(exp))
        if m:
            return int(m.group(0))
    return 0


def screen_resume(resume_text: str, job_doc: dict, candidate_id: str) -> dict:
    try:
        agent = ResumeMatcherAgent()
        job_req = JobRequirements(
            title=job_doc.get("title", "Job Posting"),
            required_skills=job_doc.get("required_skills") or job_doc.get("skills") or [],
            nice_to_have_skills=job_doc.get("nice_to_have_skills", []),
            min_years_experience=_parse_min_years(job_doc)
        )
        req = ScoringRequest(
            job=job_req,
            resume_text=resume_text,
            candidate_id=candidate_id
        )
        match_result = asyncio.run(agent.score(req))
        return {"success": True, "data": match_result.model_dump()}
    except Exception as e:
        return {"success": False, "error": str(e)}


def serialize_candidate(candidate: dict) -> dict:
    candidate["_id"] = str(candidate["_id"])
    if "company_id" in candidate:
        candidate["company_id"] = str(candidate["company_id"])
    if "job_id" in candidate:
        candidate["job_id"] = str(candidate["job_id"])
    if "created_at" in candidate and isinstance(candidate["created_at"], datetime):
        candidate["created_at"] = candidate["created_at"].isoformat()
    if "updated_at" in candidate and isinstance(candidate["updated_at"], datetime):
        candidate["updated_at"] = candidate["updated_at"].isoformat()
    return candidate


@candidates_bp.route("/<job_id>/candidates", methods=["POST"])
@jwt_required()
def create_candidate(job_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        job = jobs_collection.find_one({
            "_id": ObjectId(job_id),
            "company_id": company["company_id"],
        })
    except InvalidId:
        return jsonify({"error": "Invalid job_id"}), 400

    if not job:
        return jsonify({"error": "Job not found"}), 404

    resume_text = None
    if "file" in request.files:
        extraction = extract_text_from_file(request.files["file"])
        if not extraction["success"]:
            return jsonify({"error": extraction["error"]}), 400
        resume_text = extraction["text"]
    elif request.is_json:
        body = request.get_json()
        resume_text = (body.get("resume_text") or "").strip()

    if not resume_text:
        return jsonify({"error": "Provide either resume_text or upload a file"}), 400

    # Extract optional metadata from form parameters or JSON payload
    candidate_name = request.form.get("candidate_name") or (request.json.get("candidate_name") if request.is_json else None) or "the candidate"
    email = request.form.get("email") or (request.json.get("email") if request.is_json else None) or ""

    candidate_oid = ObjectId()
    result = screen_resume(resume_text, job, str(candidate_oid))
    if not result["success"]:
        return jsonify({"error": result["error"]}), 500

    candidate_doc = {
        "_id": candidate_oid,
        **result["data"],
        "candidate_name": candidate_name,
        "email": email,
        "job_id": ObjectId(job_id),
        "company_id": company["company_id"],
        "raw_resume_text": resume_text,
        "status": "screened",
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }

    inserted = candidates_collection.insert_one(candidate_doc)
    jobs_collection.update_one({"_id": ObjectId(job_id)}, {"$inc": {"candidates_count": 1}})

    return jsonify({
        "message": "Candidate screened successfully",
        "candidate_id": str(inserted.inserted_id),
        "candidate": serialize_candidate(candidate_doc),
    }), 201


@candidates_bp.route("/<job_id>/candidates", methods=["GET"])
@jwt_required()
def get_candidates(job_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        job_oid = ObjectId(job_id)
    except InvalidId:
        return jsonify({"error": "Invalid job_id"}), 400

    candidates = list(candidates_collection.find({
        "job_id": job_oid,
        "company_id": company["company_id"],
    }).sort("match_score", -1))

    return jsonify({
        "candidates": [serialize_candidate(c) for c in candidates],
        "total": len(candidates),
    }), 200


@candidates_bp.route("/candidates/<candidate_id>", methods=["GET"])
@jwt_required()
def get_candidate(candidate_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"],
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
        return jsonify(serialize_candidate(candidate)), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# --- Agent 3 (Interview Questions) ---

@candidates_bp.route("/candidates/<candidate_id>/questions", methods=["POST"])
@jwt_required()
def generate_questions(candidate_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    # Retrieve the job
    job = jobs_collection.find_one({"_id": candidate["job_id"]})
    if not job:
        return jsonify({"error": "Job posting not found"}), 404

    try:
        # Reconstruct models for Agent 3
        job_req = Agent3JobRequirements(
            title=job.get("title", "Job Posting"),
            required_skills=job.get("required_skills") or job.get("skills") or [],
            nice_to_have_skills=job.get("nice_to_have_skills", []),
            min_years_experience=_parse_min_years(job)
        )
        match_res = Agent3ResumeMatchResult(
            match_score=candidate.get("match_score", 0),
            matched_skills=candidate.get("matched_skills", []),
            missing_skills=candidate.get("missing_skills", []),
            recommendation=candidate.get("recommendation", "maybe"),
            reasoning=candidate.get("reasoning", "")
        )

        agent = InterviewQuestionAgent()
        req_obj = InterviewGenRequest(
            job=job_req,
            match_result=match_res,
            candidate_id=str(candidate["_id"]),
            candidate_name=candidate.get("candidate_name", "the candidate")
        )

        question_set = asyncio.run(agent.generate(req_obj))
        question_set_json = question_set.model_dump(mode="json")

        # Save to candidate document
        candidates_collection.update_one(
            {"_id": candidate["_id"]},
            {
                "$set": {
                    "interview_questions": question_set_json["questions"],
                    "status": "questions_generated",
                    "updated_at": datetime.now(timezone.utc)
                }
            }
        )

        return jsonify({
            "message": "Questions generated successfully",
            "candidate_id": candidate_id,
            "questions": question_set_json["questions"]
        }), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@candidates_bp.route("/candidates/<candidate_id>/questions", methods=["GET"])
@jwt_required()
def get_questions(candidate_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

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
        return jsonify({"error": "Questions have not been generated yet for this candidate"}), 404

    return jsonify({"questions": questions}), 200


# --- Agent 4 (Email Outreach) ---

@candidates_bp.route("/candidates/<candidate_id>/email/generate", methods=["POST"])
@jwt_required()
def generate_email(candidate_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    job = jobs_collection.find_one({"_id": candidate["job_id"]})
    if not job:
        return jsonify({"error": "Job posting not found"}), 404

    body = request.get_json() or {}
    next_step = body.get("next_step", "a short video interview")
    scheduling_link = body.get("scheduling_link", "https://calendly.com/interview")
    hiring_manager_name = body.get("hiring_manager_name", "Hiring Manager")

    try:
        agent = EmailContentAgent()
        req_obj = EmailGenRequest(
            candidate_name=candidate.get("candidate_name", "the candidate"),
            job_title=job.get("title", "Job Posting"),
            company_name=company["company_name"],
            hiring_manager_name=hiring_manager_name,
            next_step=next_step,
            scheduling_link=scheduling_link
        )

        email_content = asyncio.run(agent.generate(req_obj))
        email_content_json = email_content.model_dump(mode="json")

        # Save to candidate document
        candidates_collection.update_one(
            {"_id": candidate["_id"]},
            {
                "$set": {
                    "generated_email": email_content_json,
                    "updated_at": datetime.now(timezone.utc)
                }
            }
        )

        return jsonify({
            "message": "Outreach email generated successfully",
            "email": email_content_json
        }), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@candidates_bp.route("/candidates/<candidate_id>/email/send", methods=["POST"])
@jwt_required()
def send_email(candidate_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    if "generated_email" not in candidate:
        return jsonify({"error": "Generate email outreach content first using /generate"}), 400

    body = request.get_json() or {}
    candidate_email = body.get("email") or candidate.get("email")
    if not candidate_email:
        return jsonify({"error": "Candidate email address is required (none stored in candidate record)"}), 400

    try:
        sender = EmailSender()
        req_obj = EmailDeliveryRequest(
            to_email=candidate_email,
            to_name=candidate.get("candidate_name", "the candidate"),
            from_email=company.get("email") or "outreach@scoutai.com",
            from_name=company.get("company_name", "ScoutAI Outreach"),
            content=EmailContent(**candidate["generated_email"]),
            dedupe_key=f"{candidate_id}_{candidate['job_id']}"
        )

        send_result = asyncio.run(sender.send(req_obj))
        send_result_json = send_result.model_dump(mode="json")

        if send_result_json["success"]:
            # Update status
            candidates_collection.update_one(
                {"_id": candidate["_id"]},
                {
                    "$set": {
                        "status": "outreach_sent",
                        "email_delivery_result": send_result_json,
                        "updated_at": datetime.now(timezone.utc)
                    }
                }
            )

        return jsonify({
            "message": "Email delivery operation completed",
            "result": send_result_json
        }), 200

    except EnvironmentError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# --- Agent 5 (Candidate Answer Evaluator) ---

@candidates_bp.route("/candidates/<candidate_id>/evaluate", methods=["POST"])
@jwt_required()
def evaluate_answer(candidate_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    body = request.get_json() or {}
    question = body.get("question")
    answer_text = body.get("answer_text")
    answer_type_str = body.get("answer_type")
    category = body.get("category")
    code_language = body.get("code_language")

    if not question or not answer_text or not answer_type_str:
        return jsonify({"error": "Fields 'question', 'answer_text', and 'answer_type' are required"}), 400

    try:
        answer_type = AnswerType(answer_type_str.lower())
    except ValueError:
        return jsonify({"error": f"Invalid answer_type. Allowed values: {[t.value for t in AnswerType]}"}), 400

    try:
        pair = QuestionAnswerPair(
            question=question,
            answer_text=answer_text,
            answer_type=answer_type,
            category=category,
            code_language=code_language
        )

        agent = AnswerEvaluatorAgent()
        evaluation = asyncio.run(agent.evaluate_answer(pair))
        evaluation_json = evaluation.model_dump(mode="json")

        evaluated_answer_dict = {
            "question": question,
            "answer_text": answer_text,
            "answer_type": answer_type.value,
            "category": category,
            "code_language": code_language,
            "evaluation": evaluation_json
        }

        # Push to candidates_collection under evaluated_answers array
        candidates_collection.update_one(
            {"_id": candidate["_id"]},
            {
                "$push": {"evaluated_answers": evaluated_answer_dict},
                "$set": {"updated_at": datetime.now(timezone.utc)}
            }
        )

        return jsonify({
            "message": "Answer evaluated successfully",
            "evaluation": evaluation_json
        }), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@candidates_bp.route("/candidates/<candidate_id>/evaluate/finalize", methods=["POST"])
@jwt_required()
def finalize_evaluation(candidate_id):
    company = get_current_company()
    if not company:
        return jsonify({"error": "Unauthorized or company not found"}), 401

    try:
        candidate = candidates_collection.find_one({
            "_id": ObjectId(candidate_id),
            "company_id": company["company_id"]
        })
        if not candidate:
            return jsonify({"error": "Candidate not found"}), 404
    except InvalidId:
        return jsonify({"error": "Invalid candidate_id"}), 400

    body = request.get_json(silent=True) or {}
    incoming_answers = body.get("answers")

    evaluated_answers_list = candidate.get("evaluated_answers", [])
    if not incoming_answers and not evaluated_answers_list:
        live_transcripts = candidate.get("live_transcripts", [])
        if live_transcripts:
            incoming_answers = [
                {
                    "question": t["question"],
                    "answer_text": t.get("transcribed_text") or "(no answer captured)",
                    "answer_type": "speech",
                    "category": t.get("category"),
                }
                for t in live_transcripts
            ]

    source_items = incoming_answers if incoming_answers else evaluated_answers_list
    if not source_items:
        return jsonify({"error": "No answers found to finalize. Submit 'answers' or call /evaluate first."}), 400

    try:
        # Reconstruct pairs
        pairs = []
        for item in source_items:
            pairs.append(QuestionAnswerPair(
                question=item["question"],
                answer_text=item.get("answer_text") or "(no answer captured)",
                answer_type=AnswerType((item.get("answer_type") or "speech").lower()),
                category=item.get("category"),
                code_language=item.get("code_language")
            ))

        agent = AnswerEvaluatorAgent()
        final_result = asyncio.run(agent.evaluate_interview(candidate_id=candidate_id, pairs=pairs))
        final_result_json = final_result.model_dump(mode="json")

        # Preserve answer_text alongside each evaluation so repeated /finalize calls work cleanly
        stored_answers = [
            {
                **item,
                "answer_text": pair.answer_text,
                "code_language": pair.code_language,
            }
            for item, pair in zip(final_result_json["per_answer_results"], pairs)
        ]

        # Save the final summary into candidate document
        candidates_collection.update_one(
            {"_id": candidate["_id"]},
            {
                "$set": {
                    "evaluated_answers": stored_answers,
                    "overall_score": final_result_json["overall_score"],
                    "overall_recommendation": final_result_json["overall_recommendation"],
                    "summary_reasoning": final_result_json["summary_reasoning"],
                    "status": "evaluated",
                    "updated_at": datetime.now(timezone.utc)
                }
            }
        )

        return jsonify({
            "message": "Evaluation finalized successfully",
            "final_evaluation": final_result_json
        }), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500