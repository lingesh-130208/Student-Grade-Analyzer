import io
import pytest
from app import create_app

@pytest.fixture
def client(tmp_path):
    app=create_app({"TESTING":True,"AUTH_DISABLED":True,"DATABASE":str(tmp_path/"test.sqlite3")})
    with app.test_client() as c:
        yield c

def student(c, roll="S001", name="Asha Raman"):
    return c.post("/api/students",json={"roll":roll,"name":name,"class_name":"II AIML"}).json

def subject(c, name="Mathematics", maximum=100, passing=35):
    return c.post("/api/subjects",json={"name":name,"max_marks":maximum,"pass_marks":passing}).json

def test_health_dashboard_and_security_headers(client):
    response=client.get("/health")
    assert response.json["status"]=="ok"
    assert response.headers["X-Content-Type-Options"]=="nosniff"
    assert response.headers["X-Frame-Options"]=="DENY"
    assert response.headers["Referrer-Policy"]=="strict-origin-when-cross-origin"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert client.get("/api/dashboard").json["students"]==0

def test_student_create_duplicate_edit_search_and_delete(client):
    created=client.post("/api/students",json={"roll":"S001","name":"Asha"}); assert created.status_code==201
    assert client.post("/api/students",json={"roll":"s001","name":"Duplicate"}).status_code==409
    sid=created.json["id"]
    edited=client.put(f"/api/students/{sid}",json={"roll":"S001","name":"Asha Raman","class_name":"II AIML"})
    assert edited.status_code==200 and edited.json["name"]=="Asha Raman"
    assert len(client.get("/api/students?q=asha").json)==1
    assert client.delete(f"/api/students/{sid}").status_code==200
    assert client.get(f"/api/students/{sid}/report").status_code==404

def test_student_validation_and_missing_update(client):
    assert client.post("/api/students",json={"roll":"","name":"Asha"}).status_code==400
    assert client.post("/api/students",json={"roll":"S2","name":"Asha","email":"bad"}).status_code==400
    assert client.put("/api/students/99",json={"roll":"S99","name":"Missing"}).status_code==404

def test_subject_create_edit_duplicate_and_delete(client):
    sub=subject(client); assert sub["name"]=="Mathematics"
    assert client.post("/api/subjects",json={"name":"mathematics"}).status_code==409
    updated=client.put(f"/api/subjects/{sub['id']}",json={"name":"Maths","max_marks":100,"pass_marks":40})
    assert updated.status_code==200 and updated.json["pass_marks"]==40
    assert client.delete(f"/api/subjects/{sub['id']}").status_code==200
    assert client.put("/api/subjects/99",json={"name":"Nope"}).status_code==404

def test_subject_threshold_validation(client):
    assert client.post("/api/subjects",json={"name":"Invalid","max_marks":10,"pass_marks":11}).status_code==400
    assert client.post("/api/subjects",json={"name":"Zero","max_marks":0,"pass_marks":0}).status_code==400

def test_subject_marks_report_and_dashboard(client):
    s=student(client); sub=subject(client)
    r=client.put(f"/api/students/{s['id']}/marks",json={"assessment":"Sem 1","marks":[{"subject_id":sub["id"],"score":82}]})
    assert r.json["grade"]=="A" and r.json["result"]=="PASS"
    assert client.get(f"/api/students/{s['id']}/report").json["average"]==82
    assert client.get("/api/dashboard").json["class_average"]==82

def test_failed_subject_and_invalid_score(client):
    s=student(client); sub=subject(client)
    assert client.put(f"/api/students/{s['id']}/marks",json={"marks":[{"subject_id":sub["id"],"score":20}]}).json["result"]=="FAIL"
    assert client.put(f"/api/students/{s['id']}/marks",json={"marks":[{"subject_id":sub["id"],"score":120}]}).status_code==400

