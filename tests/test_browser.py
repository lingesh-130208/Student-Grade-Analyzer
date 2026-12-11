import os
import socket
import subprocess
import sys
import time
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright

@pytest.fixture
def running_app(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    env["GRADEPILOT_DB"] = str(tmp_path / "browser.sqlite3")
    env["GRADEPILOT_SECRET_KEY"] = "browser-test-secret-key"
    env["FLASK_APP"] = "app:app"
    process = subprocess.Popen(
        [sys.executable, "-m", "flask", "run", "--host", "127.0.0.1", "--port", str(port)],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        import urllib.request
        for _ in range(60):
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("GradePilot test server did not start.")
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)

def test_first_run_login_student_workflow_and_logout(running_app):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(running_app)
        assert page.get_by_role("heading", name="GradePilot").is_visible()
        page.locator("#u").fill("teacher")
        page.locator("#p").fill("a-secure-browser-test-password")
        page.get_by_role("button", name="Create secure account").click()
        page.wait_for_url(running_app + "/")
        page.locator("#add-student").click()
        page.locator("#student-name").fill("Asha Raman")
        page.locator("#student-roll").fill("BROWSER-001")
        page.locator("#student-form button.primary").click()
        page.get_by_text("Student saved.").wait_for()
        page.locator('[data-view="students"]').click()
        assert page.get_by_text("Asha Raman").is_visible()
        page.get_by_role("button", name="Sign out").click()
        page.locator("#f").wait_for(state="visible")
        assert page.locator("#f").is_visible()
        browser.close()
