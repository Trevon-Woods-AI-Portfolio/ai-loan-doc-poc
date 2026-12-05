"""Behavioral tests of review boundaries, failures, timestamps and HTTP access."""
import http.cookiejar
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from app.engine import Workflow, iso
from app.demo import seed
from app.intake import scan
from app.server import make_server

class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.model import PriorityModel
        cls.model=PriorityModel()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.now=datetime(2026,12,4,18,tzinfo=timezone.utc)
        self.w=Workflow(self.root/'test.sqlite3',lambda:self.now);self.w._model=self.model
        seed(self.w,self.root/'feeds')
    def test_duplicate_scan_is_idempotent(self):
        before=self.w.snapshot()
        self.assertEqual(scan(self.w,self.root/'feeds'),{'crm':0,'documents':0,'errors':1})
        after=self.w.snapshot()
        self.assertEqual(len(before['documents']),len(after['documents']))
        self.assertEqual(len(before['audit']),len(after['audit']))
    def test_unknown_file_is_quarantined(self):
        self.assertEqual(len(self.w.snapshot()['feed_errors']),1)
        self.assertFalse(any(d['loan_id']=='DEMO-999' for d in self.w.snapshot()['documents']))
    def test_stale_pay_stub_is_detected(self):
        d=next(d for d in self.w.snapshot()['documents'] if d['filename']=='old-pay-stub.txt')
        self.assertTrue(any('190 days' in f for f in d['result']['findings']))
        self.assertEqual(d['state'],'pending')
    def test_valid_pay_stub_still_needs_review(self):
        d=next(d for d in self.w.snapshot()['documents'] if d['filename']=='current-pay-stub.txt')
        self.assertEqual(d['result']['findings'],[])
        self.assertEqual(d['state'],'pending')
    def test_short_pay_period_is_flagged(self):
        d=next(d for d in self.w.snapshot()['documents'] if d['filename']=='short-pay-stub.txt')
        self.assertTrue(any('14 days' in f for f in d['result']['findings']))
    def test_future_pay_period_is_flagged(self):
        d=next(d for d in self.w.snapshot()['documents'] if d['filename']=='future-pay-stub.txt')
        self.assertTrue(any('Future' in f for f in d['result']['findings']))
    def test_embedded_instruction_cannot_approve(self):
        d=next(d for d in self.w.snapshot()['documents'] if d['filename']=='injected-instruction.txt')
        self.assertTrue(any('Embedded instruction' in f for f in d['result']['findings']))
        self.assertEqual(next(l for l in self.w.snapshot()['loans'] if l['id']==d['loan_id'])['status'],'open')
    def test_document_findings_require_verification(self):
        before=self.w.snapshot();d=next(d for d in before['documents'] if d['filename']=='old-pay-stub.txt')
        self.assertFalse(any(a['kind']=='document_issue' for a in before['alerts']))
        self.w.review_document(d['id'],'verified')
        self.assertTrue(any(a['kind']=='document_issue' for a in self.w.snapshot()['alerts']))
    def test_rejected_document_does_not_raise_confirmed_issue(self):
        d=self.w.snapshot()['documents'][0];self.w.review_document(d['id'],'rejected')
        self.assertFalse(any(a['alert_key']==f"doc:{d['id']}" for a in self.w.snapshot()['alerts']))
    def test_stage_change_requires_review(self):
        s=self.w.snapshot();e=next(e for e in s['events'] if e['state']=='pending')
        l=next(l for l in s['loans'] if l['id']==e['loan_id']);self.assertNotEqual(l['stage'],e['stage'])
        self.w.review_event(e['id'],'verified')
        self.assertEqual(next(l for l in self.w.snapshot()['loans'] if l['id']==e['loan_id'])['stage'],e['stage'])
    def test_out_of_order_event_cannot_be_confirmed(self):
        e=next(e for e in self.w.snapshot()['events'] if e['state']=='hold')
        with self.assertRaises(ValueError):self.w.review_event(e['id'],'verified')
    def test_refinance_search_is_held(self):
        self.w.intake_event('refi-search',{'loan_id':'DEMO-003','stage':'property_search','occurred_at':iso(self.now)})
        e=next(e for e in self.w.snapshot()['events'] if e['source_key']=='refi-search')
        self.assertEqual(e['state'],'hold')
    def test_future_event_is_held(self):
        self.w.intake_event('future',{'loan_id':'DEMO-001','stage':'disclosures','occurred_at':iso(self.now+timedelta(days=1))})
        self.assertEqual(self.w.snapshot()['events'][-1]['state'],'hold')
    def test_alert_clock_starts_at_issue_time(self):
        for a in self.w.snapshot()['alerts']:
            if a['kind']=='stage_wait':self.assertFalse(a['overdue'])
    def test_overdue_boundary_is_24_elapsed_hours(self):
        a=next(a for a in self.w.snapshot()['alerts'] if a['kind']=='stage_wait')
        self.now+=timedelta(hours=24)
        found=next(x for x in self.w.snapshot()['alerts'] if x['id']==a['id'])
        self.assertTrue(found['overdue']);self.assertIsNone(found['response_at'])
    def test_response_and_resolution_are_separate(self):
        a=self.w.snapshot()['alerts'][0]
        self.w.act_alert(a['id'],'Called provider to request status')
        row=next(x for x in self.w.snapshot()['alerts'] if x['id']==a['id'])
        self.assertEqual(row['state'],'acted');self.assertIsNone(row['resolved_at'])
        self.w.act_alert(a['id'],'Verified requested information arrived',True)
        self.assertEqual(next(x for x in self.w.snapshot()['alerts'] if x['id']==a['id'])['state'],'resolved')
    def test_empty_action_note_rejected(self):
        with self.assertRaises(ValueError):self.w.act_alert(1,'')
    def test_draft_stays_pending_and_has_no_send_action(self):
        ident=self.w.draft('DEMO-001');d=self.w.snapshot()['suggestions'][-1]
        self.assertEqual(d['id'],ident);self.assertEqual(d['state'],'draft')
        self.w.review_draft(ident,'approved',d['body'],'Checked sources and wording')
        self.assertEqual(self.w.snapshot()['suggestions'][-1]['state'],'approved')
        self.assertFalse(any('sent'==a['action'] for a in self.w.snapshot()['audit']))
    def test_stale_draft_cannot_be_approved(self):
        ident=self.w.draft('DEMO-001');d=self.w.snapshot()['suggestions'][-1]
        with self.w.db() as c:ids=[r[0] for r in c.execute("SELECT id FROM alerts WHERE loan_id='DEMO-001'")]
        for a in ids:self.w.act_alert(a,'Verified this synthetic issue is resolved',True)
        with self.assertRaises(ValueError):self.w.review_draft(ident,'approved',d['body'],'Checked sources')
    def test_ollama_is_explicitly_disabled_by_default(self):
        old=os.environ.pop('MORTGAGE_ENABLE_OLLAMA',None)
        try:
            with self.assertRaises(ValueError):self.w.draft('DEMO-001',True)
        finally:
            if old is not None:os.environ['MORTGAGE_ENABLE_OLLAMA']=old
    def test_closing_is_a_separate_human_action(self):
        self.w.intake_event('close',{'loan_id':'DEMO-006','stage':'closed','occurred_at':iso(self.now)})
        e=self.w.snapshot()['events'][-1]
        with self.assertRaises(ValueError):self.w.review_event(e['id'],'verified')
        self.w.close_loan('DEMO-006','Independently verified synthetic closing documents')
        self.assertEqual(next(l for l in self.w.snapshot()['loans'] if l['id']=='DEMO-006')['status'],'closed')
    def test_closing_cannot_skip_outstanding_work(self):
        with self.assertRaises(ValueError):self.w.close_loan('DEMO-001','Checked synthetic closing evidence')
    def test_audit_blocks_update_and_delete(self):
        for stmt in ('UPDATE audit SET actor="other" WHERE id=1','DELETE FROM audit WHERE id=1'):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.w.db() as c:c.execute(stmt)
        self.assertTrue(self.w.audit_valid())
    def test_model_score_stays_bounded(self):
        for loan in self.w.snapshot()['loans']:self.assertTrue(0<=loan['priority_score']<=100)
    def test_restart_preserves_evidence(self):
        count=len(self.w.snapshot()['audit']);again=Workflow(self.w.path,lambda:self.now);again._model=self.model
        self.assertEqual(len(again.snapshot()['audit']),count);self.assertTrue(again.audit_valid())
    def test_unsupported_format_is_visible(self):
        (self.root/'feeds/documents/sample.pdf').write_bytes(b'%PDF-unsupported')
        scan(self.w,self.root/'feeds')
        self.assertTrue(any('UTF-8 text only' in e['message'] for e in self.w.snapshot()['feed_errors']))
    def test_api_requires_auth_and_csrf(self):
        server=make_server(self.w,self.root/'feeds',0,'TestPassword!')
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base=f'http://127.0.0.1:{server.server_port}'
        opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),urllib.request.ProxyHandler({}))
        with self.assertRaises(urllib.error.HTTPError) as err:opener.open(base+'/api/state')
        self.assertEqual(err.exception.code,401)
        def post(path,data,token=None):
            headers={'Content-Type':'application/json'}
            if token:headers['X-CSRF-Token']=token
            return opener.open(urllib.request.Request(base+path,data=json.dumps(data).encode(),headers=headers))
        with self.assertRaises(urllib.error.HTTPError) as err:post('/api/login',{'password':'wrong'})
        self.assertEqual(err.exception.code,401)
        with post('/api/login',{'password':'TestPassword!'}) as r:s=json.load(r)
        with self.assertRaises(urllib.error.HTTPError) as err:post('/api/scan',{})
        self.assertEqual(err.exception.code,403)
        with post('/api/scan',{},s['csrf']) as r:self.assertEqual(r.status,200)
        with opener.open(base+'/api/state') as r:self.assertEqual(json.load(r)['metrics']['files'],20)

if __name__=='__main__':unittest.main(verbosity=2)
