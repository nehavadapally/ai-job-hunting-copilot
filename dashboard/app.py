"""AI Job Hunting Copilot dashboard Databricks App.

Serves a Flask frontend and JSON API. All data access goes through local
`services.py` / `repositories.py` modules and Lakebase.
"""
from __future__ import annotations

import logging
import os
from datetime import date

from databricks.sdk import WorkspaceClient
from flask import Flask, jsonify, render_template, request

from repositories import ApplicationRepository, UserRepository
from services import ApplicationService, JobService, ProfileService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("job-copilot-dashboard")

app = Flask(__name__)
_w = WorkspaceClient()


def _json_body() -> dict:
    return request.get_json(silent=True) or {}


def _current_email() -> str:
    return (
        request.headers.get("X-Forwarded-Email")
        or request.headers.get("X-Forwarded-User")
        or os.environ.get("DEMO_USER_EMAIL")
        or _w.current_user.me().user_name
    )


def _iso_date(value: str | None):
    return date.fromisoformat(value) if value else None


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok"})


# @app.errorhandler(Exception)
# def handle_exception(error):
#     logger.exception("Unhandled dashboard request error")
#     status = getattr(error, "code", 500)
#     if not isinstance(status, int):
#         status = 500
#     if status >= 500:
#         message = "The job service is temporarily unavailable. Please refresh or try again later."
#     else:
#         message = str(error)
#     return jsonify({"error": message}), status

@app.errorhandler(Exception)
def handle_exception(error):
    import traceback

    print("========== PROFILE ERROR ==========")
    print(type(error).__name__)
    print(str(error))
    traceback.print_exc()
    print("===================================")

    return jsonify({
        "error": type(error).__name__,
        "message": str(error)
    }), 500

@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/session")
def create_session():
    body = _json_body()
    email = (body.get("email") or _current_email()).strip().lower()
    display_name = (body.get("display_name") or email.split("@")[0]).strip()
    if not email:
        return jsonify({"error": "Email is required."}), 400
    return jsonify(UserRepository.get_or_create(email, display_name))


@app.get("/api/profile/<user_id>")
def get_profile(user_id: str):
    profile = UserRepository.get_profile(user_id)
    return jsonify(profile or {})


@app.post("/api/profile/<user_id>")
def save_profile(user_id: str):
    body = _json_body()
    result = ProfileService.save_profile(
        user_id,
        headline=body.get("headline", ""),
        summary=body.get("summary", ""),
        target_roles=body.get("target_roles", ""),
        preferred_locations=body.get("preferred_locations", ""),
        remote_preference=body.get("remote_preference", "any"),
        salary_min=int(body["salary_min"]) if body.get("salary_min") not in (None, "") else None,
        salary_currency=body.get("salary_currency", "GBP"),
        years_experience=float(body["years_experience"]) if body.get("years_experience") not in (None, "") else None,
        resume_text=body.get("resume_text", ""),
        skills=body.get("skills", ""),
    )
    return jsonify(result)


@app.post("/api/jobs/search")
def search_jobs():
    body = _json_body()
    jobs = JobService.search_jobs(
        body.get("user_id", ""),
        body.get("query", ""),
        location=body.get("location") or None,
        remote_only=bool(body.get("remote_only", False)),
        top_k=int(body.get("top_k", 10)),
    )
    return jsonify({"count": len(jobs), "jobs": jobs})


@app.get("/api/jobs/<job_id>/explain")
def explain_job(job_id: str):
    return jsonify(JobService.explain_match(request.args.get("user_id", ""), job_id))


@app.get("/api/applications")
def list_applications():
    rows = ApplicationRepository.list_pipeline(request.args.get("user_id", ""))
    return jsonify({"count": len(rows), "applications": rows})


@app.post("/api/applications")
def track_application():
    body = _json_body()
    stage = body.get("stage", "saved")
    if stage in {"rejected", "withdrawn"} and not body.get("confirmed"):
        return jsonify({"confirmation_required": True, "message": f"Confirm moving this application to {stage}."}), 409
    result = ApplicationService.track_job(
        body.get("user_id", ""),
        body.get("job_id", ""),
        stage,
        _iso_date(body.get("follow_up_date")),
    )
    return jsonify(result)


@app.get("/api/applications/stale")
def stale_applications():
    days = max(3, min(int(request.args.get("days", 14)), 90))
    rows = ApplicationRepository.stale(request.args.get("user_id", ""), days)
    return jsonify({"count": len(rows), "threshold_days": days, "applications": rows})


@app.post("/api/interview-notes")
def add_interview_note():
    body = _json_body()
    note_text = (body.get("note_text") or "").strip()
    if not note_text:
        return jsonify({"error": "Interview note text is required."}), 400
    result = ApplicationRepository.add_interview_note(
        body.get("application_id", ""),
        note_text,
        _iso_date(body.get("interview_date")),
        _iso_date(body.get("follow_up_date")),
    )
    return jsonify(result)


if __name__ == "__main__":
    port = int(os.getenv("DATABRICKS_APP_PORT", os.getenv("PORT", "8000")))
    app.run(host="0.0.0.0", port=port)
