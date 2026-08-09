"""Business adapter used by the MCP tools.

The MCP entrypoint stays thin. Database queries, profile-aware retrieval and
user-owned writes live here. Every user-specific operation resolves an email to
an internal user ID before accessing Lakebase.
"""
from __future__ import annotations

from datetime import date
import re
from typing import Any

from repositories import ApplicationRepository, UserRepository
from services import (
    ApplicationService,
    ContactService,
    JobService,
    MaterialService,
    SavedJobService,
)


_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MARKDOWN_EMAIL_PATTERN = re.compile(
    r"^\[([^\]]+)\]\(mailto:([^\)]+)\)$",
    re.IGNORECASE,
)


def _normalise_email(email: str) -> str:
    """Return a plain email address from safe, common display formats."""
    value = str(email or "").strip()
    match = _MARKDOWN_EMAIL_PATTERN.fullmatch(value)
    if match:
        # Prefer the mailto destination and require it to match the label.
        label = match.group(1).strip().lower()
        target = match.group(2).strip().lower()
        if label != target:
            raise ValueError("The workspace email format is invalid.")
        value = target

    if value.lower().startswith("mailto:"):
        value = value[7:].strip()

    value = value.strip("<> ").lower()
    if not _EMAIL_PATTERN.fullmatch(value):
        raise ValueError(
            "Please provide the workspace email as plain text, for example "
            "user@example.com."
        )
    return value


def resolve_user_id(email: str) -> str:
    """Resolve a workspace email address to the internal user ID."""
    clean_email = _normalise_email(email)

    user = UserRepository.get_by_email(clean_email)
    if not user:
        raise ValueError(
            "No workspace was found for this email address. "
            "Please check the email address associated with your workspace."
        )
    return str(user["user_id"])


def search_jobs(
    email: str,
    query: str,
    *,
    location: str = "",
    remote_only: bool = False,
    top_k: int = 8,
) -> dict[str, Any]:
    user_id = resolve_user_id(email)
    return JobService.search_jobs(
        user_id,
        query,
        location=location or None,
        remote_only=remote_only,
        top_k=top_k,
    )


def explain_job_match(email: str, job_id: str) -> dict[str, Any]:
    return JobService.explain_match(resolve_user_id(email), job_id)


# ---------------------------------------------------------------------------
# Saved jobs are bookmarks; applications are a separate workflow.
# ---------------------------------------------------------------------------

def save_job(email: str, job_id: str) -> dict[str, Any]:
    return SavedJobService.save(resolve_user_id(email), job_id)


def get_saved_jobs(email: str, status: str = "active") -> dict[str, Any]:
    rows = SavedJobService.list(resolve_user_id(email), status)
    return {"count": len(rows), "saved_jobs": rows, "status": status}


def archive_saved_job(email: str, job_id: str) -> dict[str, Any]:
    return SavedJobService.archive(resolve_user_id(email), job_id)


def start_application(
    email: str,
    job_id: str,
    follow_up_date: str = "",
    notes: str = "",
) -> dict[str, Any]:
    parsed = date.fromisoformat(follow_up_date) if follow_up_date else None
    return ApplicationService.track_job(
        resolve_user_id(email),
        job_id,
        "applied",
        parsed,
        notes,
    )


def update_application_stage(
    email: str,
    job_id: str,
    stage: str,
) -> dict[str, Any]:
    return ApplicationService.track_job(resolve_user_id(email), job_id, stage)


def update_application_details(
    email: str,
    application_id: str,
    stage: str,
    follow_up_date: str = "",
    notes: str = "",
) -> dict[str, Any]:
    parsed = date.fromisoformat(follow_up_date) if follow_up_date else None
    return ApplicationService.update_details(
        resolve_user_id(email),
        application_id,
        stage=stage,
        follow_up_date=parsed,
        notes=notes,
    )


