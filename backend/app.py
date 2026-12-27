import os
import sys

# Ensure project root is on sys.path so `backend.*` imports always resolve
# without putting agent_1..5 on sys.path (which would cause module name collisions).
backend_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(backend_dir)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from datetime import timedelta
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS
from flask_jwt_extended import JWTManager

from backend.config import Config
from backend.routes.auth import auth_bp
from backend.routes.jobs import jobs_bp
from backend.agent_2.bp import candidates_bp
from backend.routes.interview import interview_bp
from backend.routes.pipeline import pipeline_bp
from backend.utils.db import USING_LOCAL_DB

# Validate configuration on startup
Config.validate()

FRONTEND_DIR = os.path.join(backend_dir, "agent_6")

app = Flask(__name__)
app.config["SECRET_KEY"] = Config.SECRET_KEY
app.config["JWT_SECRET_KEY"] = Config.JWT_SECRET_KEY
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=24)

# Enable CORS for frontend cross-origin requests (e.g. from port 8000)
CORS(app, resources={r"/*": {"origins": "*"}})

# Enable JWT
jwt = JWTManager(app)

# Register Blueprints
app.register_blueprint(auth_bp, url_prefix="/auth")
app.register_blueprint(jobs_bp, url_prefix="/jobs")
app.register_blueprint(candidates_bp)
app.register_blueprint(interview_bp, url_prefix="/interview")
app.register_blueprint(pipeline_bp, url_prefix="/pipeline")


@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({
        "status": "healthy",
        "service": "ScoutAI Backend",
        "database": "local_json" if USING_LOCAL_DB else "mongodb",
        "resend_configured": bool(Config.RESEND_API_KEY),
    }), 200


@app.route("/", methods=["GET"])
def index():
    return send_from_directory(FRONTEND_DIR, "Demo.html")


@app.route("/<path:filename>", methods=["GET"])
def frontend_assets(filename: str):
    return send_from_directory(FRONTEND_DIR, filename)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
