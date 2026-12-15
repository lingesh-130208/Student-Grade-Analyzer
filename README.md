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

## Security notes

- API responses include baseline Content Security Policy, frame, MIME-sniffing and referrer headers.
- CSV exports prefix potentially executable spreadsheet formula cells to reduce CSV formula injection risk.
- CSV imports are validated as a transaction; a bad row rolls back the complete batch.
- Request bodies are limited to 2 MB. SQLite foreign keys and a 5-second busy timeout are enabled.
- The initial account is an administrator. Administrators can create teacher accounts and assign one or more classes; teacher access to student records, marks, assessments and dashboard metrics is scoped to assigned classes.
- The application has not undergone an independent penetration test; do not use it for sensitive institutional records without an organizational security and privacy review.

## First-run administrator setup\n1. Install dependencies with `pip install -r requirements.txt`.\n2. Start locally with `python app.py`.\n3. Open `http://127.0.0.1:5000` and create the first administrator account. Use a unique password with at least 12 characters.\n4. Sign in with that account. The API is protected by the signed session and CSRF token; `/health` and `/auth/status` are the only public data-free status endpoints.\n5. To sign out, use the workspace **Sign out** control.\n\n## API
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

## Administration API additions (development branch)

The teacher-platform branch adds:
- Assessment schedule records with class, optional subject, due date, reminder timestamp and workflow status.
- Editable workspace metadata (school name, academic year, term and default class).
- Audit events for assessment, workspace settings, teacher administration, student, subject, marks and CSV mutations.
- In-app assessment reminders with per-user dismissal.
- Teacher accounts with class-level authorization and an eight-hour session lifetime.
- Login lockout after five failed attempts in the active 15-minute window.
- A SQLite backup download endpoint that uses SQLite's online backup API and checks `PRAGMA integrity_check` before serving the snapshot.

Additional endpoints:
| Method | Endpoint | Purpose |
|---|---|---|
| GET/POST | `/api/assessments` | List and schedule assessments |
| PUT/DELETE | `/api/assessments/{id}` | Update or delete a scheduled assessment |
| GET/PUT | `/api/settings` | Read and update supported workspace settings |
| GET | `/api/audit` | Read recent audit events |
| GET | `/api/backup` | Download a verified SQLite snapshot |

Reminder notifications are in-app only; no email, SMS or push delivery provider is configured. The restore utility validates the backup, preserves the current database as a pre-restore copy, stages the restored database and atomically replaces the target. Stop every web worker before running it. Off-site encrypted retention still needs to be configured operationally. These features require a security/privacy review before real institutional records are used.

## Backup and restore operations

Download a database snapshot from **Settings → Database backup**. Store it encrypted in a separate, access-controlled location.

To restore a snapshot, stop every GradePilot web worker first, then run:

```bash
python scripts/restore_backup.py --database /data/gradepilot.sqlite3 --backup /secure/gradepilot-backup.sqlite3
```

The restore utility checks SQLite integrity and required tables, creates a verified pre-restore copy of the current database, restores into a staging file, validates the staging file, and atomically replaces the target. Verify the application and records before restarting normal traffic. Never run a restore against a database that is actively being written.

## Teacher account administration

An administrator can create teacher accounts under **Settings → Teacher accounts & class access**. Assign exact class names, matching the class names on student records. Teachers can access only their assigned classes; administrator-only actions include workspace settings, teacher management, audit history, CSV import/export and database backup. Teachers can update student marks and schedule assessments only for their assigned classes.

Teachers use the regular GradePilot sign-in page. Administrators should distribute temporary credentials securely and reset them when needed. There is no public teacher self-registration.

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


## Student portal and account approvals (development branch)

Students can register at `/register` using the exact name, roll number and email already stored in the teacher-managed student directory. Registration is pending until the administrator approves it at `/teacher/registrations`. The student login uses the registered username (or roll number if no username was supplied) and password. Pending and rejected registrations cannot sign in.

Student accounts are linked to one existing student record; students cannot create or edit roster records. The student portal at `/student` exposes only that linked student's subject marks, assessment scores, average, grade and result. Server-side role checks prevent student sessions from accessing teacher APIs or other students' records. The teacher must add a student's email to the roster before registration so that registration can be matched against the stored identity.

This is a development feature and must pass CI, privacy/security review and the documented backup/restore release checks before production deployment.
