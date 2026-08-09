from __future__ import annotations

import re
from datetime import date
from typing import Any
from uuid import UUID

from embeddings import embed_text, vector_literal
from repositories import ApplicationRepository, JobRepository, UserRepository


def _csv_list(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in value.split(",") if item.strip()]


class ProfileService:
    @staticmethod
    def save_profile(
        user_id: UUID | str,
        *,
        headline: str,
        summary: str,
        target_roles: str | list[str],
        preferred_locations: str | list[str],
        remote_preference: str,
        salary_min: int | None,
        salary_currency: str,
        years_experience: float | None,
        resume_text: str,
        skills: str | list[str],
    ) -> dict[str, Any]:
        if remote_preference not in {"remote", "hybrid", "onsite", "any"}:
            raise ValueError("remote_preference must be remote, hybrid, onsite, or any")

        skill_names = _csv_list(skills)
        target_role_list = _csv_list(target_roles)
        location_list = _csv_list(preferred_locations)
        profile_text = "\n".join(
            part for part in [headline, summary, ", ".join(target_role_list), resume_text, ", ".join(skill_names)] if part
        )
        if not profile_text.strip():
            raise ValueError("Add at least a headline, summary, resume, target role, or skill.")

        return UserRepository.upsert_profile(
            user_id,
            headline=headline.strip(),
            summary=summary.strip(),
            target_roles=target_role_list,
            preferred_locations=location_list,
            remote_preference=remote_preference,
            salary_min=salary_min,
            salary_currency=salary_currency.upper().strip() or "GBP",
            years_experience=years_experience,
            resume_text=resume_text.strip(),
            embedding_literal=vector_literal(embed_text(profile_text)),
            skill_names=skill_names,
        )


class JobService:
    @staticmethod
    def search_jobs(
        user_id: UUID | str,
        query: str,
        *,
        location: str | None = None,
        remote_only: bool = False,
        top_k: int = 10,
    ) -> list[dict[str, Any]]:
        if not query or not query.strip():
            raise ValueError("A search query is required.")
        if not UserRepository.get_profile(user_id):
            raise ValueError("Create a profile before searching for jobs.")
        top_k = max(1, min(int(top_k), 25))
        return JobRepository.search(
            user_id,
            vector_literal(embed_text(query)),
            location=location.strip() if location else None,
            remote_only=remote_only,
            top_k=top_k,
        )

    @staticmethod
    def explain_match(user_id: UUID | str, job_id: UUID | str) -> dict[str, Any]:
        profile = UserRepository.get_profile(user_id)
        job = JobRepository.get(job_id)
        if not profile:
            raise ValueError("Profile not found.")
        if not job:
            raise ValueError("Job posting not found.")

        profile_skills = {s.lower() for s in profile.get("skills", [])}
        job_text = " ".join(
            str(job.get(field) or "")
            for field in ("title", "description", "requirements", "tags")
        ).lower()
        matched = sorted(skill for skill in profile_skills if re.search(rf"\b{re.escape(skill)}\b", job_text))
        missing = sorted(profile_skills - set(matched))
        return {
            "job": {
                "job_id": str(job["job_id"]),
                "title": job["title"],
                "company": job["company"],
                "location": job["location"],
                "country_code": job.get("country_code"),
                "category": job.get("category"),
                "is_remote": job["is_remote"],
                "salary_min": job["salary_min"],
                "salary_max": job["salary_max"],
                "url": job["url"],
                "description": job["description"],
                "requirements": job["requirements"],
            },
            "profile": {
                "headline": profile["headline"],
                "target_roles": profile["target_roles"],
                "preferred_locations": profile["preferred_locations"],
                "remote_preference": profile["remote_preference"],
                "salary_min": profile["salary_min"],
            },
            "matched_skills": matched,
            "profile_skills_not_explicitly_found": missing,
            "instruction": (
                "Use this evidence to explain strengths, gaps, and uncertainty. "
                "Do not claim a skill requirement unless it appears in the posting."
            ),
        }


class ApplicationService:
    @staticmethod
    def track_job(
        user_id: UUID | str,
        job_id: UUID | str,
        stage: str = "saved",
        follow_up_date: date | None = None,
    ) -> dict[str, Any]:
        if not JobRepository.get(job_id):
            raise ValueError("Job posting not found.")
        return ApplicationRepository.save_or_update_stage(
            user_id, job_id, stage, follow_up_date
        )
