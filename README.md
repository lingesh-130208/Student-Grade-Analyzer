# GradePilot — Academic Performance Workspace

GradePilot is a full-stack academic performance management application. It brings student records, configurable subjects, named assessments, report cards, class rankings, analytics and CSV data exchange into one responsive workspace.

## Core capabilities
- Student CRUD with unique roll-number validation, search and class grouping.
- Subject catalogue with configurable maximum and pass marks.
- Named assessment mark entry with backend validation and upsert behaviour.
- Individual report cards with totals, normalized average, grade, pass/fail status and failed-subject visibility.
- Live dashboard metrics, grade distribution, subject averages and a top-five leaderboard.
- CSV import with validation and transaction rollback; CSV export for spreadsheet workflows.
- SQLite persistence, foreign keys, uniqueness constraints and indexed student-mark lookups.

## Stack
Python 3.10+, Flask, SQLite, server-rendered HTML, responsive CSS, vanilla JavaScript and pytest.

## Run locally
```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000. The SQLite database is created automatically at `instance/gradepilot.sqlite3`.

## Tests
```bash
pytest -q
```
GitHub Actions runs the API regression suite on pushes and pull requests to `main` across Python 3.10, 3.11, 3.12 and 3.13. A separate Chromium/Playwright job exercises first-run account creation, student management, marks, reports, CSV export, mobile layout and sign-out.

## CSV import format
Required headers: `roll_number,full_name,subject,score`. Optional headers: `class_name,assessment`. Unknown subjects are created with default maximum marks of 100 and pass marks of 35. Every score is validated against its subject maximum. An invalid row rolls back the entire import batch.

## Grading policy
The average is the arithmetic mean of recorded assessment percentages, allowing subjects with different maximum marks to be compared. Grade boundaries: A+ (90+), A (80–89.99), B (70–79.99), C (60–69.99), D (50–59.99), F (below 50). A student passes only when every recorded mark meets that subject's pass threshold. Missing marks are pending, not silently treated as zero.

These are transparent project defaults; adjust them to match an institution's official policy before operational use.

## Security notes\n- API responses include baseline Content Security Policy, frame, MIME-sniffing and referrer headers.\n- CSV exports prefix potentially executable spreadsheet formula cells to reduce CSV formula injection risk.\n- CSV imports are validated as a transaction; a bad row rolls back the complete batch.\n- Request bodies are limited to 2 MB. SQLite foreign keys and a 5-second busy timeout are enabled.\n- No login is implemented. Keep the service bound to localhost for coursework demonstrations; do not deploy publicly with real or sensitive records.\n\n## First-run administrator setup\n1. Install dependencies with `pip install -r requirements.txt`.\n2. Start locally with `python app.py`.\n3. Open `http://127.0.0.1:5000` and create the first administrator account. Use a unique password with at least 12 characters.\n4. Sign in with that account. The API is protected by the signed session and CSRF token; `/health` and `/auth/status` are the only public data-free status endpoints.\n5. To sign out, use the workspace **Sign out** control.\n\n## API
| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Service health |
| GET | `/api/dashboard` | Live class metrics |
| GET/POST | `/api/students` | Search/list and create students |
| PUT/DELETE | `/api/students/{id}` | Update or delete a student |
| GET | `/api/students/{id}/report` | Student report |
| PUT | `/api/students/{id}/marks` | Save named assessment marks |
| GET/POST | `/api/subjects` | List and create subjects |
| PUT/DELETE | `/api/subjects/{id}` | Update or delete subjects |
| GET | `/api/export.csv` | Export marks |
| POST | `/api/import.csv` | Import CSV multipart upload |

## Deployment and data safety
Use a persistent disk for `instance/gradepilot.sqlite3`; ephemeral container filesystems lose the database on redeploy. Run with Gunicorn (`gunicorn app:app`) and set a strong secret key if session features are added. This project now includes a single-administrator account flow, hashed passwords, signed HttpOnly/SameSite sessions, CSRF validation for state-changing requests, baseline browser security headers, a 2 MB request limit, SQLite foreign-key enforcement and a busy timeout. On first launch, create the administrator account from the setup screen using a unique username and a password of at least 12 characters. There is no public registration or password-reset flow. Protect the initial setup URL during first deployment: do not expose an unclaimed instance to the internet before the owner has created the administrator account. Set a unique high-entropy `GRADEPILOT_SECRET_KEY` and `COOKIE_SECURE=1` when served over HTTPS. Use a persistent disk for the SQLite database and maintain encrypted backups. The application has not undergone an independent penetration test; do not use it for sensitive institutional records without an organizational security and privacy review.

## Structure
```text
app.py                    Flask app factory, SQLite schema and API
templates/index.html      Responsive workspace and browser interactions
tests/test_api.py         API and workflow tests
.github/workflows/ci.yml  Automated test workflow
requirements.txt          Runtime and test dependencies
Procfile                  Gunicorn start command
```

## Author
Lingesh S · B.E. CSE (Artificial Intelligence & Machine Learning)
