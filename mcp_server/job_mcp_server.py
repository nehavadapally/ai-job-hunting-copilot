from __future__ import annotations

import os
import time
import uuid
from functools import wraps
from typing import Any, Callable

from fastmcp import FastMCP

import job_broker
from repositories import TraceRepository

mcp = FastMCP("ai-job-hunting-copilot")


def traced(tool_name: str):
    """Log every tool outcome to Lakebase without exposing stack traces to users."""

    def decorator(func: Callable[..., dict[str, Any]]):
        @wraps(func)
        def wrapper(*args, **kwargs):
            started = time.perf_counter()
            session_id = str(kwargs.pop("session_id", "") or uuid.uuid4())

            email = kwargs.get("email")
            user_id = None

            # Resolve the internal user ID for observability.
            # The MCP-facing tools use email, but Lakebase traces still use user_id.
            if email:
                try:
                    user_id = job_broker.resolve_user_id(email)
                except Exception:
                    user_id = None

            # Do not store the user's email in trace parameters.
            parameters = {
                k: str(v)
                for k, v in kwargs.items()
                if k not in {"email", "user_id"}
            }

            try:
                result = func(*args, **kwargs)
                status = "success"

                return {
                    "status": status,
                    "tool": tool_name,
                    "data": result,
                }

            except ValueError as exc:
                status = "error"
                result = {
                    "message": str(exc),
                }

                return {
                    "status": status,
                    "tool": tool_name,
                    "message": str(exc),
                }

            except KeyError as exc:
                status = "error"
                result = {
                    "message": str(exc),
                }

                return {
                    "status": status,
                    "tool": tool_name,
                    "message": str(exc),
                }

            except Exception:
                status = "error"
                result = {
                    "message": (
                        "The job service is temporarily unavailable. "
                        "Please refresh or try again later."
                    )
                }

                return {
                    "status": status,
                    "tool": tool_name,
                    **result,
                }

            finally:
                try:
                    TraceRepository.write(
                        session_id=session_id,
                        user_id=str(user_id) if user_id else None,
                        tool_name=tool_name,
                        status=status,
                        parameters=parameters,
                        result=result,
                        duration_ms=int(
                            (time.perf_counter() - started) * 1000
                        ),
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
    """Search and rank job postings using the user's profile.

    Args:
        email: Email address associated with the user's workspace.
        query: Natural-language description of the desired role and exclusions.
        location: Optional location text filter.
        remote_only: Restrict results to remote roles.
        top_k: Number of results, clamped between 1 and 25.
        session_id: Optional agent session ID used for observability.

    Returns:
        Ranked job postings with semantic/profile scores and source URLs.
    """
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
    """Return grounded evidence for explaining why a job is or is not a match.

    Args:
        email: Email address associated with the user's workspace.
        job_id: UUID of the job posting.
        session_id: Optional agent session ID used for observability.

    Returns:
        Job facts, profile preferences, matched skills and potential gaps.
    """
    return job_broker.explain_job_match(email, job_id)


@mcp.tool()
@traced("save_job")
def save_job(
    email: str,
    job_id: str,
    follow_up_date: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """Save a job to the user's tracked application pipeline.

    This records the job at the `saved` stage. It does not submit an
    application to the employer.

    Args:
        email: Email address associated with the user's workspace.
        job_id: UUID of the job posting.
        follow_up_date: Optional ISO date (YYYY-MM-DD).
        session_id: Optional agent session ID used for observability.

    Returns:
        The created or updated application record.
    """
    return job_broker.save_job(
        email,
        job_id,
        follow_up_date,
    )


@mcp.tool()
@traced("update_application_stage")
def update_application_stage(
    email: str,
    job_id: str,
    stage: str,
    confirmed: bool = False,
    session_id: str = "",
) -> dict[str, Any]:
    """Move a tracked job to a new application stage.

    Args:
        email: Email address associated with the user's workspace.
        job_id: UUID of the job posting.
        stage: New pipeline stage.
        confirmed: Required for rejected or withdrawn stages.
        session_id: Optional agent session ID used for observability.

    Returns:
        The updated application record or a confirmation requirement.
    """

    if stage in {"rejected", "withdrawn"} and not confirmed:
        return {
            "confirmation_required": True,
            "message": (
                f"Ask the user to confirm moving this application "
                f"to {stage}."
            ),
        }

    return job_broker.update_application_stage(
        email,
        job_id,
        stage,
    )


@mcp.tool()
@traced("get_application_pipeline")
def get_application_pipeline(
    email: str,
    session_id: str = "",
) -> dict[str, Any]:
    """List all tracked applications and their current stages.

    Args:
        email: Email address associated with the user's workspace.
        session_id: Optional agent session ID used for observability.

    Returns:
        Applications ordered by most recent activity.
    """
    return job_broker.get_application_pipeline(email)


@mcp.tool()
@traced("get_stale_applications")
def get_stale_applications(
    email: str,
    days: int = 14,
    session_id: str = "",
) -> dict[str, Any]:
    """Find applications with no recent activity.

    Args:
        email: Email address associated with the user's workspace.
        days: Inactivity threshold, clamped between 3 and 90 days.
        session_id: Optional agent session ID used for observability.

    Returns:
        Applications older than the threshold with stale-day information.
    """
    return job_broker.get_stale_applications(
        email,
        days,
    )


@mcp.tool()
@traced("add_interview_note")
def add_interview_note(
    application_id: str,
    note_text: str,
    interview_date: str = "",
    follow_up_date: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """Add interview notes and an optional follow-up date.

    Args:
        application_id: UUID of an existing application record.
        note_text: Factual notes supplied by the user.
        interview_date: Optional ISO date (YYYY-MM-DD).
        follow_up_date: Optional ISO date (YYYY-MM-DD).
        session_id: Optional agent session ID used for observability.

    Returns:
        The newly stored interview note.
    """
    return job_broker.add_interview_note(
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
    """Read the user's profile and job-search preferences.

    Args:
        email: Email address associated with the user's workspace.
        session_id: Optional agent session ID used for observability.

    Returns:
        The stored profile.
    """
    return job_broker.get_user_profile(email)


@mcp.tool()
@traced("store_application_material")
def store_application_material(
    email: str,
    job_id: str,
    material_type: str,
    content: str,
    user_approved: bool = False,
    session_id: str = "",
) -> dict[str, Any]:
    """Store an approved application-related draft.

    Generate the draft in the conversation first. Call this write tool
    only after the user has reviewed the text and explicitly asked to save it.

    Args:
        email: Email address associated with the user's workspace.
        job_id: UUID of the related job posting.
        material_type: cover_letter, resume_bullet, follow_up_email, or other.
        content: Exact user-approved text to store.
        user_approved: Must be true after explicit user approval.
        session_id: Optional agent session ID used for observability.

    Returns:
        The stored application-material record.
    """

    if not user_approved:
        return {
            "confirmation_required": True,
            "message": (
                "Show the draft to the user and ask whether "
                "it should be saved."
            ),
        }

    return job_broker.store_application_material(
        email,
        job_id,
        material_type,
        content,
    )


def main() -> None:
    """Start the MCP server using Databricks Apps' assigned port."""

    port = int(
        os.getenv(
            "DATABRICKS_APP_PORT",
            os.getenv("PORT", "8000"),
        )
    )

    print(
        f"Starting AI Job Hunting Copilot MCP server "
        f"on 0.0.0.0:{port}"
    )

    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=port,
    )


if __name__ == "__main__":
    main()