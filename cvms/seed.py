from __future__ import annotations
from .db import Database, now
from .security import hash_password

CLASSES = ["Playgroup", "KG 1", "KG 2", "Grade 1", "Grade 2", "Grade 3", "Grade 4", "Grade 5", "Grade 6"]

def seed(db: Database) -> None:
    if db.one("SELECT id FROM users LIMIT 1"): return
    def work(con):
        admin = con.execute("INSERT INTO users(email,full_name,password_hash,role,created_at) VALUES(?,?,?,?,?)", ("admin@cvms.school","CVMS Administrator",hash_password("ChangeMe!2026"),"ADMIN",now())).lastrowid
        year = con.execute("INSERT INTO academic_years(name,starts_on,ends_on,active,created_at) VALUES(?,?,?,?,?)", ("2026/2027","2026-09-01","2027-07-31",1,now())).lastrowid
        for position, name in enumerate(("Term 1","Term 2","Term 3"),1):
            dates=[("2026-09-01","2026-12-18"),("2027-01-11","2027-04-09"),("2027-04-26","2027-07-31")][position-1]
            con.execute("INSERT INTO terms(academic_year_id,name,starts_on,ends_on,position) VALUES(?,?,?,?,?)",(year,name,*dates,position))
        for level, name in enumerate(CLASSES,1): con.execute("INSERT INTO classes(name,level) VALUES(?,?)",(name,level))
        con.execute("INSERT INTO audit_events(user_id,action,entity,entity_id,created_at,detail) VALUES(?,?,?,?,?,?)",(admin,"SEED","academic_years",year,now(),"Initial CVMS 2026/2027 setup"))
    db.transaction(work)
