from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_dashboard_and_mcp_data_layers_are_kept_in_sync():
    assert read("dashboard/repositories.py") == read("mcp_server/repositories.py")
    assert read("dashboard/services.py") == read("mcp_server/services.py")


def test_previously_isolated_tables_have_repository_paths():
    repositories = read("dashboard/repositories.py")
    for class_name in (
        "SavedJobRepository",
        "ContactRepository",
        "MaterialRepository",
    ):
        assert f"class {class_name}" in repositories

    assert "list_interview_notes" in repositories
    assert "add_interview_note" in repositories
    assert "AND a.user_id = %s" in repositories


def test_dashboard_exposes_user_facing_table_routes():
    app = read("dashboard/app.py")
    expected_routes = (
        '/api/saved-jobs',
        '/api/applications/<application_id>/interview-notes',
        '/api/contacts',
        '/api/materials',
    )
    for route in expected_routes:
        assert route in app


def test_mcp_has_read_and_write_tools_for_user_tables():
    server = read("mcp_server/job_mcp_server.py")
    expected_tools = (
        'get_saved_jobs',
        'archive_saved_job',
        'start_application',
        'update_application_details',
        'get_interview_notes',
        'get_contacts',
        'save_contact',
        'delete_contact',
        'get_application_materials',
        'delete_application_material',
    )
    for tool in expected_tools:
        assert f'@traced("{tool}")' in server


def test_agent_trace_payloads_redact_personal_free_text():
    server = read("mcp_server/job_mcp_server.py")
    for key in ("content", "note_text", "notes", "contact_email", "resume_text"):
        assert f'"{key}"' in server
    assert "_redact" in server
    assert '"truncated": True' in server


def test_ui_keeps_contacts_in_profile_and_job_records_in_pipeline():
    html = read("dashboard/templates/index.html")

    # Contacts remain user-facing but are organised inside Profile.
    assert 'id="profile" class="tab-content"' in html
    assert 'id="profileContacts"' in html
    assert "async function loadContacts" in html
    assert "if (tabName === 'profile') loadContacts();" in html

    # There are no separate Contacts or Materials tabs.
    assert "switchTab('contacts')" not in html
    assert "switchTab('materials')" not in html
    assert 'id="contacts" class="tab-content"' not in html
    assert 'id="materials" class="tab-content"' not in html

    # Interview notes and materials are rendered under each pipeline job.
    assert 'id="pipeline" class="tab-content"' in html
    assert "async function loadInterviewNotes" in html
    assert "async function loadJobMaterials" in html
    assert "async function saveMaterialForJob" in html
    assert 'material-list-${applicationId}' in html
    assert 'note-list-${applicationId}' in html


def test_pipeline_queries_include_linked_record_counts():
    repositories = read("dashboard/repositories.py")
    assert "AS interview_note_count" in repositories
    assert "AS material_count" in repositories


def test_agent_prompt_distinguishes_bookmarks_from_applications():
    prompt = read("agent/system_prompt.md")
    assert "Saved jobs" in prompt
    assert "Start application" in prompt or "start_application" in prompt
    assert "Saving a job does not mean the user applied" in prompt
    assert "operational records" in prompt


def test_ui_combines_saved_jobs_into_pipeline_and_filters_by_stage():
    html = read("dashboard/templates/index.html")

    assert "switchTab('saved')" not in html
    assert 'id="saved" class="tab-content"' not in html
    assert 'id="pipelineStageFilter"' in html
    assert 'value="saved">Saved</option>' in html
    assert 'value="applied">Applied</option>' in html
    assert 'value="interviewing">Interviewing</option>' in html
    assert "async function applyPipelineStageFilter" in html
    assert "api(`/api/saved-jobs?user_id=${encodeURIComponent(userId)}&status=active`)" in html
    assert "api(`/api/applications?user_id=${encodeURIComponent(userId)}`)" in html
    assert "renderSavedPipelineRecord" in html
    assert "renderApplicationPipelineRecord" in html
