"""Transactional SQLite persistence for CVMS."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL,
 password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('ADMIN','BURSAR','TEACHER','CLERK')),
 active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS academic_years (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, starts_on TEXT NOT NULL, ends_on TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
 CHECK(starts_on < ends_on)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_year ON academic_years(active) WHERE active = 1;
CREATE TABLE IF NOT EXISTS terms (
 id INTEGER PRIMARY KEY, academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
 name TEXT NOT NULL, starts_on TEXT NOT NULL, ends_on TEXT NOT NULL, position INTEGER NOT NULL,
 UNIQUE(academic_year_id, name), UNIQUE(academic_year_id, position), CHECK(starts_on < ends_on)
);
CREATE TABLE IF NOT EXISTS classes (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, level INTEGER NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS learners (
 id INTEGER PRIMARY KEY, admission_no TEXT NOT NULL UNIQUE, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
 date_of_birth TEXT, gender TEXT CHECK(gender IN ('FEMALE','MALE','OTHER')), status TEXT NOT NULL DEFAULT 'ACTIVE'
 CHECK(status IN ('ACTIVE','INACTIVE','GRADUATED','WITHDRAWN')), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS parents (
 id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, phone TEXT, email TEXT UNIQUE, relationship TEXT
);
CREATE TABLE IF NOT EXISTS learner_parents (
 learner_id INTEGER NOT NULL REFERENCES learners(id), parent_id INTEGER NOT NULL REFERENCES parents(id),
 primary_contact INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(learner_id,parent_id)
);
CREATE TABLE IF NOT EXISTS enrolments (
 id INTEGER PRIMARY KEY, learner_id INTEGER NOT NULL REFERENCES learners(id), academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
 class_id INTEGER NOT NULL REFERENCES classes(id), enrolled_on TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE'
 CHECK(status IN ('ACTIVE','TRANSFERRED','WITHDRAWN','COMPLETED')), UNIQUE(learner_id, academic_year_id)
);
CREATE TABLE IF NOT EXISTS fee_structures (
 id INTEGER PRIMARY KEY, academic_year_id INTEGER NOT NULL REFERENCES academic_years(id), class_id INTEGER NOT NULL REFERENCES classes(id),
 term_id INTEGER REFERENCES terms(id), name TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
 active INTEGER NOT NULL DEFAULT 1, UNIQUE(academic_year_id,class_id,term_id,name)
);
CREATE TABLE IF NOT EXISTS fee_charges (
 id INTEGER PRIMARY KEY, learner_id INTEGER NOT NULL REFERENCES learners(id), academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
 term_id INTEGER REFERENCES terms(id), fee_structure_id INTEGER REFERENCES fee_structures(id), description TEXT NOT NULL,
 amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0), due_on TEXT, status TEXT NOT NULL DEFAULT 'POSTED'
 CHECK(status IN ('DRAFT','POSTED','VOID')), created_at TEXT NOT NULL, created_by INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS payments (
 id INTEGER PRIMARY KEY, receipt_no TEXT NOT NULL UNIQUE, learner_id INTEGER NOT NULL REFERENCES learners(id),
 academic_year_id INTEGER NOT NULL REFERENCES academic_years(id), term_id INTEGER REFERENCES terms(id),
 amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), paid_on TEXT NOT NULL, method TEXT NOT NULL
 CHECK(method IN ('CASH','BANK','MOBILE_MONEY','CARD')), reference TEXT, status TEXT NOT NULL DEFAULT 'POSTED'
 CHECK(status IN ('POSTED','VOID')), notes TEXT, received_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attendance (
 id INTEGER PRIMARY KEY, learner_id INTEGER NOT NULL REFERENCES learners(id), enrolment_id INTEGER NOT NULL REFERENCES enrolments(id),
 date TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('PRESENT','ABSENT','LATE','EXCUSED')),
 recorded_by INTEGER NOT NULL REFERENCES users(id), UNIQUE(learner_id,date)
);
CREATE TABLE IF NOT EXISTS subjects (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS assessments (
 id INTEGER PRIMARY KEY, academic_year_id INTEGER NOT NULL REFERENCES academic_years(id), term_id INTEGER REFERENCES terms(id),
 class_id INTEGER NOT NULL REFERENCES classes(id), subject_id INTEGER NOT NULL REFERENCES subjects(id), name TEXT NOT NULL,
 max_score REAL NOT NULL CHECK(max_score > 0), UNIQUE(academic_year_id,term_id,class_id,subject_id,name)
);
CREATE TABLE IF NOT EXISTS results (
 id INTEGER PRIMARY KEY, assessment_id INTEGER NOT NULL REFERENCES assessments(id), learner_id INTEGER NOT NULL REFERENCES learners(id),
 score REAL NOT NULL CHECK(score >= 0), comment TEXT, UNIQUE(assessment_id,learner_id)
);
CREATE TABLE IF NOT EXISTS staff (
 id INTEGER PRIMARY KEY, staff_no TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL, phone TEXT, email TEXT UNIQUE,
 role_title TEXT NOT NULL, hired_on TEXT, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS notifications (
 id INTEGER PRIMARY KEY, recipient_user_id INTEGER REFERENCES users(id), title TEXT NOT NULL, body TEXT NOT NULL,
 channel TEXT NOT NULL DEFAULT 'IN_APP', read_at TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
 id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id), action TEXT NOT NULL, entity TEXT NOT NULL, entity_id INTEGER,
 created_at TEXT NOT NULL, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_enrolment_class_year ON enrolments(academic_year_id,class_id);
CREATE INDEX IF NOT EXISTS idx_charge_learner_year ON fee_charges(learner_id,academic_year_id);
CREATE INDEX IF NOT EXISTS idx_payment_learner_year ON payments(learner_id,academic_year_id);
"""

def now() -> str:
    return datetime.now(UTC).isoformat()

class Database:
    def __init__(self, path: str | Path): self.path = str(path)
    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        try:
            yield con; con.commit()
        except Exception:
            con.rollback(); raise
        finally: con.close()
    def migrate(self) -> None:
        with self.connect() as con: con.executescript(SCHEMA)
    def one(self, sql: str, values: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self.connect() as con:
            row = con.execute(sql, values).fetchone(); return dict(row) if row else None
    def all(self, sql: str, values: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.connect() as con: return [dict(row) for row in con.execute(sql, values)]
    def execute(self, sql: str, values: tuple[Any, ...] = ()) -> int:
        with self.connect() as con:
            return con.execute(sql, values).lastrowid
    def transaction(self, work):
        with self.connect() as con: return work(con)

BALANCE_SQL = """
SELECT l.id, l.admission_no, l.first_name || ' ' || l.last_name AS learner_name,
 c.name AS class_name, COALESCE(ch.expected,0) AS total_fees,
 COALESCE(p.collected,0) AS total_paid, COALESCE(ch.expected,0)-COALESCE(p.collected,0) AS outstanding
FROM learners l JOIN enrolments e ON e.learner_id=l.id AND e.academic_year_id=?
JOIN classes c ON c.id=e.class_id
LEFT JOIN (SELECT learner_id, SUM(amount_cents) expected FROM fee_charges WHERE academic_year_id=? AND status='POSTED' GROUP BY learner_id) ch ON ch.learner_id=l.id
LEFT JOIN (SELECT learner_id, SUM(amount_cents) collected FROM payments WHERE academic_year_id=? AND status='POSTED' GROUP BY learner_id) p ON p.learner_id=l.id
"""
