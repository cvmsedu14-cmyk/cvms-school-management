"""CVMS WSGI application. No framework dependency; suitable behind a production WSGI server."""
from __future__ import annotations
import json, os, re, sqlite3
from datetime import date
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server
from .db import BALANCE_SQL, Database, now
from .seed import seed
from .security import hash_password, issue_session, read_session, verify_password

ROOT = Path(__file__).parent.parent
DB = Database(os.environ.get("CVMS_DATABASE", str(ROOT / "data" / "cvms.sqlite3")))
ROLES = {"ADMIN", "BURSAR", "TEACHER", "CLERK"}

def initialize() -> None:
    """Create the configured durable data location and apply idempotent schema setup."""
    Path(DB.path).parent.mkdir(parents=True, exist_ok=True)
    DB.migrate()
    seed(DB)

def payload(environ):
    try:
        length=int(environ.get("CONTENT_LENGTH") or 0); return json.loads(environ["wsgi.input"].read(length) or b"{}")
    except (ValueError, json.JSONDecodeError): raise ValueError("Request body must be valid JSON")
def send(start, status, data, headers=()):
    body=json.dumps(data, default=str).encode(); start(f"{status.value} {status.phrase}", [("Content-Type","application/json; charset=utf-8"),("Content-Length",str(len(body))),*headers]); return [body]
def cookies(environ): return dict(pair.strip().split("=",1) for pair in environ.get("HTTP_COOKIE","").split(";") if "=" in pair)
def user(environ): return read_session(cookies(environ).get("cvms_session"))
def require(environ, allowed=ROLES):
    actor=user(environ)
    if not actor: raise PermissionError("Sign in required")
    if actor["role"] not in allowed: raise PermissionError("Your role cannot perform this action")
    return actor
def need(data, *fields):
    missing=[f for f in fields if data.get(f) in (None, "")]
    if missing: raise ValueError("Required: " + ", ".join(missing))
def active_year():
    row=DB.one("SELECT * FROM academic_years WHERE active=1")
    if not row: raise ValueError("No active academic year configured")
    return row
def audit(actor, action, entity, entity_id, detail=""):
    DB.execute("INSERT INTO audit_events(user_id,action,entity,entity_id,created_at,detail) VALUES(?,?,?,?,?,?)",(actor["sub"],action,entity,entity_id,now(),detail))
def money(v): return int(round(float(v)*100))

