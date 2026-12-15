from app import create_app


def csrf(client):
    with client.session_transaction() as session:
        return session["csrf_token"]


def test_admin_can_create_teacher_and_teacher_is_limited_to_assigned_classes(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "roles.sqlite3"),
        "SECRET_KEY": "test-secret",
    })
    admin = app.test_client()
    assert admin.post("/auth/setup", json={
        "username": "admin", "password": "a-long-test-password",
    }).status_code == 200
    admin_csrf = csrf(admin)

    created = admin.post("/api/teachers", json={
        "username": "teacher1",
        "password": "a-different-long-password",
        "classes": ["II AIML"],
    }, headers={"X-CSRF-Token": admin_csrf})
    assert created.status_code == 201
    teacher_id = created.json["id"]
    assert created.json["classes"] == ["II AIML"]

    assert admin.post("/api/students", json={
        "roll": "A1", "name": "Assigned Student", "class_name": "II AIML",
    }, headers={"X-CSRF-Token": admin_csrf}).status_code == 201
    other = admin.post("/api/students", json={
        "roll": "B1", "name": "Other Student", "class_name": "III CSE",
    }, headers={"X-CSRF-Token": admin_csrf})
    assert other.status_code == 201

    teacher = app.test_client()
    login = teacher.post("/auth/login", json={
        "username": "teacher1", "password": "a-different-long-password",
    })
    assert login.status_code == 200
    assert login.json["role"] == "teacher"
    teacher_csrf = csrf(teacher)

    visible = teacher.get("/api/students")
    assert visible.status_code == 200
    assert [student["roll"] for student in visible.json] == ["A1"]

    assert teacher.put("/api/students/2", json={
        "roll": "B1", "name": "Changed", "class_name": "III CSE",
    }, headers={"X-CSRF-Token": teacher_csrf}).status_code == 403
    assert teacher.get("/api/dashboard").status_code == 200
    assert teacher.get("/api/dashboard").json["students"] == 1
    assert teacher.post("/api/teachers", json={}, headers={
        "X-CSRF-Token": teacher_csrf,
    }).status_code == 403
    assert teacher.put("/api/settings", json={"school_name": "Nope"}, headers={
        "X-CSRF-Token": teacher_csrf,
    }).status_code == 403

    good_assessment = teacher.post("/api/assessments", json={
        "title": "Class Test", "class_name": "II AIML", "due_at": "2027-01-10",
    }, headers={"X-CSRF-Token": teacher_csrf})
    assert good_assessment.status_code == 201
    forbidden_assessment = teacher.post("/api/assessments", json={
        "title": "Other Class Test", "class_name": "III CSE", "due_at": "2027-01-10",
    }, headers={"X-CSRF-Token": teacher_csrf})
    assert forbidden_assessment.status_code == 403

    changed = admin.put(f"/api/teachers/{teacher_id}", json={
        "classes": ["II AIML", "III CSE"],
        "password": "",
    }, headers={"X-CSRF-Token": admin_csrf})
    assert changed.status_code == 200
    assert changed.json["classes"] == ["II AIML", "III CSE"]


def test_teacher_cannot_read_report_write_marks_or_delete_outside_assigned_class(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "role-boundaries.sqlite3"),
        "SECRET_KEY": "test-secret",
    })
    admin = app.test_client()
    assert admin.post("/auth/setup", json={
        "username": "admin", "password": "a-long-test-password",
    }).status_code == 200
    admin_csrf = csrf(admin)

    assert admin.post("/api/teachers", json={
        "username": "teacher2",
        "password": "a-different-long-password",
        "classes": ["II AIML"],
    }, headers={"X-CSRF-Token": admin_csrf}).status_code == 201
    assert admin.post("/api/students", json={
        "roll": "A1", "name": "Assigned", "class_name": "II AIML",
    }, headers={"X-CSRF-Token": admin_csrf}).status_code == 201
    assert admin.post("/api/students", json={
        "roll": "B1", "name": "Restricted", "class_name": "III CSE",
    }, headers={"X-CSRF-Token": admin_csrf}).status_code == 201
    subject = admin.post("/api/subjects", json={
        "name": "Mathematics", "max_marks": 100, "pass_marks": 35,
    }, headers={"X-CSRF-Token": admin_csrf})
    assert subject.status_code == 201

    teacher = app.test_client()
    assert teacher.post("/auth/login", json={
        "username": "teacher2", "password": "a-different-long-password",
    }).status_code == 200
    teacher_csrf = csrf(teacher)

    assert teacher.get("/api/students/2/report").status_code == 403
    assert teacher.put("/api/students/2/marks", json={
        "assessment": "Internal 1",
        "marks": [{"subject_id": subject.json["id"], "score": 88}],
    }, headers={"X-CSRF-Token": teacher_csrf}).status_code == 403
    assert teacher.delete("/api/students/2", headers={
        "X-CSRF-Token": teacher_csrf,
    }).status_code == 403

    remaining = admin.get("/api/students")
    assert [student["roll"] for student in remaining.json] == ["A1", "B1"]
