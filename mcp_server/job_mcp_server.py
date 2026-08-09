"""FastMCP server for the AI Job Hunting Copilot."""
from __future__ import annotations

import os
import time
import uuid
from functools import wraps
from typing import Any, Callable, Literal

from fastmcp import FastMCP

import job_broker
from repositories import TraceRepository

mcp = FastMCP("ai-job-hunting-copilot")

_SENSITIVE_TRACE_KEYS = {
    "email",
    "user_id",
    "contact_email",
    "linkedin_url",
    "content",
    "note_text",
    "notes",
    "resume_text",
}


def _redact(value: Any, key: str = "") -> Any:
    """Redact personal free text before writing operational agent traces."""
    if key in _SENSITIVE_TRACE_KEYS:
        if value in (None, ""):
            return value
        return {"redacted": True, "length": len(str(value))}
    if isinstance(value, dict):
        return {str(k): _redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    if isinstance(value, str) and len(value) > 500:
        return {"truncated": True, "length": len(value), "preview": value[:500]}
    return value


def traced(tool_name: str):
    """Log tool outcomes without exposing errors or personal text."""

    def decorator(func: Callable[..., dict[str, Any]]):
        @wraps(func)
        def wrapper(*args, **kwargs):
            started = time.perf_counter()
            session_id = str(kwargs.pop("session_id", "") or uuid.uuid4())
            email = kwargs.get("email")
            user_id = None
            status = "error"
            trace_result: dict[str, Any] = {"message": "Tool did not complete."}

            if email:
                try:
                    user_id = job_broker.resolve_user_id(email)
                except Exception:
                    user_id = None

            trace_parameters = _redact(kwargs)

            try:
                result = func(*args, **kwargs)
                status = "success"
                trace_result = _redact(result)
                return {"status": status, "tool": tool_name, "data": result}
            except (ValueError, KeyError) as exc:
                trace_result = {"message": str(exc)}
                return {
                    "status": "error",
                    "tool": tool_name,
                    "message": str(exc),
                }
            except Exception:
                trace_result = {
                    "message": (
                        "The job service is temporarily unavailable. "
                        "Please refresh or try again later."
                    )
                }
                return {"status": "error", "tool": tool_name, **trace_result}
            finally:
                try:
                    TraceRepository.write(
                        session_id=session_id,
                        user_id=str(user_id) if user_id else None,
                        tool_name=tool_name,
                        status=status,
                        parameters=trace_parameters,
                        result=trace_result,
                        duration_ms=int((time.perf_counter() - started) * 1000),
                    )
                except Exception:
                    pass

        return wrapper

    return decorator


@mcp.tool()
@traced("search_jobs")
def search_jobs(
    email: str,
    query: str,
    location: str = "",
    remote_only: bool = False,
    top_k: int = 8,
    session_id: str = "",
) -> dict[str, Any]:
    """Search jobs, apply defensible profile filters, and rank eligible results."""
    return job_broker.search_jobs(
        email,
        query,
        location=location,
        remote_only=remote_only,
        top_k=top_k,
    )


@mcp.tool()
@traced("explain_job_match")
def explain_job_match(
    email: str,
    job_id: str,
    session_id: str = "",
) -> dict[str, Any]:
    """Compare one job with the saved profile using explicit evidence."""
    return job_broker.explain_job_match(email, job_id)


@mcp.tool()
@traced("save_job")
def save_job(
    email: str,
    job_id: str,
    session_id: str = "",
) -> dict[str, Any]:
    """Bookmark a job in saved_jobs without claiming an application was made."""
    return job_broker.save_job(email, job_id)


@mcp.tool()
@traced("get_saved_jobs")
def get_saved_jobs(
    email: str,
    status: str = "active",
    session_id: str = "",
) -> dict[str, Any]:
    """List active, archived, or all saved-job bookmarks."""
    return job_broker.get_saved_jobs(email, status)


@mcp.tool()
@traced("archive_saved_job")
def archive_saved_job(
    email: str,
    job_id: str,
    confirmed: bool = False,
    session_id: str = "",
) -> dict[str, Any]:
    """Archive a saved-job bookmark after user confirmation."""
    if not confirmed:
        return {
            "confirmation_required": True,
            "message": "Ask the user to confirm archiving this saved job.",
        }
    return job_broker.archive_saved_job(email, job_id)


@mcp.tool()
@traced("start_application")
def start_application(
    email: str,
    job_id: str,
    follow_up_date: str = "",
    notes: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """Record that the user started an application; this does not submit it."""
    return job_broker.start_application(email, job_id, follow_up_date, notes)


@mcp.tool()
@traced("update_application_stage")
def update_application_stage(
    email: str,
    job_id: str,
    stage: str,
    confirmed: bool = False,
    session_id: str = "",
) -> dict[str, Any]:
    """Update a tracked job's pipeline stage."""
    if stage in {"rejected", "withdrawn"} and not confirmed:
        return {
            "confirmation_required": True,
            "message": f"Ask the user to confirm moving the application to {stage}.",
        }
    return job_broker.update_application_stage(email, job_id, stage)


@mcp.tool()
@traced("update_application_details")
def update_application_details(
    email: str,
    application_id: str,
    stage: str,
    follow_up_date: str = "",
    notes: str = "",
    confirmed: bool = False,
    session_id: str = "",
) -> dict[str, Any]:
    """Update stage, follow-up date, and general notes for one application."""
    if stage in {"rejected", "withdrawn"} and not confirmed:
        return {
            "confirmation_required": True,
            "message": f"Ask the user to confirm moving the application to {stage}.",
        }
    return job_broker.update_application_details(
        email, application_id, stage, follow_up_date, notes
    )


@mcp.tool()
@traced("get_application_pipeline")
def get_application_pipeline(
    email: str,
    session_id: str = "",
) -> dict[str, Any]:
    """List the user's tracked applications and current stages."""
    return job_broker.get_application_pipeline(email)


@mcp.tool()
@traced("get_stale_applications")
def get_stale_applications(
    email: str,
    days: int = 14,
    session_id: str = "",
) -> dict[str, Any]:
    """Find active applications with no recent activity."""
    return job_broker.get_stale_applications(email, days)


@mcp.tool()
@traced("get_interview_notes")
def get_interview_notes(
    email: str,
    application_id: str,
    session_id: str = "",
) -> dict[str, Any]:
    """List interview notes for a user-owned application."""
    return job_broker.get_interview_notes(email, application_id)


@mcp.tool()
@traced("add_interview_note")
def add_interview_note(
    email: str,
    application_id: str,
    note_text: str,
    interview_date: str = "",
    follow_up_date: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """Store factual interview notes supplied by the user."""
    return job_broker.add_interview_note(
        email,
        application_id,
        note_text,
        interview_date,
        follow_up_date,
    )


@mcp.tool()
@traced("get_user_profile")
def get_user_profile(
    email: str,
    session_id: str = "",
) -> dict[str, Any]:
    """Read the user's stored profile and job-search preferences."""
    return job_broker.get_user_profile(email)


@mcp.tool()
@traced("get_contacts")
def get_contacts(
    email: str,
    session_id: str = "",
) -> dict[str, Any]:
    """List the user's networking contacts."""
    return job_broker.get_contacts(email)


@mcp.tool()
@traced("save_contact")
def save_contact(
    email: str,
    name: str,
    company: str = "",
    role: str = "",
    contact_email: str = "",
    linkedin_url: str = "",
    notes: str = "",
    contact_id: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """Create a contact or update one when contact_id is supplied."""
    return job_broker.save_contact(
        email,
        name,
        company,
        role,
        contact_email,
        linkedin_url,
        notes,
        contact_id,
    )


@mcp.tool()
@traced("delete_contact")
def delete_contact(
    email: str,
    contact_id: str,
    confirmed: bool = False,
    session_id: str = "",
) -> dict[str, Any]:
    """Delete a networking contact after user confirmation."""
    if not confirmed:
        return {
            "confirmation_required": True,
            "message": "Ask the user to confirm deleting this contact.",
        }
    return job_broker.delete_contact(email, contact_id)


@mcp.tool()
@traced("get_application_materials")
def get_application_materials(
    email: str,
    job_id: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """List stored application materials, optionally for one job."""
    return job_broker.get_application_materials(email, job_id)


@mcp.tool()
@traced("store_application_material")
def store_application_material(
    email: str,
    job_id: str,
    material_type: Literal[
        "cover_letter",
        "resume_bullet",
        "follow_up_email",
        "other",
    ],
    content: str,
) -> dict[str, Any]:
    """Store exact application text after the user explicitly approves it.

    Keep this tool schema intentionally small for reliable function calling.

    Args:
        email: Raw workspace email only, for example user@example.com. Do not
            use Markdown, a mailto link, angle brackets, or display-name text.
        job_id: UUID of the related job posting.
        material_type: Exactly one of cover_letter, resume_bullet,
            follow_up_email, or other.
        content: Exact user-approved text as a plain string. Do not wrap it in
            a Markdown code block or add commentary.

    Returns:
        The stored application-material record.
    """
    return job_broker.store_application_material(
        email, job_id, material_type, content
    )


@mcp.tool()
@traced("delete_application_material")
def delete_application_material(
    email: str,
    material_id: str,
    confirmed: bool = False,
    session_id: str = "",
) -> dict[str, Any]:
    """Delete a stored application material after confirmation."""
    if not confirmed:
        return {
            "confirmation_required": True,
            "message": "Ask the user to confirm deleting this material.",
        }
    return job_broker.delete_application_material(email, material_id)


def main() -> None:
    port = int(os.getenv("DATABRICKS_APP_PORT", os.getenv("PORT", "8000")))
    print(f"Starting AI Job Hunting Copilot MCP server on 0.0.0.0:{port}")
    mcp.run(transport="http", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
