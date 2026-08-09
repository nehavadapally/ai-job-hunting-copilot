"""AI Job Hunting Copilot dashboard Databricks App.

Serves a Flask frontend and JSON API. All user-owned records are checked against
``user_id`` in the repository layer. Operational tables such as
``ingestion_runs`` and ``agent_traces`` remain backend-only.
"""
from __future__ import annotations

import logging
import os
from datetime import date

from databricks.sdk import WorkspaceClient
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from repositories import ApplicationRepository, UserRepository
from services import (
    ApplicationService,
    ContactService,
    JobService,
    MaterialService,
    ProfileService,
    SavedJobService,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("job-copilot-dashboard")

app = Flask(__name__)
_w = WorkspaceClient()


def _json_body() -> dict:
    return request.get_json(silent=True) or {}


def _current_email() -> str:
    """Resolve the Databricks user email when the request body omits it."""
    email = (
        request.headers.get("X-Forwarded-Email")
        or request.headers.get("X-Forwarded-User")
        or os.environ.get("DEMO_USER_EMAIL")
        or _w.current_user.me().user_name
    )
    return email.strip().lower()


def _normalise_email(value: str | None) -> str:
    return (value or "").strip().lower()


def _iso_date(value: str | None):
    return date.fromisoformat(value) if value else None


@app.errorhandler(ValueError)
def handle_value_error(error: ValueError):
    return jsonify({"error": str(error)}), 400


@app.errorhandler(Exception)
def handle_exception(error):
    """Return safe errors to the browser while keeping details in server logs."""
    if isinstance(error, HTTPException):
        return jsonify({"error": error.description}), error.code

    logger.exception("Unhandled dashboard request error")
    return (
        jsonify(
            {
                "error": (
                    "The job service is temporarily unavailable. "
                    "Please refresh or try again later."
                )
            }
        ),
        500,
    )


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok"})


@app.get("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------------------------
# Users and profiles
# ---------------------------------------------------------------------------

@app.post("/api/users")
def create_user():
    body = _json_body()
    email = _normalise_email(body.get("email"))
    display_name = (body.get("display_name") or "").strip()

    if not email:
        return jsonify({"error": "Email is required."}), 400
    if not display_name:
        return jsonify({"error": "Full name is required."}), 400

    user = UserRepository.create(email, display_name)
    if user is None:
        return (
            jsonify(
                {
                    "error": (
                        "An account already exists for this email. "
                        "Use Returning User to sign in."
                    )
                }
            ),
            409,
        )
    return jsonify(user), 201


@app.post("/api/session")
def create_session():
    body = _json_body()
    email = _normalise_email(body.get("email")) or _current_email()
    user = UserRepository.get_by_email(email)
    if user is None:
        return (
            jsonify(
                {
                    "error": (
                        "No account was found for this email. "
                        "Create a new account first."
                    )
                }
            ),
            404,
        )
    return jsonify(user)


@app.get("/api/profile/<user_id>")
def get_profile(user_id: str):
    return jsonify(UserRepository.get_profile(user_id) or {})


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
        salary_min=(
            int(body["salary_min"])
            if body.get("salary_min") not in (None, "")
            else None
        ),
        salary_currency=body.get("salary_currency", "GBP"),
        years_experience=(
            float(body["years_experience"])
            if body.get("years_experience") not in (None, "")
            else None
        ),
        resume_text=body.get("resume_text", ""),
        skills=body.get("skills", ""),
    )
    return jsonify(result)


# ---------------------------------------------------------------------------
# Profile-aware job search
# ---------------------------------------------------------------------------

@app.post("/api/jobs/search")
def search_jobs():
    body = _json_body()
    return jsonify(
        JobService.search_jobs(
            body.get("user_id", ""),
            body.get("query", ""),
            location=body.get("location") or None,
            remote_only=bool(body.get("remote_only", False)),
            top_k=int(body.get("top_k", 10)),
        )
    )


@app.get("/api/jobs/<job_id>/explain")
def explain_job(job_id: str):
    return jsonify(JobService.explain_match(request.args.get("user_id", ""), job_id))


# ---------------------------------------------------------------------------
# Saved jobs: shortlist/bookmark state, separate from the application pipeline
# ---------------------------------------------------------------------------

@app.get("/api/saved-jobs")
def list_saved_jobs():
    user_id = request.args.get("user_id", "")
    status = request.args.get("status", "active")
    rows = SavedJobService.list(user_id, status)
    return jsonify({"count": len(rows), "saved_jobs": rows})


@app.post("/api/saved-jobs")
def save_job():
    body = _json_body()
    return jsonify(
        SavedJobService.save(body.get("user_id", ""), body.get("job_id", ""))
    ), 201


@app.delete("/api/saved-jobs/<job_id>")
def archive_saved_job(job_id: str):
    body = _json_body()
    return jsonify(SavedJobService.archive(body.get("user_id", ""), job_id))


# ---------------------------------------------------------------------------
# Applications and interview notes
# ---------------------------------------------------------------------------

@app.get("/api/applications")
def list_applications():
    rows = ApplicationRepository.list_pipeline(request.args.get("user_id", ""))
    return jsonify({"count": len(rows), "applications": rows})


@app.post("/api/applications")
def track_application():
    body = _json_body()
    stage = body.get("stage", "applied")
    if stage in {"rejected", "withdrawn"} and not body.get("confirmed"):
        return (
            jsonify(
                {
                    "confirmation_required": True,
                    "message": f"Confirm moving this application to {stage}.",
                }
            ),
            409,
        )

    result = ApplicationService.track_job(
        body.get("user_id", ""),
        body.get("job_id", ""),
        stage,
        _iso_date(body.get("follow_up_date")),
        body.get("notes"),
    )
    return jsonify(result), 201


@app.patch("/api/applications/<application_id>")
def update_application(application_id: str):
    body = _json_body()
    stage = body.get("stage", "saved")
    if stage in {"rejected", "withdrawn"} and not body.get("confirmed"):
        return (
            jsonify(
                {
                    "confirmation_required": True,
                    "message": f"Confirm moving this application to {stage}.",
                }
            ),
            409,
        )

    return jsonify(
        ApplicationService.update_details(
            body.get("user_id", ""),
            application_id,
            stage=stage,
            follow_up_date=_iso_date(body.get("follow_up_date")),
            notes=body.get("notes", ""),
        )
    )


@app.get("/api/applications/stale")
def stale_applications():
    days = max(3, min(int(request.args.get("days", 14)), 90))
    rows = ApplicationRepository.stale(request.args.get("user_id", ""), days)
    return jsonify(
        {"count": len(rows), "threshold_days": days, "applications": rows}
    )


@app.get("/api/applications/<application_id>/interview-notes")
def list_interview_notes(application_id: str):
    user_id = request.args.get("user_id", "")
    rows = ApplicationRepository.list_interview_notes(user_id, application_id)
    return jsonify({"count": len(rows), "interview_notes": rows})


@app.post("/api/applications/<application_id>/interview-notes")
def add_interview_note(application_id: str):
    body = _json_body()
    note_text = (body.get("note_text") or "").strip()
    if not note_text:
        raise ValueError("Interview note text is required.")

    return jsonify(
        ApplicationRepository.add_interview_note(
            body.get("user_id", ""),
            application_id,
            note_text,
            _iso_date(body.get("interview_date")),
            _iso_date(body.get("follow_up_date")),
        )
    ), 201


# ---------------------------------------------------------------------------
# Networking contacts
# ---------------------------------------------------------------------------

@app.get("/api/contacts")
def list_contacts():
    rows = ContactService.list(request.args.get("user_id", ""))
    return jsonify({"count": len(rows), "contacts": rows})


@app.post("/api/contacts")
def create_contact():
    body = _json_body()
    return jsonify(
        ContactService.save(
            body.get("user_id", ""),
            name=body.get("name", ""),
            company=body.get("company", ""),
            role=body.get("role", ""),
            email=body.get("email", ""),
            linkedin_url=body.get("linkedin_url", ""),
            notes=body.get("notes", ""),
        )
    ), 201


@app.patch("/api/contacts/<contact_id>")
def update_contact(contact_id: str):
    body = _json_body()
    return jsonify(
        ContactService.save(
            body.get("user_id", ""),
            contact_id=contact_id,
            name=body.get("name", ""),
            company=body.get("company", ""),
            role=body.get("role", ""),
            email=body.get("email", ""),
            linkedin_url=body.get("linkedin_url", ""),
            notes=body.get("notes", ""),
        )
    )


@app.delete("/api/contacts/<contact_id>")
def delete_contact(contact_id: str):
    body = _json_body()
    ContactService.delete(body.get("user_id", ""), contact_id)
    return jsonify({"deleted": True, "contact_id": contact_id})


# ---------------------------------------------------------------------------
# Application materials
# ---------------------------------------------------------------------------

@app.get("/api/materials")
def list_materials():
    user_id = request.args.get("user_id", "")
    job_id = request.args.get("job_id") or None
    rows = MaterialService.list(user_id, job_id)
    return jsonify({"count": len(rows), "materials": rows})


@app.post("/api/materials")
def create_material():
    body = _json_body()
    return jsonify(
        MaterialService.create(
            body.get("user_id", ""),
            body.get("job_id", ""),
            body.get("material_type", "other"),
            body.get("content", ""),
        )
    ), 201


@app.delete("/api/materials/<material_id>")
def delete_material(material_id: str):
    body = _json_body()
    MaterialService.delete(body.get("user_id", ""), material_id)
    return jsonify({"deleted": True, "material_id": material_id})


if __name__ == "__main__":
    port = int(os.getenv("DATABRICKS_APP_PORT", os.getenv("PORT", "8000")))
    app.run(host="0.0.0.0", port=port)
