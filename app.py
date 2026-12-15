import csv, io, os, sqlite3, secrets
from datetime import datetime, timedelta, timezone
from flask import Flask, g, jsonify, request, render_template, Response, session, redirect, url_for, render_template_string
from werkzeug.security import generate_password_hash, check_password_hash
from gradepilot_extensions import init_extensions
from student_portal import init_student_portal

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(DATABASE=os.environ.get("GRADEPILOT_DB", "instance/gradepilot.sqlite3"), MAX_CONTENT_LENGTH=2*1024*1024, SECRET_KEY=os.environ.get("GRADEPILOT_SECRET_KEY") or secrets.token_hex(32))
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE","0")=="1", PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
    if test_config: app.config.update(test_config)
    os.makedirs(os.path.dirname(app.config["DATABASE"]) or ".", exist_ok=True)
    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys=ON")
            g.db.execute("PRAGMA busy_timeout=5000")
        return g.db
    @app.before_request
    def require_auth_and_csrf():
        if app.config.get("AUTH_DISABLED"): return None
        if request.endpoint in {"health", "auth_status", "auth_setup", "auth_login", "static", "home", "student_portal.registration_form", "student_portal.register_student"} or request.path == "/register": return None
        if not session.get("user_id"):
            if request.path.startswith("/api/"): return jsonify(error="Authentication required."),401
            return redirect(url_for("home"))
        if request.method in {"POST","PUT","PATCH","DELETE"}:
            token=request.headers.get("X-CSRF-Token","")
            if not token or not secrets.compare_digest(token,session.get("csrf_token","")): return jsonify(error="CSRF validation failed."),400
        if session.get("role") == "teacher":
            path=request.path
            forbidden = path in {"/api/export.csv","/api/import.csv","/api/settings","/api/audit","/api/backup","/api/teachers"}
            forbidden = forbidden or (path.startswith("/api/subjects") and request.method != "GET")
            if forbidden: return jsonify(error="Administrator permission required."),403
            classes=[r["class_name"] for r in db().execute("SELECT class_name FROM teacher_classes WHERE user_id=?",(session["user_id"],)).fetchall()]
            if path == "/api/students" and request.method == "POST":
                if (request.get_json(silent=True) or {}).get("class_name","General") not in classes:
                    return jsonify(error="You are not assigned to this class."),403
            if path.startswith("/api/students/"):
                parts=path.strip("/").split("/")
                if len(parts)>=3 and parts[2].isdigit():
                    row=db().execute("SELECT class_name FROM students WHERE id=?",(int(parts[2]),)).fetchone()
                    if not row or row["class_name"] not in classes:
                        return jsonify(error="Student is outside your assigned classes."),403
                    if request.method == "PUT" and len(parts)==3:
                        new_class=(request.get_json(silent=True) or {}).get("class_name",row["class_name"])
                        if new_class not in classes: return jsonify(error="You are not assigned to this class."),403
        return None
    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
        response.headers.setdefault("Cache-Control", "no-store" if request.path.startswith("/api/") else "no-cache")
        return response
    @app.teardown_appcontext
    def close_db(_=None):
        conn = g.pop("db", None)
        if conn: conn.close()
    with app.app_context():
        db().executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, roll TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL, email TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL DEFAULT 'General');
        CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, max_marks REAL NOT NULL CHECK(max_marks>0 AND max_marks<=1000), pass_marks REAL NOT NULL CHECK(pass_marks>=0 AND pass_marks<=max_marks));
        CREATE TABLE IF NOT EXISTS marks(id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE, subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE, assessment TEXT NOT NULL, score REAL NOT NULL CHECK(score>=0), UNIQUE(student_id,subject_id,assessment));
        CREATE INDEX IF NOT EXISTS marks_student_idx ON marks(student_id);
        CREATE TABLE IF NOT EXISTS auth_login_attempts(
            username TEXT PRIMARY KEY COLLATE NOCASE,
            failures INTEGER NOT NULL DEFAULT 0,
            window_started TEXT NOT NULL,
            locked_until TEXT NOT NULL DEFAULT ''
        );
        """)
        db().commit()
    def text(value, field, limit=120, required=True):
        value = str(value or "").strip()
        if required and not value: raise ValueError(field + " is required.")
        if len(value)>limit: raise ValueError(field + " is too long.")
        return value
    def num(value, field, low=0, high=100):
        try: value=float(value)
        except (TypeError,ValueError): raise ValueError(field+" must be numeric.")
        if not low<=value<=high: raise ValueError(f"{field} must be between {low:g} and {high:g}.")
        return round(value,2)
    def body():
        data=request.get_json(silent=True)
        if not isinstance(data,dict): raise ValueError("A JSON object is required.")
        return data
    def grade(avg):
        for cutoff,label in [(90,"A+"),(80,"A"),(70,"B"),(60,"C"),(50,"D")]:
            if avg>=cutoff: return label
        return "F"
    def report(sid):
        student=db().execute("SELECT * FROM students WHERE id=?",(sid,)).fetchone()
        if not student: return None
        rows=db().execute("""SELECT s.id subject_id,s.name,s.max_marks,s.pass_marks,m.score,m.assessment FROM subjects s LEFT JOIN marks m ON m.subject_id=s.id AND m.student_id=? ORDER BY s.name,m.assessment""",(sid,)).fetchall()
        items=[]; scores=[]
        for row in rows:
            item=dict(row); item["score"]=None if row["score"] is None else float(row["score"])
            item["percentage"]=None if item["score"] is None else round(item["score"]/item["max_marks"]*100,2)
            item["status"]="Pending" if item["score"] is None else ("Pass" if item["score"]>=item["pass_marks"] else "Fail")
            items.append(item)
            if item["score"] is not None: scores.append(item)
        avg=round(sum(x["percentage"] for x in scores)/len(scores),2) if scores else 0
        failed=[x["name"] for x in scores if x["score"]<x["pass_marks"]]
        return {**dict(student),"subjects":items,"total":round(sum(x["score"] for x in scores),2),"average":avg,"grade":grade(avg) if scores else "—","result":"FAIL" if failed else ("PASS" if scores else "PENDING"),"failed_subjects":failed,"completed_subjects":len(scores)}
    def summary():
        if session.get("role") == "teacher":
            students=[report(r["id"]) for r in db().execute("SELECT id FROM students WHERE class_name IN (SELECT class_name FROM teacher_classes WHERE user_id=?)",(session["user_id"],)).fetchall()]
        else:
            students=[report(r["id"]) for r in db().execute("SELECT id FROM students").fetchall()]
        done=[s for s in students if s["completed_subjects"]]
        subjects=db().execute("SELECT * FROM subjects ORDER BY name").fetchall()
        passed=sum(s["result"]=="PASS" for s in done)
        stats=[]
        for sub in subjects:
            if session.get("role") == "teacher":
                values=db().execute("SELECT m.score FROM marks m JOIN students st ON st.id=m.student_id WHERE m.subject_id=? AND st.class_name IN (SELECT class_name FROM teacher_classes WHERE user_id=?)",(sub["id"],session["user_id"])).fetchall()
            else:
                values=db().execute("SELECT score FROM marks WHERE subject_id=?",(sub["id"],)).fetchall()
            vals=[float(v["score"])/sub["max_marks"]*100 for v in values]
            stats.append({"name":sub["name"],"average":round(sum(vals)/len(vals),1) if vals else 0,"entries":len(vals)})
        return {"students":len(students),"subjects":len(subjects),"assessed":len(done),"class_average":round(sum(s["average"] for s in done)/len(done),1) if done else 0,"pass_rate":round(passed/len(done)*100,1) if done else 0,"grades":{k:sum(s["grade"]==k for s in done) for k in ["A+","A","B","C","D","F"]},"leaderboard":sorted(done,key=lambda s:(-s["average"],s["name"].lower()))[:5],"subject_stats":stats}
    @app.errorhandler(ValueError)
    def bad_request(err): return jsonify(error=str(err)),400
    @app.errorhandler(404)
    def missing(err):
        if request.path.startswith("/api/"): return jsonify(error="Resource not found"),404
        return redirect(url_for("home"))
    @app.get("/")
    def home():
        if session.get("role") == "student": return redirect(url_for("student_portal.student_home"))
        if app.config.get("AUTH_DISABLED") or session.get("user_id"): return render_template("index.html", authenticated=True, csrf_token=session.get("csrf_token",""), role=session.get("role","admin"))
        count=db().execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        setup_token_required=bool(os.environ.get("GRADEPILOT_SETUP_TOKEN"))
        page="""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GradePilot sign in</title><style>body{font:15px system-ui;background:#f4f6fb;min-height:100vh;display:grid;place-items:center;color:#1d2940}.card{background:white;padding:36px;border-radius:16px;width:min(380px,calc(100% - 40px));box-shadow:0 20px 70px #18274418}label{display:block;margin:16px 0;font-size:12px}input{box-sizing:border-box;width:100%;padding:12px;margin-top:6px;border:1px solid #dfe4ed;border-radius:8px}button{width:100%;padding:12px;background:#596ce8;color:white;border:0;border-radius:8px;font-weight:700}#err{color:#b45353}</style></head><body><main class="card"><h1>GradePilot</h1><p>__INTRO__</p><form id="f"><label>Username<input id="u" required minlength="3" autocomplete="username"></label><label>Password<input id="p" type="password" required autocomplete="__AUTO__" __MIN__></label>__TOKENFIELD__<button>__BUTTON__</button></form><p><a href="/register">Student? Create an account</a></p><p id="err" role="alert"></p></main><script>const setup=__SETUP__;document.getElementById("f").onsubmit=async e=>{e.preventDefault();let r=await fetch(setup?"/auth/setup":"/auth/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({username:u.value,password:p.value,setup_token:document.getElementById("t")?.value||""})});let d=await r.json();if(!r.ok){err.textContent=d.error||"Unable to continue";return}location.href="/"};</script></body></html>"""
        page=page.replace("__INTRO__", "Create your administrator account to secure this workspace." if count==0 else "Sign in to your academic workspace.").replace("__AUTO__", "new-password" if count==0 else "current-password").replace("__MIN__", "minlength=12" if count==0 else "").replace("__BUTTON__", "Create secure account" if count==0 else "Sign in").replace("__TOKENFIELD__", '<label>One-time setup token<input id="t" type="password" required autocomplete="off"></label>' if count==0 and setup_token_required else "").replace("__SETUP__", "true" if count==0 else "false")
        return render_template_string(page)
    @app.get("/auth/status")
    def auth_status():
        count=db().execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        return jsonify(authenticated=bool(session.get("user_id")),needs_setup=count==0,username=session.get("username"))
    @app.post("/auth/setup")
    def auth_setup():
        if db().execute("SELECT COUNT(*) n FROM users").fetchone()["n"]: return jsonify(error="Initial setup is already complete."),409
        required_token=os.environ.get("GRADEPILOT_SETUP_TOKEN")
        if required_token and not secrets.compare_digest(str(body().get("setup_token") or ""),required_token): return jsonify(error="A valid one-time setup token is required."),403
        d=body(); username=text(d.get("username"),"Username",40); password=str(d.get("password") or "")
        if len(username)<3: raise ValueError("Username must contain at least 3 characters.")
        if len(password)<12: raise ValueError("Password must contain at least 12 characters.")
        db().execute("INSERT INTO users(username,password_hash) VALUES(?,?)",(username,generate_password_hash(password))); db().commit()
        user=db().execute("SELECT id FROM users WHERE username=?",(username,)).fetchone(); session.clear(); session.permanent=True; session["user_id"]=user["id"]; session["username"]=username; session["role"]="admin"; session["csrf_token"]=secrets.token_urlsafe(32)
        return jsonify(ok=True)
    @app.post("/auth/login")
    def auth_login():
        d=body(); username=text(d.get("username"),"Username",40)
        stamp=datetime.now(timezone.utc)
        attempt=db().execute("SELECT * FROM auth_login_attempts WHERE username=?",(username,)).fetchone()
        if attempt and attempt["locked_until"] and attempt["locked_until"] > stamp.isoformat():
            return jsonify(error="Too many sign-in attempts. Try again in 15 minutes."),429
        student_account=db().execute("SELECT * FROM student_accounts WHERE username=? COLLATE NOCASE",(username,)).fetchone()
        if student_account:
            if not check_password_hash(student_account["password_hash"],str(d.get("password") or "")):
                return jsonify(error="Invalid username or password."),401
            if student_account["status"] != "approved":
                return jsonify(error="Your account is awaiting teacher approval."),403
            session.clear(); session.permanent=True; session["user_id"]=student_account["id"]; session["student_account_id"]=student_account["id"]; session["username"]=student_account["username"]; session["role"]="student"; session["csrf_token"]=secrets.token_urlsafe(32)
            return jsonify(ok=True,role="student")
        user=db().execute("SELECT * FROM users WHERE username=?",(username,)).fetchone()
        if not user or not check_password_hash(user["password_hash"],str(d.get("password") or "")):
            failures=(attempt["failures"]+1) if attempt and (stamp-datetime.fromisoformat(attempt["window_started"])).total_seconds()<900 else 1
            locked=(stamp+timedelta(minutes=15)).isoformat() if failures>=5 else ""
            db().execute("INSERT INTO auth_login_attempts(username,failures,window_started,locked_until) VALUES(?,?,?,?) ON CONFLICT(username) DO UPDATE SET failures=excluded.failures,window_started=excluded.window_started,locked_until=excluded.locked_until",(username,failures,stamp.isoformat(),locked))
            db().commit()
            return jsonify(error="Invalid username or password."),401
        db().execute("DELETE FROM auth_login_attempts WHERE username=?",(username,)); db().commit()
        session.clear(); session.permanent=True; session["user_id"]=user["id"]; session["username"]=username; session["role"]=user["role"] if "role" in user.keys() else "admin"; session["csrf_token"]=secrets.token_urlsafe(32); return jsonify(ok=True,role=session["role"])
    @app.post("/auth/logout")
    def auth_logout(): session.clear(); return jsonify(ok=True)
    @app.get("/health")
    def health(): return jsonify(status="ok",service="GradePilot")
    @app.get("/api/dashboard")
    def dashboard(): return jsonify(summary())
    @app.get("/api/students")
    def students():
        q=request.args.get("q","").strip().lower()
        if session.get("role") == "teacher":
            rows=[report(r["id"]) for r in db().execute("SELECT id FROM students WHERE class_name IN (SELECT class_name FROM teacher_classes WHERE user_id=?) ORDER BY name",(session["user_id"],)).fetchall()]
        else:
            rows=[report(r["id"]) for r in db().execute("SELECT id FROM students ORDER BY name").fetchall()]
        return jsonify([s for s in rows if not q or q in s["name"].lower() or q in s["roll"].lower() or q in s["class_name"].lower()])
    @app.post("/api/students")
    def add_student():
        d=body(); roll=text(d.get("roll"),"Roll number",30); name=text(d.get("name"),"Name",100); email=text(d.get("email"),"Email",120,False); group=text(d.get("class_name","General"),"Class",60)
        if email and ("@" not in email or "." not in email.rsplit("@",1)[-1]): raise ValueError("Enter a valid email.")
        try:
            cur=db().execute("INSERT INTO students(roll,name,email,class_name) VALUES(?,?,?,?)",(roll,name,email,group)); db().commit()
        except sqlite3.IntegrityError: return jsonify(error="Roll number already exists."),409
        return jsonify(report(cur.lastrowid)),201
    @app.put("/api/students/<int:sid>")
    def edit_student(sid):
        d=body(); vals=(text(d.get("roll"),"Roll number",30),text(d.get("name"),"Name",100),text(d.get("email"),"Email",120,False),text(d.get("class_name","General"),"Class",60),sid)
        try: cur=db().execute("UPDATE students SET roll=?,name=?,email=?,class_name=? WHERE id=?",vals); db().commit()
        except sqlite3.IntegrityError: return jsonify(error="Roll number already exists."),409
        return (jsonify(report(sid)),200) if cur.rowcount else (jsonify(error="Student not found."),404)
    @app.delete("/api/students/<int:sid>")
    def delete_student(sid):
        cur=db().execute("DELETE FROM students WHERE id=?",(sid,)); db().commit()
        return (jsonify(deleted=True),200) if cur.rowcount else (jsonify(error="Student not found."),404)
    @app.get("/api/subjects")
    def subjects(): return jsonify([dict(r) for r in db().execute("SELECT * FROM subjects ORDER BY name")])
    @app.post("/api/subjects")
    def add_subject():
        d=body(); name=text(d.get("name"),"Subject",80); maximum=num(d.get("max_marks",100),"Maximum marks",1,1000); passing=num(d.get("pass_marks",35),"Pass marks",0,maximum)
        try: cur=db().execute("INSERT INTO subjects(name,max_marks,pass_marks) VALUES(?,?,?)",(name,maximum,passing)); db().commit()
        except sqlite3.IntegrityError: return jsonify(error="Subject already exists."),409
        return jsonify(dict(db().execute("SELECT * FROM subjects WHERE id=?",(cur.lastrowid,)).fetchone())),201
    @app.put("/api/subjects/<int:subid>")
    def edit_subject(subid):
        d=body(); name=text(d.get("name"),"Subject",80); maximum=num(d.get("max_marks",100),"Maximum marks",1,1000); passing=num(d.get("pass_marks",35),"Pass marks",0,maximum)
        try: cur=db().execute("UPDATE subjects SET name=?,max_marks=?,pass_marks=? WHERE id=?",(name,maximum,passing,subid)); db().commit()
        except sqlite3.IntegrityError: return jsonify(error="Subject already exists."),409
        return (jsonify(dict(db().execute("SELECT * FROM subjects WHERE id=?",(subid,)).fetchone())),200) if cur.rowcount else (jsonify(error="Subject not found."),404)
    @app.delete("/api/subjects/<int:subid>")
    def delete_subject(subid):
        cur=db().execute("DELETE FROM subjects WHERE id=?",(subid,)); db().commit()
        return (jsonify(deleted=True),200) if cur.rowcount else (jsonify(error="Subject not found."),404)
    @app.put("/api/students/<int:sid>/marks")
    def save_marks(sid):
        d=body(); entries=d.get("marks")
        if not isinstance(entries,list) or not entries: raise ValueError("At least one mark is required.")
        if not db().execute("SELECT id FROM students WHERE id=?",(sid,)).fetchone(): return jsonify(error="Student not found."),404
        assessment=text(d.get("assessment","Final"),"Assessment",60)
        try:
            for item in entries:
                if not isinstance(item,dict): raise ValueError("Invalid mark entry.")
                sub=db().execute("SELECT * FROM subjects WHERE id=?",(item.get("subject_id"),)).fetchone()
                if not sub: raise ValueError("Subject not found.")
                score=num(item.get("score"),"Score",0,sub["max_marks"])
                db().execute("""INSERT INTO marks(student_id,subject_id,assessment,score) VALUES(?,?,?,?) ON CONFLICT(student_id,subject_id,assessment) DO UPDATE SET score=excluded.score""",(sid,sub["id"],assessment,score))
            db().commit()
        except Exception:
            db().rollback(); raise
        return jsonify(report(sid))
    @app.get("/api/students/<int:sid>/report")
    def get_report(sid):
        result=report(sid)
        return (jsonify(result),200) if result else (jsonify(error="Student not found."),404)
    @app.get("/api/export.csv")
    def export_csv():
        out=io.StringIO(); w=csv.writer(out); w.writerow(["roll_number","full_name","class_name","subject","assessment","score","max_marks","percentage","status"])
        rows=db().execute("""SELECT st.roll,st.name,st.class_name,s.name,m.assessment,m.score,s.max_marks,s.pass_marks FROM marks m JOIN students st ON st.id=m.student_id JOIN subjects s ON s.id=m.subject_id ORDER BY st.name,s.name""")
        def safe_cell(value):
            value=str(value)
            return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
        for r in rows: w.writerow([safe_cell(r[0]),safe_cell(r[1]),safe_cell(r[2]),safe_cell(r[3]),safe_cell(r[4]),r[5],r[6],round(r[5]/r[6]*100,2),"Pass" if r[5]>=r[7] else "Fail"])
        return Response("\ufeff"+out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=gradepilot-results.csv"})
    @app.post("/api/import.csv")
    def import_csv():
        file=request.files.get("file")
        if not file: raise ValueError("Choose a CSV file.")
        try: reader=csv.DictReader(io.StringIO(file.read().decode("utf-8-sig")))
        except UnicodeDecodeError: raise ValueError("CSV must be UTF-8.")
        required={"roll_number","full_name","subject","score"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames): raise ValueError("Required columns: roll_number,full_name,subject,score.")
        count=0
        try:
            for row in reader:
                if not row or not any(str(value or "").strip() for value in row.values()):
                    continue
                roll=text(row.get("roll_number"),"Roll number",30); name=text(row.get("full_name"),"Name",100); group=text(row.get("class_name") or "General","Class",60); subname=text(row.get("subject"),"Subject",80)
                sub=db().execute("SELECT * FROM subjects WHERE name=? COLLATE NOCASE",(subname,)).fetchone()
                if not sub:
                    cur=db().execute("INSERT INTO subjects(name,max_marks,pass_marks) VALUES(?,100,35)",(subname,)); sub=db().execute("SELECT * FROM subjects WHERE id=?",(cur.lastrowid,)).fetchone()
                student=db().execute("SELECT * FROM students WHERE roll=? COLLATE NOCASE",(roll,)).fetchone()
                if not student:
                    cur=db().execute("INSERT INTO students(roll,name,class_name) VALUES(?,?,?)",(roll,name,group)); student=db().execute("SELECT * FROM students WHERE id=?",(cur.lastrowid,)).fetchone()
                score=num(row.get("score"),"Score",0,sub["max_marks"]); assessment=text(row.get("assessment") or "Final","Assessment",60)
                db().execute("INSERT INTO marks(student_id,subject_id,assessment,score) VALUES(?,?,?,?) ON CONFLICT(student_id,subject_id,assessment) DO UPDATE SET score=excluded.score",(student["id"],sub["id"],assessment,score)); count+=1
            if count == 0:
                raise ValueError("The CSV contains no data rows.")
            db().commit()
        except Exception: db().rollback(); raise
        return jsonify(imported_rows=count)
    init_extensions(app, db, text, num, body)
    init_student_portal(app, db, body, text)
    return app

app=create_app()
if __name__=="__main__": app.run(host="127.0.0.1",port=5000,debug=False)