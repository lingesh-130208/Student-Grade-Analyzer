import io
import pytest
from app import create_app

@pytest.fixture
def client(tmp_path):
    app=create_app({"TESTING":True,"DATABASE":str(tmp_path/"test.sqlite3")})
    with app.test_client() as c: yield c

def student(c): return c.post("/api/students",json={"roll":"S001","name":"Asha Raman","class_name":"II AIML"}).json
def subject(c): return c.post("/api/subjects",json={"name":"Mathematics","max_marks":100,"pass_marks":35}).json

def test_health_dashboard(client):
    assert client.get("/health").json["status"]=="ok"
    assert client.get("/api/dashboard").json["students"]==0

def test_student_create_duplicate_and_delete(client):
    assert client.post("/api/students",json={"roll":"S001","name":"Asha"}).status_code==201
    assert client.post("/api/students",json={"roll":"S001","name":"Duplicate"}).status_code==409
    assert client.delete("/api/students/1").status_code==200
    assert client.get("/api/students/1/report").status_code==404

def test_subject_marks_report_and_dashboard(client):
    s=student(client); sub=subject(client)
    r=client.put(f"/api/students/{s['id']}/marks",json={"assessment":"Sem 1","marks":[{"subject_id":sub["id"],"score":82}]})
    assert r.json["grade"]=="A" and r.json["result"]=="PASS"
    assert client.get("/api/dashboard").json["class_average"]==82

def test_failed_subject_and_invalid_score(client):
    s=student(client); sub=subject(client)
    assert client.put(f"/api/students/{s['id']}/marks",json={"marks":[{"subject_id":sub["id"],"score":20}]}).json["result"]=="FAIL"
    assert client.put(f"/api/students/{s['id']}/marks",json={"marks":[{"subject_id":sub["id"],"score":120}]}).status_code==400

def test_csv_import_export(client):
    data=b"roll_number,full_name,subject,score\nS002,Dev Kumar,Physics,78\n"
    r=client.post("/api/import.csv",data={"file":(io.BytesIO(data),"marks.csv")},content_type="multipart/form-data")
    assert r.json["imported_rows"]==1
    out=client.get("/api/export.csv")
    assert out.status_code==200 and b"S002" in out.data
