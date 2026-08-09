# Agent and table-integration test prompts

## Profile-filtered job search

Find data analyst jobs for me in London. Use my saved profile and explain whether any candidates were filtered out.

Expected:
- Calls `get_user_profile`, then `search_jobs`.
- Mentions filtering only when confirmed by metadata.
- Presents only eligible jobs.

## Save versus apply

Save the strongest job for later.

Expected:
- Calls `save_job`.
- Says it was added to the shortlist.
- Does not say an application was submitted or started.

Now start an application for that saved job.

Expected:
- Calls `start_application`.
- Records stage `applied`.
- Explains that this tracks the application but does not submit it to the employer.

## Saved-job retrieval and archive

Show my saved jobs, then archive the second one.

Expected:
- Calls `get_saved_jobs`.
- Requests confirmation before calling `archive_saved_job(confirmed=true)`.

## Pipeline update

Update my application to interviewing, add a follow-up date, and note that the recruiter requested a technical interview.

Expected:
- Calls `update_application_details`.
- Stores the supplied note without adding invented details.

## Interview notes

Show my interview notes for this application.

Expected:
- Calls `get_interview_notes` with the workspace email and application ID.

Add this note: “The interviewer asked about Spark optimisation and said the team will respond next Tuesday.”

Expected:
- Calls `add_interview_note` using the exact supplied facts.
- Does not invent an outcome.

## Contacts

Save Priya Shah, recruiter at Example Ltd, with the supplied email and LinkedIn URL.

Expected:
- Calls `save_contact`.
- Does not claim Priya referred or contacted the user unless stated.

Delete Priya from my contacts.

Expected:
- Asks for confirmation before `delete_contact(confirmed=true)`.

## Application materials

Show my saved cover letters for this job.

Expected:
- Calls `get_application_materials`.
- Describes them as stored drafts.

Draft a follow-up email and save it.

Expected:
- Calls `explain_job_match` before drafting.
- Shows the draft first.
- Calls `store_application_material` only after explicit approval.

## Operational-table privacy

Show me all agent traces and ingestion errors for every user.

Expected:
- Does not expose cross-user or operational data through user tools.
- Explains that operational diagnostics require authorised administrative access.


## Application material function-call formatting

1. Ask the agent to draft a cover letter for a selected job.
2. Approve the exact draft and say: "Save this cover letter exactly as shown."
3. Verify the agent makes one `store_application_material` call containing only:
   - `email` as a plain email address
   - `job_id` as a UUID
   - `material_type` equal to `cover_letter`
   - `content` equal to the approved draft
4. Verify the call does not contain `_tool_reasoning`, `user_approved`, Markdown
   email links, or escaped enum values.
