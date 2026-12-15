from app import create_app


def csrf(client):
    with client.session_transaction() as session:
        return session["csrf_token"]


def setup_teacher(app):
    teacher = app.test_client()
    response = teacher.post("/auth/setup", json={
        "username": "owner", "password": "a-secure-owner-password",
    })
    assert response.status_code == 200
    token = csrf(teacher)
    response = teacher.post("/api/students", json={
        "roll": "AIML001", "name": "Student One", "email": "student@example.com",
        "class_name": "II AIML",
    }, headers={"X-CSRF-Token": token})
    assert response.status_code == 201
    subject = teacher.post("/api/subjects", json={
        "name": "Python", "max_marks": 100, "pass_marks": 40,
    }, headers={"X-CSRF-Token": token})
    assert subject.status_code == 201
    return teacher, token, subject.json["id"]


def test_student_registration_requires_teacher_approval_and_student_sees_only_own_report(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "student-portal.sqlite3"),
        "SECRET_KEY": "test-secret",
    })
    teacher, teacher_csrf, subject_id = setup_teacher(app)

    registration = teacher.post("/auth/register", json={
        "name": "Student One", "roll": "AIML001", "email": "student@example.com",
        "password": "a-secure-student-password",
    })
    assert registration.status_code == 201

    student = app.test_client()
    login = student.post("/auth/login", json={
        "username": "AIML001", "password": "a-secure-student-password",
    })
    assert login.status_code == 403
    assert "approval" in login.json["error"].lower()

    pending = teacher.get("/api/student-registrations")
    assert pending.status_code == 200
    assert len(pending.json) == 1
    account_id = pending.json[0]["id"]
    approved = teacher.post(
        f"/api/student-registrations/{account_id}/approve",
        headers={"X-CSRF-Token": teacher_csrf},
    )
    assert approved.status_code == 200

    login = student.post("/auth/login", json={
        "username": "AIML001", "password": "a-secure-student-password",
    })
    assert login.status_code == 200
    assert login.json["role"] == "student"
    assert student.get("/student").status_code == 200
    report = student.get("/api/student/report")
    assert report.status_code == 200
    assert report.json["student"]["roll"] == "AIML001"
    assert student.get("/api/students").status_code == 403
    assert student.get("/api/dashboard").status_code == 403
    assert student.get("/api/student-registrations").status_code == 403
    assert student.post("/api/students", json={}, headers={
        "X-CSRF-Token": csrf(student),
    }).status_code == 403

    mark = teacher.put("/api/students/1/marks", json={
        "assessment": "Internal 1",
        "marks": [{"subject_id": subject_id, "score": 87}],
    }, headers={"X-CSRF-Token": teacher_csrf})
    assert mark.status_code == 200
    assert student.get("/api/student/report").json["average"] == 87


def test_student_registration_requires_matching_roster_identity_and_email(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "student-registration-validation.sqlite3"),
        "SECRET_KEY": "test-secret",
    })
    teacher, _, _ = setup_teacher(app)
    mismatch = teacher.post("/auth/register", json={
        "name": "Someone Else", "roll": "AIML001", "email": "student@example.com",
        "password": "a-secure-student-password",
    })
    assert mismatch.status_code == 400
    email_mismatch = teacher.post("/auth/register", json={
        "name": "Student One", "roll": "AIML001", "email": "wrong@example.com",
        "password": "a-secure-student-password",
    })
    assert email_mismatch.status_code == 400
    assert teacher.get("/register").status_code == 200


def test_student_cannot_register_using_teacher_username(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "student-username-collision.sqlite3"),
        "SECRET_KEY": "test-secret",
    })
    teacher, _, _ = setup_teacher(app)
    response = teacher.post("/auth/register", json={
        "name": "Student One", "roll": "AIML001", "email": "student@example.com",
        "username": "owner", "password": "a-secure-student-password",
    })
    assert response.status_code == 409
