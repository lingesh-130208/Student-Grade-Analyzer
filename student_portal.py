"""Student self-registration, teacher approval and private student portal."""
import sqlite3
from flask import Blueprint, jsonify, request, session, render_template_string
from werkzeug.security import generate_password_hash, check_password_hash


def init_student_portal(app, db, body, text):
    bp = Blueprint("student_portal", __name__)

    with app.app_context():
        db().executescript("""
        CREATE TABLE IF NOT EXISTS student_accounts (
            id INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            email TEXT NOT NULL COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            approved_at TEXT,
            approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS student_accounts_status_idx ON student_accounts(status);
        """)
        db().commit()

    @bp.before_app_request
    def enforce_student_scope():
        if session.get("role") != "student":
            return None
        if request.endpoint in {"home", "auth_login", "auth_logout", "static", "student_portal.student_home"}:
            return None
        if request.path.startswith("/api/student/"):
            return None
        if request.path.startswith("/api/") or request.path.startswith("/teacher/"):
            return jsonify(error="Students can access only their own academic records."), 403
        return None

    @bp.get("/register")
    def registration_form():
        return render_template_string(REGISTRATION_PAGE)

    @bp.post("/auth/register")
    def register_student():
        d = body()
        name = text(d.get("name"), "Full name", 100)
        roll = text(d.get("roll"), "Roll number", 30)
        email = text(d.get("email"), "Email", 120).lower()
        username = text(d.get("username") or roll, "Username", 40)
        password = str(d.get("password") or "")
        if len(password) < 12:
            return jsonify(error="Password must contain at least 12 characters."), 400
        if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
            return jsonify(error="Enter a valid email address."), 400
        student = db().execute(
            "SELECT id,name,roll,email FROM students WHERE roll=? COLLATE NOCASE", (roll,)
        ).fetchone()
        if not student or student["name"].strip().casefold() != name.casefold():
            return jsonify(error="We could not match that name and roll number. Contact your teacher to verify your student record."), 400
        if db().execute("SELECT id FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone():
            return jsonify(error="That username is unavailable."), 409
        if not student["email"]:
            return jsonify(error="Your teacher must add your email to the student record before you can register."), 400
        if student["email"].strip().casefold() != email:
            return jsonify(error="The email does not match the email on your student record. Contact your teacher."), 400
        try:
            db().execute(
                """INSERT INTO student_accounts(student_id,username,email,password_hash,status)
                   VALUES(?,?,?,?, 'pending')""",
                (student["id"], username, email, generate_password_hash(password)),
            )
            db().commit()
        except sqlite3.IntegrityError:
            db().rollback()
            return jsonify(error="An account already exists for this roll number or username."), 409
        return jsonify(message="Registration submitted. Your teacher must approve your account before you can sign in."), 201

    @bp.get("/api/student-registrations")
    def pending_registrations():
        if session.get("role") != "admin":
            return jsonify(error="Teacher permission required."), 403
        rows = db().execute("""
            SELECT a.id,a.username,a.email,a.status,a.created_at,s.name,s.roll,s.class_name
            FROM student_accounts a JOIN students s ON s.id=a.student_id
            WHERE a.status='pending' ORDER BY a.created_at
        """).fetchall()
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/student-registrations/<int:account_id>/approve")
    def approve_registration(account_id):
        if session.get("role") != "admin":
            return jsonify(error="Teacher permission required."), 403
        cur = db().execute("""
            UPDATE student_accounts SET status='approved',approved_at=CURRENT_TIMESTAMP,approved_by=?
            WHERE id=? AND status='pending'
        """, (session.get("user_id"), account_id))
        db().commit()
        if not cur.rowcount:
            return jsonify(error="Pending registration not found."), 404
        return jsonify(approved=True)

    @bp.delete("/api/student-registrations/<int:account_id>")
    def reject_registration(account_id):
        if session.get("role") != "admin":
            return jsonify(error="Teacher permission required."), 403
        cur = db().execute("DELETE FROM student_accounts WHERE id=? AND status='pending'", (account_id,))
        db().commit()
        if not cur.rowcount:
            return jsonify(error="Pending registration not found."), 404
        return jsonify(rejected=True)

    @bp.get("/api/student/me")
    def student_profile():
        if session.get("role") != "student":
            return jsonify(error="Student login required."), 403
        row = db().execute("""
            SELECT s.id,s.name,s.roll,s.email,s.class_name,a.username
            FROM student_accounts a JOIN students s ON s.id=a.student_id
            WHERE a.id=?
        """, (session.get("student_account_id"),)).fetchone()
        return jsonify(dict(row)) if row else (jsonify(error="Student account not found."), 404)

    @bp.get("/api/student/report")
    def student_report():
        if session.get("role") != "student":
            return jsonify(error="Student login required."), 403
        row = db().execute("""
            SELECT s.id,s.name,s.roll,s.email,s.class_name
            FROM student_accounts a JOIN students s ON s.id=a.student_id
            WHERE a.id=? AND a.status='approved'
        """, (session.get("student_account_id"),)).fetchone()
        if not row:
            return jsonify(error="Student account not found."), 404
        student_id = row["id"]
        marks = db().execute("""
            SELECT sub.name AS subject,sub.max_marks,sub.pass_marks,m.assessment,m.score
            FROM subjects sub LEFT JOIN marks m ON m.subject_id=sub.id AND m.student_id=?
            ORDER BY sub.name,m.assessment
        """, (student_id,)).fetchall()
        entries = []
        percentages = []
        failed = False
        for mark in marks:
            item = dict(mark)
            item["percentage"] = round(float(item["score"]) / item["max_marks"] * 100, 2) if item["score"] is not None else None
            item["status"] = "Pending" if item["score"] is None else ("Pass" if item["score"] >= item["pass_marks"] else "Fail")
            if item["score"] is not None:
                percentages.append(item["percentage"])
                failed = failed or item["score"] < item["pass_marks"]
            entries.append(item)
        average = round(sum(percentages) / len(percentages), 2) if percentages else 0
        grade = next((g for cutoff, g in [(90,"A+"),(80,"A"),(70,"B"),(60,"C"),(50,"D")] if average >= cutoff), "F") if percentages else "—"
        return jsonify(student=dict(row), subjects=entries, average=average, grade=grade,
                        result="FAIL" if failed else ("PASS" if percentages else "PENDING"),
                        completed_subjects=len(percentages))

    @bp.get("/student")
    def student_home():
        if session.get("role") != "student":
            return jsonify(error="Student login required."), 403
        return render_template_string(STUDENT_PAGE, csrf_token=session.get("csrf_token", ""))

    @bp.get("/teacher/registrations")
    def registrations_page():
        if session.get("role") != "admin":
            return jsonify(error="Teacher permission required."), 403
        return render_template_string(REGISTRATIONS_PAGE, csrf_token=session.get("csrf_token", ""))

    app.register_blueprint(bp)


STUDENT_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GradePilot · Student Portal</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0b0e16;color:#f3f5fb;font:14px Inter,system-ui,sans-serif}.wrap{max-width:1080px;margin:auto;padding:28px 20px}.top{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #30394b;padding-bottom:18px}.brand{font-size:23px;font-weight:800}.brand span{color:#a99cff}.muted{color:#a2aabd}.btn{background:#29243f;color:#fff;border:1px solid #554a82;border-radius:8px;padding:10px 14px;cursor:pointer}.hero{padding:28px 0}.hero h1{font-size:30px;margin:0 0 8px}.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}.card{background:#171c29;border:1px solid #30394b;border-radius:12px;padding:19px}.card small{color:#a2aabd}.card strong{display:block;font-size:27px;margin-top:9px}.table{overflow:auto;margin-top:18px}table{width:100%;border-collapse:collapse;min-width:560px}th,td{text-align:left;padding:14px;border-bottom:1px solid #30394b}th{color:#a2aabd;background:#202637;font-size:11px}td{color:#dce1eb}.tag{padding:4px 8px;border-radius:6px;background:#29243f;color:#c7bbff;font-size:11px}.pass{background:#173b35;color:#91e0c5}.fail{background:#45252d;color:#ffadb3}.pending{background:#423622;color:#f0cc85}@media(max-width:650px){.metrics{grid-template-columns:1fr}.hero h1{font-size:24px}}
</style></head><body><main class="wrap"><header class="top"><div class="brand">✦ Grade<span>Pilot</span> <small class="muted">STUDENT PORTAL</small></div><button class="btn" onclick="logout()">Sign out</button></header><section class="hero"><p class="muted">YOUR ACADEMIC PROFILE</p><h1 id="name">Loading your dashboard…</h1><p class="muted" id="identity"></p></section><section class="metrics"><article class="card"><small>Overall average</small><strong id="average">—</strong></article><article class="card"><small>Current grade</small><strong id="grade">—</strong></article><article class="card"><small>Overall result</small><strong id="result">—</strong></article></section><article class="card table"><h2>Subject-wise marks</h2><p class="muted">Only marks recorded by your teacher are shown here.</p><table><thead><tr><th>SUBJECT</th><th>ASSESSMENT</th><th>SCORE</th><th>PERFORMANCE</th><th>STATUS</th></tr></thead><tbody id="rows"><tr><td colspan="5">Loading…</td></tr></tbody></table></article></main>
<script>
async function get(url){const r=await fetch(url);const d=await r.json();if(!r.ok)throw Error(d.error||"Unable to load data");return d}
async function logout(){await fetch("/auth/logout",{method:"POST",headers:{"X-CSRF-Token":"{{ csrf_token }}"}});location.href="/"}
(async()=>{try{const d=await get("/api/student/report");document.getElementById("name").textContent="Welcome, "+d.student.name;document.getElementById("identity").textContent=d.student.roll+" · "+d.student.class_name;document.getElementById("average").textContent=d.average+"%";document.getElementById("grade").textContent=d.grade;document.getElementById("result").textContent=d.result;document.getElementById("rows").innerHTML=d.subjects.map(x=>'<tr><td>'+safe(x.subject)+'</td><td>'+safe(x.assessment||"—")+'</td><td>'+(x.score===null?"Pending":x.score+" / "+x.max_marks)+'</td><td>'+(x.percentage===null?"—":x.percentage+"%")+'</td><td><span class="tag '+x.status.toLowerCase()+'">'+x.status+'</span></td></tr>').join("")||'<tr><td colspan="5">No subjects have been configured yet.</td></tr>'}catch(e){document.getElementById("name").textContent=e.message}})();
function safe(s){return String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
</script></body></html>"""

REGISTRATION_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GradePilot · Student registration</title><style>body{font:15px system-ui;background:#0b0e16;color:#f3f5fb;min-height:100vh;display:grid;place-items:center;margin:0}.card{width:min(440px,calc(100% - 32px));background:#171c29;border:1px solid #30394b;border-radius:14px;padding:28px}label{display:block;margin:13px 0;color:#a2aabd;font-size:12px}input{display:block;width:100%;box-sizing:border-box;margin-top:6px;padding:11px;border:1px solid #394356;border-radius:8px;background:#111725;color:white}button{width:100%;padding:12px;border:0;border-radius:8px;background:#7968df;color:white;font-weight:700;cursor:pointer}a{color:#b9adff}#msg{line-height:1.5;color:#b9e8d0}</style></head><body><main class="card"><h1>✦ GradePilot</h1><p>Student account registration</p><form id="f"><label>Full name<input id="name" required maxlength="100"></label><label>Roll number<input id="roll" required maxlength="30"></label><label>Email<input id="email" type="email" required maxlength="120"></label><label>Username (optional)<input id="username" maxlength="40" placeholder="Defaults to your roll number"></label><label>Password (minimum 12 characters)<input id="password" type="password" required minlength="12"></label><button>Create student account</button></form><p id="msg" role="status"></p><p><a href="/">Back to sign in</a></p></main><script>document.getElementById("f").onsubmit=async e=>{e.preventDefault();const payload={name:document.getElementById("name").value,roll:document.getElementById("roll").value,email:document.getElementById("email").value,username:document.getElementById("username").value,password:document.getElementById("password").value};const r=await fetch("/auth/register",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});const d=await r.json();document.getElementById("msg").textContent=d.message||d.error||"Unable to register";if(r.ok)document.getElementById("f").reset()}</script></body></html>"""

REGISTRATIONS_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GradePilot · Student approvals</title><style>body{margin:0;background:#0b0e16;color:#f3f5fb;font:14px system-ui}.wrap{max-width:1000px;margin:auto;padding:28px 20px}.card{background:#171c29;border:1px solid #30394b;border-radius:12px;padding:20px}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:13px;border-bottom:1px solid #30394b}th{color:#a2aabd}button{padding:8px 12px;border-radius:7px;border:1px solid #554a82;background:#29243f;color:white;cursor:pointer}.approve{background:#173b35;border-color:#347b64}a{color:#b9adff}.muted{color:#a2aabd}</style></head><body><main class="wrap"><p><a href="/">← Back to GradePilot</a></p><h1>Student registration approvals</h1><p class="muted">Verify the student identity against your records before approving access.</p><section class="card"><div id="list">Loading…</div></section></main><script>async function load(){const r=await fetch("/api/student-registrations");const d=await r.json();if(!r.ok){list.textContent=d.error;return}list.innerHTML=d.length?'<table><thead><tr><th>STUDENT</th><th>ROLL</th><th>CLASS</th><th>EMAIL</th><th>REGISTERED</th><th>ACTION</th></tr></thead><tbody>'+d.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.roll)+'</td><td>'+esc(x.class_name)+'</td><td>'+esc(x.email)+'</td><td>'+esc(x.created_at)+'</td><td><button class="approve" onclick="act('+x.id+',true)">Approve</button> <button onclick="act('+x.id+',false)">Reject</button></td></tr>').join("")+'</tbody></table>':'<p class="muted">No pending registrations.</p>'}async function act(id,yes){if(!confirm(yes?'Approve this student account?':'Reject and remove this registration?'))return;const r=await fetch('/api/student-registrations/'+id+(yes?'/approve':''),{method:yes?'POST':'DELETE',headers:{'X-CSRF-Token':'{{ csrf_token }}'}});const d=await r.json();if(!r.ok)alert(d.error||'Action failed');load()}function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}load()</script></body></html>"""
