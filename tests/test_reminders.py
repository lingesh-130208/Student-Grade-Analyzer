import sqlite3

from app import create_app


def test_due_assessment_reminder_can_be_seen_and_dismissed(tmp_path):
    database = tmp_path / "reminders.sqlite3"
    app = create_app({
        "TESTING": True,
        "AUTH_DISABLED": True,
        "DATABASE": str(database),
    })
    conn = sqlite3.connect(database)
    conn.execute(
        "INSERT INTO users(id,username,password_hash,role) VALUES(1,'admin','hash','admin')"
    )
    conn.commit()
    conn.close()

    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = 1
        session["username"] = "admin"
        session["role"] = "admin"

    scheduled = client.post("/api/assessments", json={
        "title": "Reminder Test",
        "class_name": "II AIML",
        "due_at": "2999-12-31T10:00",
        "reminder_at": "2000-01-01T10:00",
    })
    assert scheduled.status_code == 201
    assessment_id = scheduled.json["id"]

    reminders = client.get("/api/reminders")
    assert reminders.status_code == 200
    assert reminders.json[0]["id"] == assessment_id

    dismissed = client.post(f"/api/reminders/{assessment_id}/dismiss")
    assert dismissed.status_code == 200
    assert client.get("/api/reminders").json == []
