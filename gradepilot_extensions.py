"""Incremental GradePilot features: assessment scheduling, workspace settings, audit events and DB backup."""
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from flask import Blueprint, current_app, g, jsonify, request, send_file, session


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
        conn.commit()

    def now():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def audit(action, entity_type, entity_id="", details=None):
        db().execute(
            "INSERT INTO audit_log(actor_id,action,entity_type,entity_id,details_json,created_at) VALUES(?,?,?,?,?,?)",
            (session.get("user_id"), action, entity_type, str(entity_id),
             json.dumps(details or {}, ensure_ascii=False, sort_keys=True), now()),
        )
        db().commit()

    @bp.get("/api/assessments")
    def list_assessments():
        rows = db().execute("""
            SELECT a.*, s.name AS subject_name FROM assessments a
            LEFT JOIN subjects s ON s.id=a.subject_id
            ORDER BY a.due_at, a.id
        """).fetchall()
        return jsonify([dict(row) for row in rows])

    @bp.post("/api/assessments")
    def create_assessment():
        d = body()
        title = text(d.get("title"), "Assessment title", 100)
        class_name = text(d.get("class_name", "General"), "Class", 60)
        due_at = text(d.get("due_at"), "Due date", 40)
        reminder_at = text(d.get("reminder_at", ""), "Reminder date", 40, False)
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
        d = body()
        title = text(d.get("title", old["title"]), "Assessment title", 100)
        class_name = text(d.get("class_name", old["class_name"]), "Class", 60)
        due_at = text(d.get("due_at", old["due_at"]), "Due date", 40)
        reminder_at = text(d.get("reminder_at", old["reminder_at"]), "Reminder date", 40, False)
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
        db().execute("DELETE FROM assessments WHERE id=?", (assessment_id,))
        db().commit()
        audit("delete", "assessment", assessment_id, {"before": dict(old)})
        return jsonify(deleted=True)

    @bp.get("/api/settings")
    def get_settings():
        rows = db().execute("SELECT setting_key,setting_value,updated_at FROM workspace_settings ORDER BY setting_key").fetchall()
        return jsonify({row["setting_key"]: row["setting_value"] for row in rows})

    @bp.put("/api/settings")
    def update_settings():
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

    app.register_blueprint(bp)