def api(environ, method, path):
    if path == "/api/auth/login" and method == "POST":
        data=payload(environ); need(data,"email","password")
        account=DB.one("SELECT * FROM users WHERE email=? AND active=1",(data["email"].lower(),))
        if not account or not verify_password(data["password"],account["password_hash"]): raise PermissionError("Invalid email or password")
        token=issue_session(account); return send_response(HTTPStatus.OK,{"user": {k:account[k] for k in ("id","email","full_name","role")}},[("Set-Cookie",f"cvms_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800")])
    if path == "/api/auth/logout" and method == "POST": return send_response(HTTPStatus.OK,{"ok":True},[("Set-Cookie","cvms_session=; HttpOnly; Path=/; Max-Age=0")])
    if path == "/api/me":
        actor=require(environ); return {"user":DB.one("SELECT id,email,full_name,role FROM users WHERE id=?",(actor["sub"],))}
    if path == "/api/me/password" and method == "POST":
        actor=require(environ); data=payload(environ); need(data,"current_password","new_password")
        if len(data["new_password"]) < 12: raise ValueError("New password must contain at least 12 characters")
        account=DB.one("SELECT * FROM users WHERE id=?",(actor["sub"],))
        if not verify_password(data["current_password"],account["password_hash"]): raise PermissionError("Current password is incorrect")
        DB.execute("UPDATE users SET password_hash=? WHERE id=?",(hash_password(data["new_password"]),actor["sub"]))
        audit(actor,"CHANGE_PASSWORD","users",actor["sub"])
        return {"ok":True}
    actor=require(environ)
    if path == "/api/dashboard":
        year=active_year(); totals=DB.one("SELECT COALESCE(SUM(total_fees),0) total_fees,COALESCE(SUM(total_paid),0) total_paid,COALESCE(SUM(outstanding),0) outstanding,COUNT(*) learners FROM ("+BALANCE_SQL+")",(year["id"],)*3)
        owing=DB.all(BALANCE_SQL+" WHERE COALESCE(ch.expected,0)>COALESCE(p.collected,0) ORDER BY outstanding DESC LIMIT 8",(year["id"],)*3)
        return {"year":year,"totals":totals,"owing":owing}
    if path == "/api/academic-years":
        if method=="GET": return {"items":DB.all("SELECT * FROM academic_years ORDER BY starts_on DESC")}
        require(environ,{"ADMIN"}); data=payload(environ); need(data,"name","starts_on","ends_on")
        def save(con):
            if data.get("active"): con.execute("UPDATE academic_years SET active=0")
            return con.execute("INSERT INTO academic_years(name,starts_on,ends_on,active,created_at) VALUES(?,?,?,?,?)",(data["name"],data["starts_on"],data["ends_on"],int(bool(data.get("active"))),now())).lastrowid
        ident=DB.transaction(save); audit(actor,"CREATE","academic_years",ident); return {"id":ident}
    if path == "/api/terms":
        if method=="GET": return {"items":DB.all("SELECT t.*,y.name academic_year FROM terms t JOIN academic_years y ON y.id=t.academic_year_id ORDER BY y.starts_on DESC,t.position")}
        require(environ,{"ADMIN"}); data=payload(environ); need(data,"academic_year_id","name","starts_on","ends_on","position")
        return {"id":DB.execute("INSERT INTO terms(academic_year_id,name,starts_on,ends_on,position) VALUES(?,?,?,?,?)",tuple(data[x] for x in ("academic_year_id","name","starts_on","ends_on","position")))}
    if path == "/api/classes":
        if method=="GET": return {"items":DB.all("SELECT * FROM classes WHERE active=1 ORDER BY level")}
        require(environ,{"ADMIN"}); data=payload(environ); need(data,"name","level"); return {"id":DB.execute("INSERT INTO classes(name,level) VALUES(?,?)",(data["name"],data["level"]))}
    if path == "/api/learners":
        if method=="GET":
            year=int(parse_qs(environ.get("QUERY_STRING","")).get("year",[active_year()["id"]])[0])
            return {"items":DB.all("SELECT l.*,c.name class_name,e.id enrolment_id FROM learners l LEFT JOIN enrolments e ON e.learner_id=l.id AND e.academic_year_id=? LEFT JOIN classes c ON c.id=e.class_id ORDER BY l.last_name,l.first_name",(year,))}
        require(environ,{"ADMIN","CLERK"}); data=payload(environ); need(data,"admission_no","first_name","last_name","class_id")
        year=int(data.get("academic_year_id") or active_year()["id"])
        def save(con):
            lid=con.execute("INSERT INTO learners(admission_no,first_name,last_name,date_of_birth,gender,created_at) VALUES(?,?,?,?,?,?)",(data["admission_no"],data["first_name"],data["last_name"],data.get("date_of_birth"),data.get("gender"),now())).lastrowid
            con.execute("INSERT INTO enrolments(learner_id,academic_year_id,class_id,enrolled_on) VALUES(?,?,?,?)",(lid,year,data["class_id"],data.get("enrolled_on",str(date.today())))); return lid
        ident=DB.transaction(save); audit(actor,"CREATE","learners",ident); return {"id":ident}
    if path == "/api/fee-structures":
        if method=="GET": return {"items":DB.all("SELECT fs.*,c.name class_name,y.name year_name,t.name term_name FROM fee_structures fs JOIN classes c ON c.id=fs.class_id JOIN academic_years y ON y.id=fs.academic_year_id LEFT JOIN terms t ON t.id=fs.term_id ORDER BY y.starts_on DESC,c.level")}
        require(environ,{"ADMIN","BURSAR"}); data=payload(environ); need(data,"class_id","name","amount")
        ident=DB.execute("INSERT INTO fee_structures(academic_year_id,class_id,term_id,name,amount_cents) VALUES(?,?,?,?,?)",(data.get("academic_year_id",active_year()["id"]),data["class_id"],data.get("term_id"),data["name"],money(data["amount"]))); return {"id":ident}
    if path == "/api/charges/generate" and method=="POST":
        require(environ,{"ADMIN","BURSAR"}); data=payload(environ); need(data,"fee_structure_id")
        structure=DB.one("SELECT * FROM fee_structures WHERE id=?",(data["fee_structure_id"],));
        if not structure: raise ValueError("Fee structure not found")
        def post(con):
            rows=con.execute("SELECT learner_id FROM enrolments WHERE academic_year_id=? AND class_id=? AND status='ACTIVE'",(structure["academic_year_id"],structure["class_id"])).fetchall()
            for row in rows: con.execute("INSERT INTO fee_charges(learner_id,academic_year_id,term_id,fee_structure_id,description,amount_cents,due_on,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?)",(row[0],structure["academic_year_id"],structure["term_id"],structure["id"],structure["name"],structure["amount_cents"],data.get("due_on"),now(),actor["sub"]))
            return len(rows)
        return {"created":DB.transaction(post)}
    if path == "/api/payments":
        if method=="GET":
            year=int(parse_qs(environ.get("QUERY_STRING","")).get("year",[active_year()["id"]])[0]); return {"items":DB.all("SELECT p.*,l.admission_no,l.first_name||' '||l.last_name learner_name,u.full_name received_by_name FROM payments p JOIN learners l ON l.id=p.learner_id JOIN users u ON u.id=p.received_by WHERE p.academic_year_id=? ORDER BY p.paid_on DESC,p.id DESC",(year,))}
        require(environ,{"ADMIN","BURSAR"}); data=payload(environ); need(data,"learner_id","amount","paid_on","method")
        year=int(data.get("academic_year_id") or active_year()["id"]); receipt=f"CVMS-{year}-{now()[2:10].replace('-','')}-{secrets_token()}"
        ident=DB.execute("INSERT INTO payments(receipt_no,learner_id,academic_year_id,term_id,amount_cents,paid_on,method,reference,notes,received_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(receipt,data["learner_id"],year,data.get("term_id"),money(data["amount"]),data["paid_on"],data["method"],data.get("reference"),data.get("notes"),actor["sub"],now())); audit(actor,"CREATE","payments",ident,receipt); return {"id":ident,"receipt_no":receipt}
    if path == "/api/reports/fees":
        year=int(parse_qs(environ.get("QUERY_STRING","")).get("year",[active_year()["id"]])[0]); rows=DB.all(BALANCE_SQL+" ORDER BY c.level,l.last_name",(year,)*3)
        return {"year":DB.one("SELECT * FROM academic_years WHERE id=?",(year,)),"learners":rows,"by_class":DB.all("SELECT class_name,COUNT(*) learners,SUM(total_fees) total_fees,SUM(total_paid) total_paid,SUM(outstanding) outstanding FROM ("+BALANCE_SQL+") GROUP BY class_name ORDER BY class_name",(year,)*3)}
    if path == "/api/attendance" and method == "POST":
        require(environ,{"ADMIN","TEACHER","CLERK"}); data=payload(environ); need(data,"learner_id","enrolment_id","date","state")
        DB.execute("INSERT INTO attendance(learner_id,enrolment_id,date,state,recorded_by) VALUES(?,?,?,?,?) ON CONFLICT(learner_id,date) DO UPDATE SET state=excluded.state,recorded_by=excluded.recorded_by",(data["learner_id"],data["enrolment_id"],data["date"],data["state"],actor["sub"])); return {"ok":True}
    if path == "/api/parents":
        if method == "GET": return {"items":DB.all("SELECT p.*,COUNT(lp.learner_id) learner_count FROM parents p LEFT JOIN learner_parents lp ON lp.parent_id=p.id GROUP BY p.id ORDER BY p.full_name")}
        require(environ,{"ADMIN","CLERK"}); data=payload(environ); need(data,"full_name")
        ident=DB.execute("INSERT INTO parents(full_name,phone,email,relationship) VALUES(?,?,?,?)",(data["full_name"],data.get("phone"),data.get("email"),data.get("relationship"))); return {"id":ident}
    if path == "/api/parents/link" and method == "POST":
        require(environ,{"ADMIN","CLERK"}); data=payload(environ); need(data,"learner_id","parent_id")
        DB.execute("INSERT INTO learner_parents(learner_id,parent_id,primary_contact) VALUES(?,?,?)",(data["learner_id"],data["parent_id"],int(bool(data.get("primary_contact"))))); return {"ok":True}
    if path == "/api/staff":
        if method == "GET": return {"items":DB.all("SELECT * FROM staff ORDER BY full_name")}
        require(environ,{"ADMIN"}); data=payload(environ); need(data,"staff_no","full_name","role_title")
        ident=DB.execute("INSERT INTO staff(staff_no,full_name,phone,email,role_title,hired_on) VALUES(?,?,?,?,?,?)",(data["staff_no"],data["full_name"],data.get("phone"),data.get("email"),data["role_title"],data.get("hired_on"))); return {"id":ident}
    if path == "/api/subjects":
        if method == "GET": return {"items":DB.all("SELECT * FROM subjects WHERE active=1 ORDER BY name")}
        require(environ,{"ADMIN","TEACHER"}); data=payload(environ); need(data,"name"); return {"id":DB.execute("INSERT INTO subjects(name) VALUES(?)",(data["name"],))}
    if path == "/api/assessments":
        if method == "GET": return {"items":DB.all("SELECT a.*,s.name subject_name,c.name class_name FROM assessments a JOIN subjects s ON s.id=a.subject_id JOIN classes c ON c.id=a.class_id ORDER BY a.id DESC")}
        require(environ,{"ADMIN","TEACHER"}); data=payload(environ); need(data,"class_id","subject_id","name","max_score")
        ident=DB.execute("INSERT INTO assessments(academic_year_id,term_id,class_id,subject_id,name,max_score) VALUES(?,?,?,?,?,?)",(data.get("academic_year_id",active_year()["id"]),data.get("term_id"),data["class_id"],data["subject_id"],data["name"],data["max_score"])); return {"id":ident}
    if path == "/api/results" and method == "POST":
        require(environ,{"ADMIN","TEACHER"}); data=payload(environ); need(data,"assessment_id","learner_id","score")
        assessment=DB.one("SELECT max_score FROM assessments WHERE id=?",(data["assessment_id"],))
        if not assessment or float(data["score"])>assessment["max_score"]: raise ValueError("Score must not exceed assessment maximum")
        DB.execute("INSERT INTO results(assessment_id,learner_id,score,comment) VALUES(?,?,?,?) ON CONFLICT(assessment_id,learner_id) DO UPDATE SET score=excluded.score,comment=excluded.comment",(data["assessment_id"],data["learner_id"],data["score"],data.get("comment"))); return {"ok":True}
    if path == "/api/notifications":
        if method == "GET": return {"items":DB.all("SELECT * FROM notifications WHERE recipient_user_id=? OR recipient_user_id IS NULL ORDER BY created_at DESC",(actor["sub"],))}
        require(environ,{"ADMIN"}); data=payload(environ); need(data,"title","body")
        ident=DB.execute("INSERT INTO notifications(recipient_user_id,title,body,channel,created_at) VALUES(?,?,?,?,?)",(data.get("recipient_user_id"),data["title"],data["body"],data.get("channel","IN_APP"),now())); return {"id":ident}
    raise LookupError("Endpoint not found")

def secrets_token():
    import secrets; return secrets.token_hex(3).upper()
def app(environ, start_response):
    global send_response; send_response=lambda status, data, headers=(): send(start_response,status,data,headers)
    path=environ.get("PATH_INFO","/"); method=environ["REQUEST_METHOD"]
    try:
        if path.startswith("/api/"): return send_response(HTTPStatus.OK,api(environ,method,path)) if not (path.startswith("/api/auth/") and method=="POST") else api(environ,method,path)
        file=ROOT/"static"/("index.html" if path=="/" else path.lstrip("/"))
        if not file.is_file() or ".." in path: raise LookupError()
        content=file.read_bytes(); kind="text/html" if file.suffix==".html" else "text/css" if file.suffix==".css" else "application/javascript"
        start_response("200 OK",[("Content-Type",kind+"; charset=utf-8"),("Content-Length",str(len(content)))]); return [content]
    except PermissionError as e: return send_response(HTTPStatus.UNAUTHORIZED,{"error":str(e)})
    except (ValueError, sqlite3.IntegrityError) as e: return send_response(HTTPStatus.BAD_REQUEST,{"error":str(e)})
    except LookupError as e: return send_response(HTTPStatus.NOT_FOUND,{"error":str(e) or "Not found"})
    except Exception as e: return send_response(HTTPStatus.INTERNAL_SERVER_ERROR,{"error":"Unexpected server error"})

if __name__ == "__main__":
    initialize()
    host=os.environ.get("CVMS_HOST", "0.0.0.0")
    port=int(os.environ.get("CVMS_PORT", "8000"))
    print(f"CVMS running at http://{host}:{port}"); make_server(host,port,app).serve_forever()