def get_application_pipeline(email: str) -> dict[str, Any]:
    rows = ApplicationRepository.list_pipeline(resolve_user_id(email))
    return {"count": len(rows), "applications": rows}


def get_stale_applications(email: str, days: int = 14) -> dict[str, Any]:
    threshold = max(3, min(int(days), 90))
    rows = ApplicationRepository.stale(resolve_user_id(email), threshold)
    return {
        "count": len(rows),
        "threshold_days": threshold,
        "applications": rows,
    }


# ---------------------------------------------------------------------------
# Interview notes
# ---------------------------------------------------------------------------

def get_interview_notes(email: str, application_id: str) -> dict[str, Any]:
    rows = ApplicationRepository.list_interview_notes(
        resolve_user_id(email), application_id
    )
    return {
        "count": len(rows),
        "application_id": application_id,
        "interview_notes": rows,
    }


def add_interview_note(
    email: str,
    application_id: str,
    note_text: str,
    interview_date: str = "",
    follow_up_date: str = "",
) -> dict[str, Any]:
    if not note_text.strip():
        raise ValueError("Interview note text cannot be empty.")
    return ApplicationRepository.add_interview_note(
        resolve_user_id(email),
        application_id,
        note_text.strip(),
        date.fromisoformat(interview_date) if interview_date else None,
        date.fromisoformat(follow_up_date) if follow_up_date else None,
    )


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

def get_user_profile(email: str) -> dict[str, Any]:
    profile = UserRepository.get_profile(resolve_user_id(email))
    if not profile:
        raise ValueError("Profile not found for this workspace.")
    return {
        "headline": profile["headline"],
        "summary": profile["summary"],
        "target_roles": profile["target_roles"],
        "preferred_locations": profile["preferred_locations"],
        "remote_preference": profile["remote_preference"],
        "salary_min": profile["salary_min"],
        "salary_currency": profile["salary_currency"],
        "years_experience": profile["years_experience"],
        "resume_text": profile["resume_text"],
        "skills": profile["skills"],
    }


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------

def get_contacts(email: str) -> dict[str, Any]:
    rows = ContactService.list(resolve_user_id(email))
    return {"count": len(rows), "contacts": rows}


def save_contact(
    email: str,
    name: str,
    company: str = "",
    role: str = "",
    contact_email: str = "",
    linkedin_url: str = "",
    notes: str = "",
    contact_id: str = "",
) -> dict[str, Any]:
    return ContactService.save(
        resolve_user_id(email),
        contact_id=contact_id or None,
        name=name,
        company=company,
        role=role,
        email=contact_email,
        linkedin_url=linkedin_url,
        notes=notes,
    )


def delete_contact(email: str, contact_id: str) -> dict[str, Any]:
    ContactService.delete(resolve_user_id(email), contact_id)
    return {"deleted": True, "contact_id": contact_id}


# ---------------------------------------------------------------------------
# Application materials
# ---------------------------------------------------------------------------

def get_application_materials(
    email: str,
    job_id: str = "",
) -> dict[str, Any]:
    rows = MaterialService.list(resolve_user_id(email), job_id or None)
    return {"count": len(rows), "materials": rows}


def store_application_material(
    email: str,
    job_id: str,
    material_type: str,
    content: str,
) -> dict[str, Any]:
    allowed_types = {
        "cover_letter",
        "resume_bullet",
        "follow_up_email",
        "other",
    }
    clean_type = str(material_type or "").strip()
    if clean_type not in allowed_types:
        raise ValueError(
            "material_type must be cover_letter, resume_bullet, "
            "follow_up_email, or other."
        )

    return MaterialService.create(
        resolve_user_id(email),
        job_id,
        clean_type,
        content,
    )


def delete_application_material(
    email: str,
    material_id: str,
) -> dict[str, Any]:
    MaterialService.delete(resolve_user_id(email), material_id)
    return {"deleted": True, "material_id": material_id}
