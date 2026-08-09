from __future__ import annotations

import re
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from embeddings import embed_text, embed_texts, vector_literal
from repositories import (
    ApplicationRepository,
    ContactRepository,
    JobRepository,
    MaterialRepository,
    SavedJobRepository,
    UserRepository,
)


ROLE_MATCH_THRESHOLD = 0.60
ROLE_PARTIAL_THRESHOLD = 0.42
ROLE_HARD_FILTER_THRESHOLD = 0.30


def _csv_list(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def _flatten_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return " ".join(_flatten_text(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return " ".join(_flatten_text(item) for item in value)
    return str(value)


def _as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalise_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _contains_phrase(text: str, phrase: str) -> bool:
    normalised_phrase = _normalise_text(phrase)
    if not normalised_phrase:
        return False
    pattern = r"\b" + r"\s+".join(
        re.escape(part) for part in normalised_phrase.split()
    ) + r"\b"
    return re.search(pattern, text) is not None


def _job_text(job: dict[str, Any]) -> str:
    return _normalise_text(
        " ".join(
            _flatten_text(job.get(field))
            for field in ("title", "description", "requirements", "tags", "category")
        )
    )


def _extract_required_years(job: dict[str, Any]) -> float | None:
    text = " ".join(
        _flatten_text(job.get(field))
        for field in ("description", "requirements")
    ).lower()

    values: list[float] = []
    range_patterns = [
        r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\s+(?:of\s+)?(?:relevant\s+|professional\s+|industry\s+)?experience",
    ]
    single_patterns = [
        r"(?:minimum\s+of\s+|at\s+least\s+)?(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:relevant\s+|professional\s+|industry\s+)?experience",
        r"experience.{0,25}?(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)",
    ]

    for pattern in range_patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            values.append(float(match.group(1)))
    for pattern in single_patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            values.append(float(match.group(1)))

    return min(values) if values else None


def _work_arrangement(job: dict[str, Any]) -> str:
    text = _normalise_text(
        " ".join(
            _flatten_text(job.get(field))
            for field in ("title", "location", "description", "tags")
        )
    )
    if "hybrid" in text:
        return "hybrid"
    if job.get("is_remote") is True or re.search(r"\b(remote|work from home|wfh)\b", text):
        return "remote"
    if re.search(r"\b(on site|onsite|office based|in office)\b", text):
        return "onsite"
    return "unknown"


def _location_matches(
    preferred_locations: list[str],
    job_location: str | None,
    arrangement: str,
) -> bool | None:
    if not preferred_locations:
        return None
    if arrangement == "remote" and any(
        "remote" in _normalise_text(location) for location in preferred_locations
    ):
        return True
    if not job_location:
        return None

    job_value = _normalise_text(job_location)
    for preferred in preferred_locations:
        preferred_value = _normalise_text(preferred)
        if not preferred_value:
            continue
        if preferred_value in job_value or job_value in preferred_value:
            return True
        preferred_tokens = set(preferred_value.split()) - {"remote", "uk", "us", "usa"}
        job_tokens = set(job_value.split()) - {"remote", "uk", "us", "usa"}
        if preferred_tokens and job_tokens and preferred_tokens.intersection(job_tokens):
            return True
    return False


def _criterion(
    *,
    status: str,
    score: float | None,
    user_value: Any,
    job_value: Any,
    evidence: str,
) -> dict[str, Any]:
    return {
        "status": status,
        "score": None if score is None else round(max(0.0, min(score, 1.0)), 4),
        "user_value": user_value,
        "job_value": job_value,
        "evidence": evidence,
    }


def _role_similarities(
    target_roles: list[str], jobs: list[dict[str, Any]]
) -> list[float | None]:
    if not target_roles or not jobs:
        return [None] * len(jobs)

    target_text = ", ".join(target_roles)
    titles = [str(job.get("title") or "") for job in jobs]
    vectors = embed_texts([target_text, *titles])
    if len(vectors) != len(titles) + 1:
        return [None] * len(jobs)

    target_vector = vectors[0]
    similarities: list[float | None] = []
    for title, title_vector in zip(titles, vectors[1:]):
        if not title.strip():
            similarities.append(None)
            continue
        similarity = sum(a * b for a, b in zip(target_vector, title_vector))
        similarities.append(max(-1.0, min(float(similarity), 1.0)))
    return similarities


def _requirement_evidence(job: dict[str, Any]) -> list[str]:
    raw = _flatten_text(job.get("requirements"))
    if not raw.strip():
        raw = _flatten_text(job.get("tags"))
    if not raw.strip():
        return []

    parts = re.split(r"[\n\r•;]+", raw)
    evidence: list[str] = []
    for part in parts:
        cleaned = re.sub(r"\s+", " ", part).strip(" ,-\t")
        if 3 <= len(cleaned) <= 220 and cleaned not in evidence:
            evidence.append(cleaned)
        if len(evidence) == 5:
            break
    return evidence


def _evaluate_job_match(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    role_similarity: float | None,
) -> dict[str, Any]:
    target_roles = list(profile.get("target_roles") or [])
    profile_skills = [str(skill).strip() for skill in profile.get("skills") or [] if str(skill).strip()]
    preferred_locations = list(profile.get("preferred_locations") or [])
    remote_preference = str(profile.get("remote_preference") or "any").lower()
    user_salary_min = _as_float(profile.get("salary_min"))
    user_currency = str(profile.get("salary_currency") or "").upper()
    user_years = _as_float(profile.get("years_experience"))

    title = str(job.get("title") or "")
    text = _job_text(job)
    arrangement = _work_arrangement(job)
    job_location = str(job.get("location") or "") or None
    job_salary_min = _as_float(job.get("salary_min"))
    job_salary_max = _as_float(job.get("salary_max"))
    job_currency = str(job.get("salary_currency") or "").upper()
    required_years = _extract_required_years(job)

    # Target role
    if not target_roles or role_similarity is None:
        role = _criterion(
            status="unknown",
            score=None,
            user_value=target_roles,
            job_value=title,
            evidence="No target-role comparison was available.",
        )
    elif role_similarity >= ROLE_MATCH_THRESHOLD:
        role = _criterion(
            status="match",
            score=role_similarity,
            user_value=target_roles,
            job_value=title,
            evidence=f"The job title '{title}' is closely related to the saved target roles.",
        )
    elif role_similarity >= ROLE_PARTIAL_THRESHOLD:
        role = _criterion(
            status="partial",
            score=role_similarity,
            user_value=target_roles,
            job_value=title,
            evidence=f"The job title '{title}' is partially related to the saved target roles.",
        )
    else:
        role = _criterion(
            status="gap",
            score=role_similarity,
            user_value=target_roles,
            job_value=title,
            evidence=f"The job title '{title}' has weak similarity to the saved target roles.",
        )

    # Skills
    matched_skills = sorted(
        skill for skill in profile_skills if _contains_phrase(text, skill)
    )
    profile_skills_not_mentioned = sorted(set(profile_skills) - set(matched_skills))
    if not profile_skills:
        skills = _criterion(
            status="unknown",
            score=None,
            user_value=[],
            job_value=[],
            evidence="No skills are stored in the user profile.",
        )
    else:
        skill_score = len(matched_skills) / len(profile_skills)
        if skill_score >= 0.60:
            skill_status = "match"
        elif matched_skills:
            skill_status = "partial"
        else:
            skill_status = "gap"
        skills = _criterion(
            status=skill_status,
            score=skill_score,
            user_value=profile_skills,
            job_value=matched_skills,
            evidence=(
                f"Explicitly matched profile skills: {', '.join(matched_skills)}."
                if matched_skills
                else "None of the saved profile skills were explicitly found in the posting."
            ),
        )

    # Location
    location_match = _location_matches(
        preferred_locations, job_location, arrangement
    )
    if location_match is None:
        location = _criterion(
            status="unknown",
            score=None,
            user_value=preferred_locations,
            job_value=job_location,
            evidence="The location could not be compared reliably.",
        )
    elif location_match:
        location = _criterion(
            status="match",
            score=1.0,
            user_value=preferred_locations,
            job_value=job_location,
            evidence="The job location matches a saved preferred location.",
        )
    else:
        location = _criterion(
            status="gap",
            score=0.0,
            user_value=preferred_locations,
            job_value=job_location,
            evidence="The job location does not match the saved preferred locations.",
        )

    # Work arrangement
    if remote_preference == "any":
        work_arrangement = _criterion(
            status="unknown",
            score=None,
            user_value="any",
            job_value=arrangement,
            evidence="The profile accepts any work arrangement.",
        )
    elif arrangement == "unknown":
        work_arrangement = _criterion(
            status="unknown",
            score=None,
            user_value=remote_preference,
            job_value=arrangement,
            evidence="The posting does not state a clear work arrangement.",
        )
    elif arrangement == remote_preference:
        work_arrangement = _criterion(
            status="match",
            score=1.0,
            user_value=remote_preference,
            job_value=arrangement,
            evidence="The advertised work arrangement matches the saved preference.",
        )
    elif remote_preference == "hybrid" and arrangement in {"remote", "onsite"}:
        work_arrangement = _criterion(
            status="partial",
            score=0.5,
            user_value=remote_preference,
            job_value=arrangement,
            evidence="The advertised arrangement only partially matches the hybrid preference.",
        )
    else:
        work_arrangement = _criterion(
            status="gap",
            score=0.0,
            user_value=remote_preference,
            job_value=arrangement,
            evidence="The advertised work arrangement conflicts with the saved preference.",
        )

    # Salary
    comparable_currency = not user_currency or not job_currency or user_currency == job_currency
    salary_job_value = {
        "minimum": job_salary_min,
        "maximum": job_salary_max,
        "currency": job_currency or None,
    }
    if user_salary_min is None:
        salary = _criterion(
            status="unknown",
            score=None,
            user_value=None,
            job_value=salary_job_value,
            evidence="No minimum salary is stored in the profile.",
        )
    elif not comparable_currency:
        salary = _criterion(
            status="unknown",
            score=None,
            user_value={"minimum": user_salary_min, "currency": user_currency},
            job_value=salary_job_value,
            evidence="The profile and posting use different currencies, so salary was not compared.",
        )
    elif job_salary_min is None and job_salary_max is None:
        salary = _criterion(
            status="unknown",
            score=None,
            user_value={"minimum": user_salary_min, "currency": user_currency},
            job_value=salary_job_value,
            evidence="The posting does not provide salary information.",
        )
    elif job_salary_max is not None and job_salary_max < user_salary_min:
        salary = _criterion(
            status="gap",
            score=0.0,
            user_value={"minimum": user_salary_min, "currency": user_currency},
            job_value=salary_job_value,
            evidence="The advertised maximum salary is below the saved minimum salary.",
        )
    elif job_salary_min is not None and job_salary_min >= user_salary_min:
        salary = _criterion(
            status="match",
            score=1.0,
            user_value={"minimum": user_salary_min, "currency": user_currency},
            job_value=salary_job_value,
            evidence="The advertised minimum salary meets the saved minimum salary.",
        )
    else:
        salary = _criterion(
            status="partial",
            score=0.6,
            user_value={"minimum": user_salary_min, "currency": user_currency},
            job_value=salary_job_value,
            evidence="The advertised salary range may meet the saved minimum salary.",
        )

    # Experience
    if user_years is None or required_years is None:
        experience = _criterion(
            status="unknown",
            score=None,
            user_value=user_years,
            job_value=required_years,
            evidence=(
                "The profile or posting does not provide enough experience information for a reliable comparison."
            ),
        )
    elif user_years >= required_years:
        experience = _criterion(
            status="match",
            score=1.0,
            user_value=user_years,
            job_value=required_years,
            evidence=f"The profile shows {user_years:g} years and the posting requests about {required_years:g} years.",
        )
    else:
        experience = _criterion(
            status="gap",
            score=max(0.0, user_years / required_years),
            user_value=user_years,
            job_value=required_years,
            evidence=f"The profile shows {user_years:g} years while the posting requests about {required_years:g} years.",
        )

    criteria = {
        "role": role,
        "skills": skills,
        "location": location,
        "work_arrangement": work_arrangement,
        "salary": salary,
        "experience": experience,
    }
    weights = {
        "role": 25,
        "skills": 35,
        "location": 15,
        "work_arrangement": 10,
        "salary": 10,
        "experience": 5,
    }
    known_weight = sum(
        weights[name] for name, item in criteria.items() if item["score"] is not None
    )
    weighted_score = sum(
        weights[name] * float(item["score"])
        for name, item in criteria.items()
        if item["score"] is not None
    )
    overall_score = round(100 * weighted_score / known_weight) if known_weight else 0

    filter_failures: list[dict[str, str]] = []
    if target_roles and role_similarity is not None and role_similarity < ROLE_HARD_FILTER_THRESHOLD:
        filter_failures.append(
            {
                "rule": "target_roles",
                "reason": "The job title is clearly outside the saved target roles.",
            }
        )
    if preferred_locations and arrangement != "remote" and location["status"] == "gap":
        filter_failures.append(
            {
                "rule": "preferred_locations",
                "reason": "The job location does not meet the saved location preferences.",
            }
        )
    if remote_preference in {"remote", "onsite"} and work_arrangement["status"] == "gap":
        filter_failures.append(
            {
                "rule": "remote_preference",
                "reason": "The job work arrangement conflicts with the saved preference.",
            }
        )
    if salary["status"] == "gap":
        filter_failures.append(
            {
                "rule": "salary_min",
                "reason": "The advertised maximum salary is below the saved minimum.",
            }
        )

    why_matches = [
        item["evidence"]
        for item in criteria.values()
        if item["status"] in {"match", "partial"}
    ]
    potential_gaps = [
        item["evidence"] for item in criteria.values() if item["status"] == "gap"
    ]
    unknowns = [
        item["evidence"] for item in criteria.values() if item["status"] == "unknown"
    ]
    known_criteria = sum(item["score"] is not None for item in criteria.values())
    confidence = "high" if known_criteria >= 5 else "medium" if known_criteria >= 3 else "low"

    return {
        "overall_score": overall_score,
        "confidence": confidence,
        "criteria": criteria,
        "matched_skills": matched_skills,
        "profile_skills_not_mentioned": profile_skills_not_mentioned,
        "requirement_evidence": _requirement_evidence(job),
        "why_matches": why_matches,
        "potential_gaps": potential_gaps,
        "unknowns": unknowns,
        "filter_failures": filter_failures,
        "passes_profile_filters": not filter_failures,
    }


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
            part
            for part in [
                headline,
                summary,
                ", ".join(target_role_list),
                resume_text,
                ", ".join(skill_names),
            ]
            if part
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
    ) -> dict[str, Any]:
        if not query or not query.strip():
            raise ValueError("A search query is required.")

        profile = UserRepository.get_profile(user_id)
        if not profile:
            raise ValueError("Create a profile before searching for jobs.")

        requested_top_k = max(1, min(int(top_k), 25))
        candidate_limit = min(max(requested_top_k * 5, 25), 100)
        candidates = JobRepository.search(
            user_id,
            vector_literal(embed_text(query)),
            location=location.strip() if location else None,
            remote_only=remote_only,
            top_k=candidate_limit,
        )

        role_scores = _role_similarities(
            list(profile.get("target_roles") or []), candidates
        )
        kept_jobs: list[dict[str, Any]] = []
        excluded_jobs: list[dict[str, Any]] = []
        filter_reason_counts: Counter[str] = Counter()

        for job, role_score in zip(candidates, role_scores):
            match = _evaluate_job_match(
                profile,
                job,
                role_similarity=role_score,
            )
            enriched = dict(job)
            enriched["job_id"] = str(job.get("job_id"))
            enriched["profile_match"] = match

            semantic_score = _as_float(job.get("semantic_score")) or 0.0
            profile_match_score = match["overall_score"] / 100
            enriched["ranking_score"] = round(
                0.55 * semantic_score + 0.45 * profile_match_score,
                4,
            )

            if match["passes_profile_filters"]:
                kept_jobs.append(enriched)
            else:
                excluded_jobs.append(enriched)
                for failure in match["filter_failures"]:
                    filter_reason_counts[failure["rule"]] += 1

        kept_jobs.sort(
            key=lambda item: (
                item.get("ranking_score") or 0,
                _as_float(item.get("semantic_score")) or 0,
            ),
            reverse=True,
        )
        returned_jobs = kept_jobs[:requested_top_k]

        return {
            "count": len(returned_jobs),
            "candidate_count": len(candidates),
            "eligible_count": len(kept_jobs),
            "filtered_out_count": len(excluded_jobs),
            "profile_filter_applied": bool(excluded_jobs),
            "profile_rules_used": sorted(filter_reason_counts),
            "filter_reason_counts": dict(filter_reason_counts),
            "ranked_using_profile": True,
            "jobs": returned_jobs,
        }

    @staticmethod
    def explain_match(user_id: UUID | str, job_id: UUID | str) -> dict[str, Any]:
        profile = UserRepository.get_profile(user_id)
        job = JobRepository.get(job_id)
        if not profile:
            raise ValueError("Profile not found.")
        if not job:
            raise ValueError("Job posting not found.")

        role_score = _role_similarities(
            list(profile.get("target_roles") or []), [job]
        )[0]
        match = _evaluate_job_match(
            profile,
            job,
            role_similarity=role_score,
        )

        return {
            "job": {
                "job_id": str(job["job_id"]),
                "title": job.get("title"),
                "company": job.get("company"),
                "location": job.get("location"),
                "category": job.get("category"),
                "is_remote": job.get("is_remote"),
                "salary_min": _as_float(job.get("salary_min")),
                "salary_max": _as_float(job.get("salary_max")),
                "salary_currency": job.get("salary_currency"),
                "url": job.get("url"),
            },
            "profile": {
                "headline": profile.get("headline"),
                "target_roles": profile.get("target_roles") or [],
                "skills": profile.get("skills") or [],
                "preferred_locations": profile.get("preferred_locations") or [],
                "remote_preference": profile.get("remote_preference"),
                "salary_min": _as_float(profile.get("salary_min")),
                "salary_currency": profile.get("salary_currency"),
                "years_experience": _as_float(profile.get("years_experience")),
            },
            "profile_match": match,
            "instruction": (
                "This explanation compares the saved user profile with explicit job-posting evidence. "
                "Unknown means the posting did not contain enough information; it is not treated as a failure."
            ),
        }


class SavedJobService:
    @staticmethod
    def save(user_id: UUID | str, job_id: UUID | str) -> dict[str, Any]:
        if not JobRepository.get(job_id):
            raise ValueError("Job posting not found.")
        return SavedJobRepository.save(user_id, job_id)

    @staticmethod
    def list(
        user_id: UUID | str,
        status: str = "active",
    ) -> list[dict[str, Any]]:
        return SavedJobRepository.list(user_id, status)

    @staticmethod
    def archive(user_id: UUID | str, job_id: UUID | str) -> dict[str, Any]:
        saved_job = SavedJobRepository.set_status(user_id, job_id, "archived")
        if not saved_job:
            raise ValueError("Saved job not found for this user.")
        return saved_job


class ApplicationService:
    @staticmethod
    def track_job(
        user_id: UUID | str,
        job_id: UUID | str,
        stage: str = "saved",
        follow_up_date: date | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        if not JobRepository.get(job_id):
            raise ValueError("Job posting not found.")
        return ApplicationRepository.save_or_update_stage(
            user_id,
            job_id,
            stage,
            follow_up_date,
            notes.strip() if notes is not None else None,
        )

    @staticmethod
    def update_details(
        user_id: UUID | str,
        application_id: UUID | str,
        *,
        stage: str,
        follow_up_date: date | None,
        notes: str,
    ) -> dict[str, Any]:
        application = ApplicationRepository.update_details(
            user_id,
            application_id,
            stage=stage,
            follow_up_date=follow_up_date,
            notes=notes.strip(),
        )
        if not application:
            raise ValueError("Application not found for this user.")
        return application


class ContactService:
    @staticmethod
    def list(user_id: UUID | str) -> list[dict[str, Any]]:
        return ContactRepository.list(user_id)

    @staticmethod
    def save(
        user_id: UUID | str,
        *,
        name: str,
        company: str = "",
        role: str = "",
        email: str = "",
        linkedin_url: str = "",
        notes: str = "",
        contact_id: UUID | str | None = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Contact name is required.")
        clean_email = email.strip().lower()
        if clean_email and "@" not in clean_email:
            raise ValueError("Contact email is not valid.")
        clean_linkedin = linkedin_url.strip()
        if clean_linkedin and not clean_linkedin.startswith(("http://", "https://")):
            raise ValueError("LinkedIn URL must start with http:// or https://.")

        values = {
            "name": clean_name,
            "company": company.strip(),
            "role": role.strip(),
            "email": clean_email,
            "linkedin_url": clean_linkedin,
            "notes": notes.strip(),
        }
        if contact_id:
            contact = ContactRepository.update(
                user_id,
                contact_id,
                **values,
            )
            if not contact:
                raise ValueError("Contact not found for this user.")
            return contact
        return ContactRepository.create(user_id, **values)

    @staticmethod
    def delete(user_id: UUID | str, contact_id: UUID | str) -> None:
        if not ContactRepository.delete(user_id, contact_id):
            raise ValueError("Contact not found for this user.")


class MaterialService:
    @staticmethod
    def list(
        user_id: UUID | str,
        job_id: UUID | str | None = None,
    ) -> list[dict[str, Any]]:
        return MaterialRepository.list(user_id, job_id)

    @staticmethod
    def create(
        user_id: UUID | str,
        job_id: UUID | str,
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

        clean_content = str(content or "").strip()
        if not clean_content:
            raise ValueError("Application material cannot be empty.")
        return MaterialRepository.create(
            user_id,
            job_id,
            clean_type,
            clean_content,
        )

    @staticmethod
    def delete(user_id: UUID | str, material_id: UUID | str) -> None:
        if not MaterialRepository.delete(user_id, material_id):
            raise ValueError("Application material not found for this user.")
