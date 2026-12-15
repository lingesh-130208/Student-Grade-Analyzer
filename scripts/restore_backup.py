"""Safely restore a GradePilot SQLite backup while the application is stopped.

Example:
    python scripts/restore_backup.py --database instance/gradepilot.sqlite3 --backup /secure/gradepilot-backup.sqlite3

The script validates the source, creates a verified pre-restore backup, writes a
staging database in the destination directory, and atomically replaces the target.
Stop every GradePilot web worker before running it.
"""
import argparse
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path


REQUIRED_TABLES = {"users", "students", "subjects", "marks"}


def validate_database(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise ValueError(f"SQLite integrity check failed: {result}")
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        missing = REQUIRED_TABLES - tables
        if missing:
            raise ValueError("Backup is missing required tables: " + ", ".join(sorted(missing)))
    finally:
        conn.close()


def restore(database: Path, backup: Path) -> Path:
    database = database.resolve()
    backup = backup.resolve()
    if not backup.is_file():
        raise FileNotFoundError(f"Backup not found: {backup}")
    if database == backup:
        raise ValueError("The backup and target database must be different files.")
    database.parent.mkdir(parents=True, exist_ok=True)
    validate_database(backup)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    pre_restore = database.with_name(database.name + f".pre-restore-{timestamp}.sqlite3")
    if database.exists():
        source = sqlite3.connect(str(database))
        destination = sqlite3.connect(str(pre_restore))
        try:
            source.backup(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Could not verify the pre-restore backup.")
        finally:
            destination.close()
            source.close()

    fd, staging_name = tempfile.mkstemp(
        prefix=database.name + ".restore-", suffix=".sqlite3", dir=str(database.parent)
    )
    os.close(fd)
    staging = Path(staging_name)
    try:
        source = sqlite3.connect(str(backup))
        destination = sqlite3.connect(str(staging))
        try:
            source.backup(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Restored staging database failed integrity check.")
        finally:
            destination.close()
            source.close()
        validate_database(staging)
        os.replace(staging, database)
    finally:
        if staging.exists():
            staging.unlink()
    return pre_restore


def main() -> None:
    parser = argparse.ArgumentParser(description="Restore a verified GradePilot SQLite backup.")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--backup", required=True, type=Path)
    args = parser.parse_args()
    saved = restore(args.database, args.backup)
    print("Restore completed and passed SQLite integrity validation.")
    if saved.exists():
        print(f"Previous database preserved at: {saved}")


if __name__ == "__main__":
    main()