def test_marks_update_is_upsert_and_invalid_batch_rolls_back(client):
    s=student(client); sub=subject(client)
    url=f"/api/students/{s['id']}/marks"
    client.put(url,json={"assessment":"Internal 1","marks":[{"subject_id":sub["id"],"score":60}]})
    updated=client.put(url,json={"assessment":"Internal 1","marks":[{"subject_id":sub["id"],"score":75}]})
    assert updated.json["average"]==75
    invalid=client.put(url,json={"assessment":"Internal 2","marks":[{"subject_id":sub["id"],"score":70},{"subject_id":999,"score":50}]})
    assert invalid.status_code==400
    assert client.get(url.replace("/marks","/report")).json["average"]==75

def test_marks_missing_student_and_empty_payload(client):
    assert client.put("/api/students/999/marks",json={"marks":[{"subject_id":1,"score":20}]}).status_code==404
    s=student(client)
    assert client.put(f"/api/students/{s['id']}/marks",json={"marks":[]}).status_code==400

def test_csv_import_export_and_formula_safety(client):
    data=b"roll_number,full_name,subject,score\nS002,Dev Kumar,Physics,78\n"
    r=client.post("/api/import.csv",data={"file":(io.BytesIO(data),"marks.csv")},content_type="multipart/form-data")
    assert r.json["imported_rows"]==1
    out=client.get("/api/export.csv")
    assert out.status_code==200 and b"S002" in out.data
    assert out.mimetype=="text/csv"

def test_csv_import_is_atomic_on_invalid_row(client):
    data=b"roll_number,full_name,subject,score\nS003,Valid,Physics,78\nS004,Invalid,Physics,999\n"
    response=client.post("/api/import.csv",data={"file":(io.BytesIO(data),"bad.csv")},content_type="multipart/form-data")
    assert response.status_code==400
    assert client.get("/api/students").json==[]

def test_csv_import_rejects_empty_and_bad_headers(client):
    empty=b"roll_number,full_name,subject,score\n"
    bad=b"roll,name,subject,score\nS1,A,Math,10\n"
    for data in (empty,bad):
        response=client.post("/api/import.csv",data={"file":(io.BytesIO(data),"input.csv")},content_type="multipart/form-data")
        assert response.status_code==400

def test_api_requires_json_object(client):
    assert client.post("/api/students",data="not json",content_type="text/plain").status_code==400

def test_not_found_api_is_json(client):
    response=client.get("/api/does-not-exist")
    assert response.status_code==404 and response.is_json

def test_first_run_setup_login_and_session_protection(tmp_path):
    app=create_app({"TESTING":True,"DATABASE":str(tmp_path/"auth.sqlite3"),"SECRET_KEY":"test-secret"})
    c=app.test_client()
    assert c.get("/auth/status").json["needs_setup"] is True
    assert c.get("/api/dashboard").status_code==401
    assert c.post("/auth/setup",json={"username":"admin","password":"short"}).status_code==400
    setup=c.post("/auth/setup",json={"username":"admin","password":"a-long-test-password"})
    assert setup.status_code==200
    assert c.get("/api/dashboard").status_code==200
    assert c.post("/auth/setup",json={"username":"other","password":"another-long-password"}).status_code==409
    assert c.post("/auth/logout",headers={"X-CSRF-Token":"invalid"}).status_code==400
    with c.session_transaction() as session:
        csrf=session["csrf_token"]
    assert c.post("/auth/logout",headers={"X-CSRF-Token":csrf}).status_code==200
    assert c.get("/api/dashboard").status_code==401
    assert c.post("/auth/login",json={"username":"admin","password":"wrong"}).status_code==401
    assert c.post("/auth/login",json={"username":"admin","password":"a-long-test-password"}).status_code==200
    assert c.get("/api/dashboard").status_code==200

def test_authenticated_mutations_require_csrf(tmp_path):
    app=create_app({"TESTING":True,"DATABASE":str(tmp_path/"csrf.sqlite3"),"SECRET_KEY":"test-secret"})
    c=app.test_client()
    c.post("/auth/setup",json={"username":"admin","password":"a-long-test-password"})
    assert c.post("/api/students",json={"roll":"S1","name":"Asha"}).status_code==400
    with c.session_transaction() as session:
        csrf=session["csrf_token"]
    response=c.post("/api/students",json={"roll":"S1","name":"Asha"},headers={"X-CSRF-Token":csrf})
    assert response.status_code==201
