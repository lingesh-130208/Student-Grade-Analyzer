import csv, io, os, sqlite3
from flask import Flask, g, jsonify, request, render_template, Response

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(DATABASE=os.environ.get("GRADEPILOT_DB", "instance/gradepilot.sqlite3"), MAX_CONTENT_LENGTH=2*1024*1024, SECRET_KEY=os.environ.get("GRADEPILOT_SECRET_KEY", "local-development-only"))
    if test_config: app.config.update(test_config)
    os.makedirs(os.path.dirname(app.config["DATABASE"]) or ".", exist_ok=True)
    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys=ON")
            g.db.execute("PRAGMA busy_timeout=5000")
        return g.db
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
        CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, roll TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL, email TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL DEFAULT 'General');
        CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, max_marks REAL NOT NULL CHECK(max_marks>0 AND max_marks<=1000), pass_marks REAL NOT NULL CHECK(pass_marks>=0 AND pass_marks<=max_marks));
        CREATE TABLE IF NOT EXISTS marks(id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE, subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE, assessment TEXT NOT NULL, score REAL NOT NULL CHECK(score>=0), UNIQUE(student_id,subject_id,assessment));
        CREATE INDEX IF NOT EXISTS marks_student_idx ON marks(student_id);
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
        students=[report(r["id"]) for r in db().execute("SELECT id FROM students").fetchall()]
        done=[s for s in students if s["completed_subjects"]]
        subjects=db().execute("SELECT * FROM subjects ORDER BY name").fetchall()
        passed=sum(s["result"]=="PASS" for s in done)
        stats=[]
        for sub in subjects:
            values=db().execute("SELECT score FROM marks WHERE subject_id=?",(sub["id"],)).fetchall()
            vals=[float(v["score"])/sub["max_marks"]*100 for v in values]
            stats.append({"name":sub["name"],"average":round(sum(vals)/len(vals),1) if vals else 0,"entries":len(vals)})
        return {"students":len(students),"subjects":len(subjects),"assessed":len(done),"class_average":round(sum(s["average"] for s in done)/len(done),1) if done else 0,"pass_rate":round(passed/len(done)*100,1) if done else 0,"grades":{k:sum(s["grade"]==k for s in done) for k in ["A+","A","B","C","D","F"]},"leaderboard":sorted(done,key=lambda s:(-s["average"],s["name"].lower()))[:5],"subject_stats":stats}
    @app.errorhandler(ValueError)
    def bad_request(err): return jsonify(error=str(err)),400
    @app.errorhandler(404)
    def missing(err):
        if request.path.startswith("/api/"): return jsonify(error="Resource not found"),404
        return render_template("index.html")
    @app.get("/")
    def home(): return render_template("index.html")
    @app.get("/health")
    def health(): return jsonify(status="ok",service="GradePilot")
    @app.get("/api/dashboard")
    def dashboard(): return jsonify(summary())
    @app.get("/api/students")
    def students():
        q=request.args.get("q","").strip().lower()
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
    return app

app=create_app()
if __name__=="__main__": app.run(host="127.0.0.1",port=5000,debug=True)
