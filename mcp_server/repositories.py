from __future__ import annotations

from datetime import date
import json
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from lakebase import connection


class UserRepository:
    @staticmethod
    def get_or_create(email: str, display_name: str | None = None) -> dict[str, Any]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (email, display_name)
                VALUES (%s, COALESCE(%s, split_part(%s, '@', 1)))
                ON CONFLICT (email) DO UPDATE
                  SET display_name = COALESCE(EXCLUDED.display_name, users.display_name),
                      updated_at = now()
                RETURNING *
                """,
                (email.lower().strip(), display_name, email.lower().strip()),
            )
            return cur.fetchone()

    @staticmethod
    def get_profile(user_id: UUID | str) -> dict[str, Any] | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.*,
                       COALESCE(array_agg(s.name ORDER BY s.name)
                         FILTER (WHERE s.name IS NOT NULL), '{}') AS skills
                FROM profiles p
                LEFT JOIN profile_skills ps ON ps.profile_id = p.profile_id
                LEFT JOIN skills s ON s.skill_id = ps.skill_id
                WHERE p.user_id = %s
                GROUP BY p.profile_id
                """,
                (user_id,),
            )
            return cur.fetchone()

    @staticmethod
    def upsert_profile(
        user_id: UUID | str,
        *,
        headline: str,
        summary: str,
        target_roles: list[str],
        preferred_locations: list[str],
        remote_preference: str,
        salary_min: int | None,
        salary_currency: str,
        years_experience: float | None,
        resume_text: str,
        embedding_literal: str,
        skill_names: list[str],
    ) -> dict[str, Any]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO profiles (
                    user_id, headline, summary, target_roles, preferred_locations,
                    remote_preference, salary_min, salary_currency,
                    years_experience, resume_text, embedding
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                ON CONFLICT (user_id) DO UPDATE SET
                    headline = EXCLUDED.headline,
                    summary = EXCLUDED.summary,
                    target_roles = EXCLUDED.target_roles,
                    preferred_locations = EXCLUDED.preferred_locations,
                    remote_preference = EXCLUDED.remote_preference,
                    salary_min = EXCLUDED.salary_min,
                    salary_currency = EXCLUDED.salary_currency,
                    years_experience = EXCLUDED.years_experience,
                    resume_text = EXCLUDED.resume_text,
                    embedding = EXCLUDED.embedding,
                    updated_at = now()
                RETURNING *
                """,
                (
                    user_id,
                    headline,
                    summary,
                    target_roles,
                    preferred_locations,
                    remote_preference,
                    salary_min,
                    salary_currency,
                    years_experience,
                    resume_text,
                    embedding_literal,
                ),
            )
            profile = cur.fetchone()

            cur.execute("DELETE FROM profile_skills WHERE profile_id = %s", (profile["profile_id"],))
            for skill_name in sorted({s.strip() for s in skill_names if s.strip()}):
                cur.execute(
                    """
                    INSERT INTO skills (name, normalized_name)
                    VALUES (%s, lower(%s))
                    ON CONFLICT (normalized_name) DO UPDATE SET name = EXCLUDED.name
                    RETURNING skill_id
                    """,
                    (skill_name, skill_name),
                )
                skill_id = cur.fetchone()["skill_id"]
                cur.execute(
                    """
                    INSERT INTO profile_skills (profile_id, skill_id)
                    VALUES (%s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (profile["profile_id"], skill_id),
                )
            return profile


    @staticmethod
    def get_by_email(email: str) -> dict[str, Any] | None:
        """Return a user by email address, case-insensitively."""
        if not email or not email.strip():
            return None

        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT *
                FROM users
                WHERE LOWER(email) = LOWER(%s)
                LIMIT 1
                """,
                (email.strip(),),
            )
            return cur.fetchone()


class JobRepository:
    @staticmethod
    def search(
        user_id: UUID | str,
        query_vector: str,
        *,
        location: str | None,
        remote_only: bool,
        top_k: int,
    ) -> list[dict[str, Any]]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH profile AS (
                    SELECT embedding, preferred_locations, remote_preference, salary_min
                    FROM profiles
                    WHERE user_id = %s
                ),
                chunk_scores AS (
                    SELECT je.job_id,
                           MAX(1 - (je.embedding <=> %s::vector)) AS semantic_score
                    FROM job_embeddings je
                    GROUP BY je.job_id
                )
                SELECT j.job_id, j.source, j.country_code, j.external_id, j.title, j.company,
                       j.location, j.category, j.is_remote, j.employment_type,
                       j.salary_min, j.salary_max, j.salary_currency,
                       j.url, LEFT(j.description, 2000) AS description,
                       j.requirements, j.tags, j.posted_at, j.fetched_at,
                       ROUND(cs.semantic_score::numeric, 4)::double precision AS semantic_score,
                       CASE WHEN p.embedding IS NULL THEN NULL
                            ELSE ROUND((1 - (p.embedding <=> je_best.embedding))::numeric, 4)::double precision
                       END AS profile_score,
                       CASE
                         WHEN j.salary_max IS NOT NULL AND p.salary_min IS NOT NULL
                         THEN j.salary_max >= p.salary_min
                         ELSE NULL
                       END AS salary_fit,
                       EXISTS (
                           SELECT 1 FROM applications a
                           WHERE a.user_id = %s AND a.job_id = j.job_id
                       ) AS already_tracked
                FROM chunk_scores cs
                JOIN job_postings j ON j.job_id = cs.job_id
                CROSS JOIN profile p
                LEFT JOIN LATERAL (
                    SELECT je.embedding
                    FROM job_embeddings je
                    WHERE je.job_id = j.job_id
                    ORDER BY je.embedding <=> p.embedding
                    LIMIT 1
                ) je_best ON TRUE
                WHERE ( %s::text IS NULL OR j.location ILIKE '%%' || 
                    %s::text || '%%')
                  AND (NOT %s::boolean OR j.is_remote = TRUE)
                  AND j.is_active = TRUE
                ORDER BY
                    (0.70 * cs.semantic_score +
                     0.30 * COALESCE(1 - (p.embedding <=> je_best.embedding), cs.semantic_score)) DESC,
                    j.posted_at DESC NULLS LAST
                LIMIT %s
                """,
                (user_id, query_vector, user_id, location, location, remote_only, top_k),
            )
            return list(cur.fetchall())

    @staticmethod
    def get(job_id: UUID | str) -> dict[str, Any] | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT * FROM job_postings WHERE job_id = %s", (job_id,))
            return cur.fetchone()


