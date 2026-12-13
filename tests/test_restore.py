import sqlite3

from scripts.restore_backup import restore


def make_database(path, student_name):
    conn = sqlite3.connect(path)
    conn.executescript("""
    CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT);
    CREATE TABLE students(id INTEGER PRIMARY KEY, roll TEXT, name TEXT, email TEXT, class_name TEXT);
    CREATE TABLE subjects(id INTEGER PRIMARY KEY, name TEXT, max_marks REAL, pass_marks REAL);
    CREATE TABLE marks(id INTEGER PRIMARY KEY, student_id INTEGER, subject_id INTEGER, assessment TEXT, score REAL);
    """)
    conn.execute("INSERT INTO students(roll,name,email,class_name) VALUES('R1',?,'','II AIML')", (student_name,))
    conn.commit()
    conn.close()


def test_restore_validates_backup_and_preserves_previous_database(tmp_path):
    target = tmp_path / "gradepilot.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    make_database(target, "Current")
    make_database(backup, "Restored")

    previous = restore(target, backup)

    conn = sqlite3.connect(target)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT name FROM students").fetchone()[0] == "Restored"
    finally:
        conn.close()
    assert previous.exists()
    old = sqlite3.connect(previous)
    try:
        assert old.execute("SELECT name FROM students").fetchone()[0] == "Current"
    finally:
        old.close()


def test_restore_rejects_invalid_backup_without_touching_target(tmp_path):
    target = tmp_path / "gradepilot.sqlite3"
    backup = tmp_path / "bad.sqlite3"
    make_database(target, "Keep")
    sqlite3.connect(backup).close()

    try:
        restore(target, backup)
        assert False, "Expected backup validation to fail"
    except ValueError:
        pass

    conn = sqlite3.connect(target)
    try:
        assert conn.execute("SELECT name FROM students").fetchone()[0] == "Keep"
    finally:
        conn.close()
