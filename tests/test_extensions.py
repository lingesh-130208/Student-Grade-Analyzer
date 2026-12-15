import sqlite3

import pytest

from app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app({
        "TESTING": True,
        "AUTH_DISABLED": True,
        "DATABASE": str(tmp_path / "extensions.sqlite3"),
    })
    with app.test_client() as test_client:
        yield test_client


def test_assessment_schedule_create_update_and_delete(client):
    subject = client.post("/api/subjects", json={
        "name": "Mathematics", "max_marks": 100, "pass_marks": 35,
    }).json
    created = client.post("/api/assessments", json={
        "title": "Internal Assessment 1",
        "subject_id": subject["id"],
        "class_name": "II AIML",
        "due_at": "2027-01-15T09:00",
        "reminder_at": "2027-01-14T09:00",
    })
    assert created.status_code == 201
    assessment_id = created.json["id"]
    assert created.json["status"] == "scheduled"
    assert client.get("/api/assessments").json[0]["subject_name"] == "Mathematics"

    updated = client.put(f"/api/assessments/{assessment_id}", json={
        "title": "Internal Assessment 1 - Revised",
        "subject_id": subject["id"],
        "class_name": "II AIML",
        "due_at": "2027-01-16T09:00",
        "reminder_at": "",
        "status": "in_progress",
    })
    assert updated.status_code == 200
    assert updated.json["status"] == "in_progress"
    assert client.delete(f"/api/assessments/{assessment_id}").status_code == 200
    assert client.get("/api/assessments").json == []


def test_assessment_validation_and_missing_records(client):
    invalid = client.post("/api/assessments", json={
        "title": "Test", "due_at": "2027-01-15", "status": "unknown",
    })
    assert invalid.status_code == 400
    missing_subject = client.post("/api/assessments", json={
        "title": "Test", "due_at": "2027-01-15", "subject_id": 999,
    })
    assert missing_subject.status_code == 400
    assert client.put("/api/assessments/999", json={}).status_code == 404
    assert client.delete("/api/assessments/999").status_code == 404


def test_editable_workspace_settings_and_audit_history(client):
    saved = client.put("/api/settings", json={
        "school_name": "SRM Demo School",
        "academic_year": "2026-27",
        "default_class": "II AIML",
    })
    assert saved.status_code == 200
    assert client.get("/api/settings").json["academic_year"] == "2026-27"
    assert client.put("/api/settings", json={"secret_key": "not-allowed"}).status_code == 400

    events = client.get("/api/audit").json
    assert any(event["entity_type"] == "workspace_settings" for event in events)
    assert any(event["action"] == "update" for event in events)


def test_assessment_changes_are_audited(client):
    created = client.post("/api/assessments", json={
        "title": "Semester Exam", "due_at": "2027-02-01",
    }).json
    client.put(f"/api/assessments/{created['id']}", json={
        "title": "Semester Exam", "due_at": "2027-02-02", "status": "completed",
    })
    actions = [event["action"] for event in client.get("/api/audit").json]
    assert "create" in actions and "update" in actions


def test_backup_download_is_a_valid_sqlite_database(client, tmp_path):
    client.post("/api/students", json={"roll": "B1", "name": "Backup Student"})
    response = client.get("/api/backup")
    assert response.status_code == 200
    backup_path = tmp_path / "download.sqlite3"
    backup_path.write_bytes(response.data)
    conn = sqlite3.connect(backup_path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 1
    finally:
        conn.close()