class ApplicationRepository:
    VALID_STAGES = {"saved", "applied", "interviewing", "rejected", "offer", "withdrawn"}

    @classmethod
    def save_or_update_stage(
        cls,
        user_id: UUID | str,
        job_id: UUID | str,
        stage: str,
        follow_up_date: date | None = None,
    ) -> dict[str, Any]:
        if stage not in cls.VALID_STAGES:
            raise ValueError(f"Invalid application stage: {stage}")

        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO applications (
                    user_id, job_id, stage, applied_at, follow_up_date, last_activity_at
                )
                VALUES (
                    %s, %s, %s,
                    CASE WHEN %s = 'applied' THEN now() ELSE NULL END,
                    %s, now()
                )
                ON CONFLICT (user_id, job_id) DO UPDATE SET
                    stage = EXCLUDED.stage,
                    applied_at = CASE
                        WHEN EXCLUDED.stage = 'applied'
                        THEN COALESCE(applications.applied_at, now())
                        ELSE applications.applied_at
                    END,
                    follow_up_date = COALESCE(EXCLUDED.follow_up_date, applications.follow_up_date),
                    last_activity_at = now(),
                    updated_at = now()
                RETURNING *
                """,
                (user_id, job_id, stage, stage, follow_up_date),
            )
            application = cur.fetchone()
            cur.execute(
                """
                INSERT INTO saved_jobs (user_id, job_id, status)
                VALUES (%s, %s, 'active')
                ON CONFLICT (user_id, job_id) DO UPDATE SET status = 'active'
                """,
                (user_id, job_id),
            )
            return application

    @staticmethod
    def list_pipeline(user_id: UUID | str) -> list[dict[str, Any]]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.*, j.title, j.company, j.location, j.url
                FROM applications a
                JOIN job_postings j ON j.job_id = a.job_id
                WHERE a.user_id = %s
                ORDER BY a.last_activity_at DESC
                """,
                (user_id,),
            )
            return list(cur.fetchall())

    @staticmethod
    def stale(user_id: UUID | str, days: int) -> list[dict[str, Any]]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.*, j.title, j.company, j.location, j.url,
                       EXTRACT(DAY FROM now() - a.last_activity_at)::int AS stale_days
                FROM applications a
                JOIN job_postings j ON j.job_id = a.job_id
                WHERE a.user_id = %s
                  AND a.stage IN ('saved', 'applied', 'interviewing')
                  AND a.last_activity_at < now() - make_interval(days => %s)
                ORDER BY a.last_activity_at ASC
                """,
                (user_id, days),
            )
            return list(cur.fetchall())

    @staticmethod
    def add_interview_note(
        application_id: UUID | str,
        note_text: str,
        interview_date: date | None,
        follow_up_date: date | None,
    ) -> dict[str, Any]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO interview_notes (
                    application_id, note_text, interview_date, follow_up_date
                ) VALUES (%s, %s, %s, %s)
                RETURNING *
                """,
                (application_id, note_text, interview_date, follow_up_date),
            )
            note = cur.fetchone()
            cur.execute(
                """
                UPDATE applications
                SET last_activity_at = now(),
                    follow_up_date = COALESCE(%s, follow_up_date),
                    updated_at = now()
                WHERE application_id = %s
                """,
                (follow_up_date, application_id),
            )
            return note

    @staticmethod
    def save_material(
        user_id: UUID | str,
        job_id: UUID | str,
        material_type: str,
        content: str,
    ) -> dict[str, Any]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO application_materials (
                    user_id, job_id, material_type, content
                ) VALUES (%s, %s, %s, %s)
                RETURNING *
                """,
                (user_id, job_id, material_type, content),
            )
            return cur.fetchone()


class TraceRepository:
    @staticmethod
    def write(
        *,
        session_id: str,
        user_id: str | None,
        tool_name: str,
        status: str,
        parameters: dict[str, Any],
        result: dict[str, Any],
        duration_ms: int,
    ) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agent_traces (
                    session_id, user_id, tool_name, status,
                    parameters, result, duration_ms
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    session_id,
                    user_id,
                    tool_name,
                    status,
                    Jsonb(parameters, dumps=lambda value: json.dumps(value, default=str)),
                    Jsonb(result, dumps=lambda value: json.dumps(value, default=str)),
                    duration_ms,
                ),
            )
