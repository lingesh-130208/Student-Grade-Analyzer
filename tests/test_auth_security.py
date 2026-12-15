from app import create_app


def test_login_lockout_after_five_failed_attempts(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "login-lockout.sqlite3"),
        "SECRET_KEY": "test-secret",
    })
    client = app.test_client()
    assert client.post("/auth/setup", json={
        "username": "admin", "password": "a-long-test-password",
    }).status_code == 200

    for _ in range(5):
        response = client.post("/auth/login", json={
            "username": "admin", "password": "incorrect-password",
        })
        assert response.status_code == 401

    locked = client.post("/auth/login", json={
        "username": "admin", "password": "a-long-test-password",
    })
    assert locked.status_code == 429
