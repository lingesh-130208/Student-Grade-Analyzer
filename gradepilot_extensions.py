"""Incremental GradePilot features: assessment scheduling, workspace settings, audit events and DB backup."""
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from flask import Blueprint, abort, current_app, g, jsonify, request, send_file, session
from werkzeug.security import generate_password_hash


def init_extensions(app, db, text, num, body):
    bp = Blueprint("gradepilot_extensions", __name__)

    with app.app_context():
        conn = db()
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS assessments (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            class_name TEXT NOT NULL DEFAULT 'General',
            due_at TEXT NOT NULL,
            reminder_at TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'scheduled'
                CHECK(status IN ('scheduled','in_progress','completed','cancelled')),
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS assessments_due_idx ON assessments(due_at);
        CREATE TABLE IF NOT EXISTS workspace_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY,
            actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL DEFAULT '',
            details_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS audit_created_idx ON audit_log(created_at DESC);
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'admin'")
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS teacher_classes (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            class_name TEXT NOT NULL,
            PRIMARY KEY(user_id, class_name)
        );
        CREATE TABLE IF NOT EXISTS assessment_reminder_dismissals (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
            dismissed_at TEXT NOT NULL,
            PRIMARY KEY(user_id, assessment_id)
        );
        """)
        conn.commit()

    def now():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def schedule_datetime(value, field, required=True):
        value = text(value, field, 40, required)
        if not value:
            return ""
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(field + " must be a valid ISO date/time.")
        return value

    def audit(action, entity_type, entity_id="", details=None):
        db().execute(
            "INSERT INTO audit_log(actor_id,action,entity_type,entity_id,details_json,created_at) VALUES(?,?,?,?,?,?)",
            (session.get("user_id"), action, entity_type, str(entity_id),
             json.dumps(details or {}, ensure_ascii=False, sort_keys=True), now()),
        )
        db().commit()

    def require_admin():
        if session.get("role", "admin") != "admin":
            return jsonify(error="Administrator permission required."), 403
        return None

    def assigned_classes(user_id=None):
        user_id = user_id or session.get("user_id")
        return [r["class_name"] for r in db().execute(
            "SELECT class_name FROM teacher_classes WHERE user_id=? ORDER BY class_name", (user_id,)
        ).fetchall()]

    @bp.get("/api/teachers")
    def list_teachers():
        denied = require_admin()
        if denied: return denied
        rows = db().execute("""
            SELECT u.id,u.username,u.role,
                   GROUP_CONCAT(tc.class_name, ', ') AS classes
            FROM users u LEFT JOIN teacher_classes tc ON tc.user_id=u.id
            WHERE u.role='teacher' GROUP BY u.id ORDER BY u.username
        """).fetchall()
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/teachers")
    def create_teacher():
        denied = require_admin()
        if denied: return denied
        d = body()
        username = text(d.get("username"), "Username", 40)
        password = str(d.get("password") or "")
        classes = d.get("classes")
        if len(username) < 3: raise ValueError("Username must contain at least 3 characters.")
        if len(password) < 12: raise ValueError("Teacher password must contain at least 12 characters.")
        if not isinstance(classes, list) or not classes:
            raise ValueError("Assign at least one class to this teacher.")
        clean_classes = sorted({text(x, "Class", 60) for x in classes})
        try:
            cur = db().execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,'teacher')",
                               (username, generate_password_hash(password)))
            for class_name in clean_classes:
                db().execute("INSERT INTO teacher_classes(user_id,class_name) VALUES(?,?)", (cur.lastrowid, class_name))
            db().commit()
        except sqlite3.IntegrityError:
            db().rollback()
            return jsonify(error="Username already exists."), 409
        audit("create", "teacher", cur.lastrowid, {"username": username, "classes": clean_classes})
        return jsonify(id=cur.lastrowid, username=username, role="teacher", classes=clean_classes), 201

    @bp.put("/api/teachers/<int:teacher_id>")
    def update_teacher(teacher_id):
        denied = require_admin()
        if denied: return denied
        old = db().execute("SELECT id,username,role FROM users WHERE id=? AND role='teacher'", (teacher_id,)).fetchone()
        if not old: return jsonify(error="Teacher not found."), 404
        d = body()
        classes = d.get("classes")
        if not isinstance(classes, list) or not classes:
            raise ValueError("Assign at least one class to this teacher.")
        clean_classes = sorted({text(x, "Class", 60) for x in classes})
        password = str(d.get("password") or "")
        if password and len(password) < 12:
            raise ValueError("Teacher password must contain at least 12 characters.")
        db().execute("DELETE FROM teacher_classes WHERE user_id=?", (teacher_id,))
        for class_name in clean_classes:
            db().execute("INSERT INTO teacher_classes(user_id,class_name) VALUES(?,?)", (teacher_id,class_name))
        if password:
            db().execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password),teacher_id))
        db().commit()
        audit("update", "teacher", teacher_id, {"classes": clean_classes, "password_reset": bool(password)})
        return jsonify(id=teacher_id, username=old["username"], role="teacher", classes=clean_classes)

    @bp.delete("/api/teachers/<int:teacher_id>")
    def delete_teacher(teacher_id):
        denied = require_admin()
        if denied: return denied
        old = db().execute("SELECT id,username FROM users WHERE id=? AND role='teacher'", (teacher_id,)).fetchone()
        if not old: return jsonify(error="Teacher not found."), 404
        db().execute("DELETE FROM users WHERE id=?", (teacher_id,))
        db().commit()
        audit("delete", "teacher", teacher_id, {"username": old["username"]})
        return jsonify(deleted=True)

    @bp.get("/api/assessments")
    def list_assessments():
        if session.get("role") == "teacher":
            classes = assigned_classes()
            if not classes: return jsonify([])
            marks = ",".join("?" for _ in classes)
            rows = db().execute(f"""
            SELECT a.*, s.name AS subject_name FROM assessments a
            LEFT JOIN subjects s ON s.id=a.subject_id
            WHERE a.class_name IN ({marks}) ORDER BY a.due_at, a.id
        """, classes).fetchall()
        else:
            rows = db().execute("""
                SELECT a.*, s.name AS subject_name FROM assessments a
                LEFT JOIN subjects s ON s.id=a.subject_id ORDER BY a.due_at, a.id
            """).fetchall()
        return jsonify([dict(row) for row in rows])

    @bp.post("/api/assessments")
    def create_assessment():
        d = body()
        title = text(d.get("title"), "Assessment title", 100)
        class_name = text(d.get("class_name", "General"), "Class", 60)
        if session.get("role") == "teacher" and class_name not in assigned_classes():
            return jsonify(error="You are not assigned to this class."), 403
        due_at = schedule_datetime(d.get("due_at"), "Due date")
        reminder_at = schedule_datetime(d.get("reminder_at", ""), "Reminder date", False)
        status = text(d.get("status", "scheduled"), "Status", 20)
        if status not in {"scheduled", "in_progress", "completed", "cancelled"}:
            raise ValueError("Invalid assessment status.")
        subject_id = d.get("subject_id")
        if subject_id in ("", None):
            subject_id = None
        elif not db().execute("SELECT id FROM subjects WHERE id=?", (subject_id,)).fetchone():
            raise ValueError("Subject not found.")
        stamp = now()
        cur = db().execute("""
            INSERT INTO assessments(title,subject_id,class_name,due_at,reminder_at,status,created_by,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (title, subject_id, class_name, due_at, reminder_at, status, session.get("user_id"), stamp, stamp))
        db().commit()
        audit("create", "assessment", cur.lastrowid, {"title": title, "class_name": class_name, "due_at": due_at})
        row = db().execute("SELECT * FROM assessments WHERE id=?", (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201

    @bp.put("/api/assessments/<int:assessment_id>")
    def update_assessment(assessment_id):
        old = db().execute("SELECT * FROM assessments WHERE id=?", (assessment_id,)).fetchone()
        if not old:
            return jsonify(error="Assessment not found."), 404
        if session.get("role") == "teacher" and old["class_name"] not in assigned_classes():
            return jsonify(error="You are not assigned to this class."), 403
        d = body()
        title = text(d.get("title", old["title"]), "Assessment title", 100)
        class_name = text(d.get("class_name", old["class_name"]), "Class", 60)
        if session.get("role") == "teacher" and class_name not in assigned_classes():
            return jsonify(error="You are not assigned to the target class."), 403
        due_at = schedule_datetime(d.get("due_at", old["due_at"]), "Due date")
        reminder_at = schedule_datetime(d.get("reminder_at", old["reminder_at"]), "Reminder date", False)
        status = text(d.get("status", old["status"]), "Status", 20)
        if status not in {"scheduled", "in_progress", "completed", "cancelled"}:
            raise ValueError("Invalid assessment status.")
        subject_id = d.get("subject_id", old["subject_id"])
        if subject_id in ("", None):
            subject_id = None
        elif not db().execute("SELECT id FROM subjects WHERE id=?", (subject_id,)).fetchone():
            raise ValueError("Subject not found.")
        db().execute("""
            UPDATE assessments SET title=?,subject_id=?,class_name=?,due_at=?,reminder_at=?,status=?,updated_at=?
            WHERE id=?
        """, (title, subject_id, class_name, due_at, reminder_at, status, now(), assessment_id))
        db().commit()
        audit("update", "assessment", assessment_id,
              {"before": dict(old), "after": {"title": title, "class_name": class_name, "due_at": due_at, "status": status}})
        return jsonify(dict(db().execute("SELECT * FROM assessments WHERE id=?", (assessment_id,)).fetchone()))

    @bp.delete("/api/assessments/<int:assessment_id>")
    def delete_assessment(assessment_id):
        old = db().execute("SELECT * FROM assessments WHERE id=?", (assessment_id,)).fetchone()
        if not old:
            return jsonify(error="Assessment not found."), 404
        if session.get("role") == "teacher" and old["class_name"] not in assigned_classes():
            return jsonify(error="You are not assigned to this class."), 403
        db().execute("DELETE FROM assessments WHERE id=?", (assessment_id,))
        db().commit()
        audit("delete", "assessment", assessment_id, {"before": dict(old)})
        return jsonify(deleted=True)

    @bp.get("/api/reminders")
    def list_reminders():
        rows = db().execute(
            "SELECT a.id,a.title,a.class_name,a.due_at,a.reminder_at FROM assessments a "
            "WHERE a.status IN (?,?) AND a.reminder_at<>? AND a.reminder_at<=? AND a.due_at>=? "
            "AND NOT EXISTS (SELECT 1 FROM assessment_reminder_dismissals d WHERE d.user_id=? AND d.assessment_id=a.id) ORDER BY a.due_at",
            ("scheduled","in_progress","",now(),now(),session.get("user_id"))
        ).fetchall()
        if session.get("role") == "teacher":
            allowed = set(assigned_classes())
            rows = [r for r in rows if r["class_name"] in allowed]
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/reminders/<int:assessment_id>/dismiss")
    def dismiss_reminder(assessment_id):
        row = db().execute("SELECT class_name FROM assessments WHERE id=?", (assessment_id,)).fetchone()
        if not row: return jsonify(error="Assessment not found."), 404
        if session.get("role") == "teacher" and row["class_name"] not in assigned_classes():
            return jsonify(error="You are not assigned to this class."), 403
        db().execute(
            "INSERT INTO assessment_reminder_dismissals(user_id,assessment_id,dismissed_at) VALUES(?,?,?) "
            "ON CONFLICT(user_id,assessment_id) DO UPDATE SET dismissed_at=excluded.dismissed_at",
            (session.get("user_id"), assessment_id, now())
        )
        db().commit()
        audit("dismiss", "assessment_reminder", assessment_id, {"class_name": row["class_name"]})
        return jsonify(dismissed=True)
    @bp.get("/api/settings")
    def get_settings():
        rows = db().execute("SELECT setting_key,setting_value,updated_at FROM workspace_settings ORDER BY setting_key").fetchall()
        return jsonify({row["setting_key"]: row["setting_value"] for row in rows})

    @bp.put("/api/settings")
    def update_settings():
        denied = require_admin()
        if denied: return denied
        d = body()
        allowed = {"school_name": 120, "academic_year": 20, "term_name": 40, "default_class": 60}
        if not d:
            raise ValueError("Provide at least one setting.")
        unknown = set(d) - set(allowed)
        if unknown:
            raise ValueError("Unsupported setting: " + sorted(unknown)[0])
        stamp = now()
        before = {}
        after = {}
        for key, value in d.items():
            val = text(value, key.replace("_", " ").title(), allowed[key])
            row = db().execute("SELECT setting_value FROM workspace_settings WHERE setting_key=?", (key,)).fetchone()
            before[key] = row["setting_value"] if row else None
            after[key] = val
            db().execute("""
                INSERT INTO workspace_settings(setting_key,setting_value,updated_by,updated_at) VALUES(?,?,?,?)
                ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value,
                    updated_by=excluded.updated_by,updated_at=excluded.updated_at
            """, (key, val, session.get("user_id"), stamp))
        db().commit()
        audit("update", "workspace_settings", "workspace", {"before": before, "after": after})
        return jsonify(after)

    @bp.get("/api/audit")
    def get_audit():
        denied = require_admin()
        if denied: return denied
        try:
            limit = min(max(int(request.args.get("limit", 50)), 1), 200)
            before_id = int(request.args.get("before_id", 2**63 - 1))
        except ValueError:
            raise ValueError("Audit pagination values must be integers.")
        rows = db().execute("""
            SELECT a.id,a.actor_id,u.username,a.action,a.entity_type,a.entity_id,a.details_json,a.created_at
            FROM audit_log a LEFT JOIN users u ON u.id=a.actor_id
            WHERE a.id < ? ORDER BY a.id DESC LIMIT ?
        """, (before_id, limit)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("details_json"))
            result.append(item)
        return jsonify(result)

    @bp.get("/api/backup")
    def download_backup():
        denied = require_admin()
        if denied: return denied
        source = db()
        fd, path = tempfile.mkstemp(prefix="gradepilot-backup-", suffix=".sqlite3")
        os.close(fd)
        try:
            destination = sqlite3.connect(path)
            try:
                source.backup(destination)
                check = destination.execute("PRAGMA integrity_check").fetchone()[0]
                if check != "ok":
                    raise RuntimeError("Backup integrity check failed.")
            finally:
                destination.close()
            response = send_file(path, as_attachment=True, download_name="gradepilot-backup.sqlite3",
                                 mimetype="application/vnd.sqlite3", max_age=0)
            response.call_on_close(lambda: os.path.exists(path) and os.remove(path))
            return response
        except Exception:
            if os.path.exists(path):
                os.remove(path)
            raise

    @app.before_request
    def capture_legacy_audit_snapshot():
        if not request.path.startswith("/api/") or request.method not in {"POST","PUT","PATCH","DELETE"}:
            return None
        if request.path.startswith(("/api/assessments", "/api/settings", "/api/teachers")):
            return None
        snapshot = {}
        parts = request.path.strip("/").split("/")
        if len(parts) >= 3 and parts[2].isdigit():
            entity_id = int(parts[2])
            if parts[1] == "students":
                row = db().execute("SELECT * FROM students WHERE id=?", (entity_id,)).fetchone()
                if row: snapshot["before"] = dict(row)
                if len(parts) > 3 and parts[3] == "marks":
                    assessment = (request.get_json(silent=True) or {}).get("assessment", "Final")
                    marks = db().execute("SELECT subject_id,score FROM marks WHERE student_id=? AND assessment=?", (entity_id,assessment)).fetchall()
                    snapshot["marks_before"] = [dict(r) for r in marks]
            elif parts[1] == "subjects":
                row = db().execute("SELECT * FROM subjects WHERE id=?", (entity_id,)).fetchone()
                if row: snapshot["before"] = dict(row)
        g.gradepilot_audit_snapshot = snapshot
        return None

    @app.after_request
    def audit_legacy_mutations(response):
        if (request.path.startswith("/api/") and request.method in {"POST","PUT","PATCH","DELETE"}
                and response.status_code < 400
                and not request.path.startswith(("/api/assessments", "/api/settings", "/api/teachers"))):
            path = request.path.strip("/").split("/")
            entity = path[1] if len(path) > 1 else "api"
            entity_id = path[2] if len(path) > 2 and path[2].isdigit() else ""
            payload = request.get_json(silent=True)
            safe_payload = payload if isinstance(payload, dict) else {}
            details = {"request": safe_payload, "snapshot": getattr(g, "gradepilot_audit_snapshot", {})}
            if request.path == "/api/import.csv" and response.is_json:
                details = {"result": response.get_json(silent=True)}
            db().execute(
                "INSERT INTO audit_log(actor_id,action,entity_type,entity_id,details_json,created_at) VALUES(?,?,?,?,?,?)",
                (session.get("user_id"), request.method.lower(), entity, entity_id,
                 json.dumps(details, ensure_ascii=False, sort_keys=True), now()),
            )
            db().commit()
        return response

    app.register_blueprint(bp)
