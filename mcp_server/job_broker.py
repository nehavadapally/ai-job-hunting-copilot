"""Business adapter used by the MCP tools.

The MCP entrypoint stays thin. Database queries, profile-aware retrieval and
write actions live here, matching the broker/adapter split used in Day 3.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from repositories import ApplicationRepository, UserRepository
from services import ApplicationService, JobService


def resolve_user_id(email: str) -> str:
    """Resolve a workspace email address to the internal user ID."""

    if not email or not email.strip():
        raise ValueError(
            "Please provide the email address associated with your workspace."
        )

    user = UserRepository.get_by_email(email)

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

    rows = JobService.search_jobs(
        user_id,
        query,
        location=location or None,
        remote_only=remote_only,
        top_k=top_k,
    )

    return {
        "count": len(rows),
        "jobs": rows,
    }


def explain_job_match(
    email: str,
    job_id: str,
) -> dict[str, Any]:
    user_id = resolve_user_id(email)

    return JobService.explain_match(
        user_id,
        job_id,
    )


def save_job(
    email: str,
    job_id: str,
    follow_up_date: str = "",
) -> dict[str, Any]:
    user_id = resolve_user_id(email)

    parsed = (
        date.fromisoformat(follow_up_date)
        if follow_up_date
        else None
    )

    return ApplicationService.track_job(
        user_id,
        job_id,
        "saved",
        parsed,
    )


def update_application_stage(
    email: str,
    job_id: str,
    stage: str,
) -> dict[str, Any]:
    user_id = resolve_user_id(email)

    return ApplicationService.track_job(
        user_id,
        job_id,
        stage,
    )


def get_application_pipeline(
    email: str,
) -> dict[str, Any]:
    user_id = resolve_user_id(email)

    rows = ApplicationRepository.list_pipeline(
        user_id
    )

    return {
        "count": len(rows),
        "applications": rows,
    }


def get_stale_applications(
    email: str,
    days: int = 14,
) -> dict[str, Any]:
    user_id = resolve_user_id(email)

    days = max(
        3,
        min(int(days), 90),
    )

    rows = ApplicationRepository.stale(
        user_id,
        days,
    )

    return {
        "count": len(rows),
        "threshold_days": days,
        "applications": rows,
    }


def add_interview_note(
    application_id: str,
    note_text: str,
    interview_date: str = "",
    follow_up_date: str = "",
) -> dict[str, Any]:
    if not note_text.strip():
        raise ValueError(
            "Interview note text cannot be empty."
        )

    return ApplicationRepository.add_interview_note(
        application_id,
        note_text.strip(),
        date.fromisoformat(interview_date)
        if interview_date
        else None,
        date.fromisoformat(follow_up_date)
        if follow_up_date
        else None,
    )


def get_user_profile(
    email: str,
) -> dict[str, Any]:
    user_id = resolve_user_id(email)

    profile = UserRepository.get_profile(
        user_id
    )

    if not profile:
        raise ValueError(
            "Profile not found for this workspace."
        )

    return {
        "user_id": str(profile["user_id"]),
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


def store_application_material(
    email: str,
    job_id: str,
    material_type: str,
    content: str,
) -> dict[str, Any]:
    user_id = resolve_user_id(email)

    if material_type not in {
        "cover_letter",
        "resume_bullet",
        "follow_up_email",
        "other",
    }:
        raise ValueError(
            "Invalid material_type."
        )

    if not content.strip():
        raise ValueError(
            "Application material cannot be empty."
        )

    return ApplicationRepository.save_material(
        user_id,
        job_id,
        material_type,
        content.strip(),
    )