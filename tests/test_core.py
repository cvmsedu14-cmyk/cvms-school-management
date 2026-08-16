import tempfile
import unittest
from pathlib import Path
from cvms.db import BALANCE_SQL, Database, now
from cvms.security import hash_password, issue_session, read_session, verify_password

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.db=Database(Path(self.tmp.name)/"test.sqlite3"); self.db.migrate()
    def tearDown(self): self.tmp.cleanup()
    def test_password_session_round_trip(self):
        encoded=hash_password("strong password")
        self.assertTrue(verify_password("strong password",encoded)); self.assertFalse(verify_password("wrong",encoded))
        token=issue_session({"id":7,"role":"ADMIN"}); self.assertEqual(read_session(token)["sub"],7)
    def test_balance_is_charges_less_posted_payments(self):
        def work(c):
            c.execute("INSERT INTO users(email,full_name,password_hash,role,created_at) VALUES(?,?,?,?,?)",("a@b.test","A","x","ADMIN",now()))
            c.execute("INSERT INTO academic_years(name,starts_on,ends_on,active,created_at) VALUES(?,?,?,?,?)",("2026/2027","2026-09-01","2027-07-31",1,now()))
            c.execute("INSERT INTO classes(name,level) VALUES(?,?)",("Grade 1",1))
            c.execute("INSERT INTO learners(admission_no,first_name,last_name,created_at) VALUES(?,?,?,?)",("CVMS001","Ada","Okoro",now()))
            c.execute("INSERT INTO enrolments(learner_id,academic_year_id,class_id,enrolled_on) VALUES(1,1,1,'2026-09-01')")
            c.execute("INSERT INTO fee_charges(learner_id,academic_year_id,description,amount_cents,created_at) VALUES(1,1,'Tuition',50000,?)",(now(),))
            c.execute("INSERT INTO payments(receipt_no,learner_id,academic_year_id,amount_cents,paid_on,method,received_by,created_at) VALUES('R1',1,1,18000,'2026-09-02','CASH',1,?)",(now(),))
        self.db.transaction(work)
        row=self.db.all(BALANCE_SQL,(1,1,1))[0]
        self.assertEqual((row['total_fees'],row['total_paid'],row['outstanding']),(50000,18000,32000))
    def test_year_constraint_allows_only_one_active_year(self):
        self.db.execute("INSERT INTO academic_years(name,starts_on,ends_on,active,created_at) VALUES(?,?,?,?,?)",("2026/2027","2026-01-01","2026-12-31",1,now()))
        with self.assertRaises(Exception): self.db.execute("INSERT INTO academic_years(name,starts_on,ends_on,active,created_at) VALUES(?,?,?,?,?)",("2027/2028","2027-01-01","2027-12-31",1,now()))
if __name__ == '__main__': unittest.main()
