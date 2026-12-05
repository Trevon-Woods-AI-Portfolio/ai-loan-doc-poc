"""Local records, bounded intake, review gates and append-only application audit."""
import contextlib
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

STAGES = ['intake','internal_review','property_search','disclosures','underwriting','appraisal_title','closing','closed']
# Demonstration thresholds only. Trevon must confirm production thresholds.
LIMITS = {'intake':48,'internal_review':48,'property_search':168,'disclosures':24,
          'underwriting':72,'appraisal_title':72,'closing':24}

def utcnow():
    return datetime.now(timezone.utc).replace(microsecond=0)

def dt(s):
    v = datetime.fromisoformat(s.replace('Z','+00:00'))
    if v.tzinfo is None:
        raise ValueError('Timestamp must include a timezone')
    return v.astimezone(timezone.utc)

def iso(v):
    return v.astimezone(timezone.utc).isoformat(timespec='seconds')

def encoded(v):
    return json.dumps(v, sort_keys=True, separators=(',',':'))

class Workflow:
    def __init__(self, path, clock=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock or utcnow
        self._model = None
        self.init()

    @contextlib.contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def init(self):
        with self.db() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS loans(id TEXT PRIMARY KEY, loan_type TEXT NOT NULL,
              application_at TEXT NOT NULL, stage TEXT NOT NULL, stage_started_at TEXT NOT NULL,
              target_close_at TEXT NOT NULL, closed_at TEXT, status TEXT NOT NULL,
              checklist TEXT NOT NULL, conditions INTEGER NOT NULL DEFAULT 0,
              external_wait INTEGER NOT NULL DEFAULT 0, prior_followups INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY, source_key TEXT UNIQUE,
              loan_id TEXT REFERENCES loans(id), filename TEXT, content TEXT, result TEXT,
              state TEXT DEFAULT 'pending', received_at TEXT, reviewed_at TEXT);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, source_key TEXT UNIQUE,
              loan_id TEXT REFERENCES loans(id), stage TEXT, occurred_at TEXT, state TEXT,
              reason TEXT, received_at TEXT);
            CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, alert_key TEXT UNIQUE,
              loan_id TEXT REFERENCES loans(id), kind TEXT, message TEXT, created_at TEXT,
              response_at TEXT, resolved_at TEXT, state TEXT DEFAULT 'open', action TEXT);
            CREATE TABLE IF NOT EXISTS suggestions(id INTEGER PRIMARY KEY, loan_id TEXT REFERENCES loans(id),
              evidence TEXT, body TEXT, method TEXT, state TEXT DEFAULT 'draft', created_at TEXT,
              reviewed_at TEXT, review_note TEXT);
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT, actor TEXT,
              action TEXT, entity TEXT, payload TEXT, previous_hash TEXT, hash TEXT);
            CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
              BEGIN SELECT RAISE(ABORT, 'audit rows cannot be updated'); END;
            CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
              BEGIN SELECT RAISE(ABORT, 'audit rows cannot be deleted'); END;
            CREATE TABLE IF NOT EXISTS feed_errors(source_key TEXT PRIMARY KEY, source TEXT,
              message TEXT, recorded_at TEXT);
            ''')

    def log(self, c, action, entity, payload, actor='Trevon'):
        prev = c.execute('SELECT hash FROM audit ORDER BY id DESC LIMIT 1').fetchone()
        prev = prev[0] if prev else '0'*64
        fields = [iso(self.clock()), actor, action, str(entity), encoded(payload), prev]
        digest = hashlib.sha256(encoded(fields).encode()).hexdigest()
        c.execute('INSERT INTO audit(at,actor,action,entity,payload,previous_hash,hash) VALUES(?,?,?,?,?,?,?)', fields+[digest])

    def audit_valid(self):
        previous = '0'*64
        with self.db() as c:
            rows = c.execute('SELECT * FROM audit ORDER BY id').fetchall()
        for r in rows:
            fields=[r['at'],r['actor'],r['action'],r['entity'],r['payload'],previous]
            if r['previous_hash'] != previous or hashlib.sha256(encoded(fields).encode()).hexdigest()!=r['hash']:
                return False
            previous=r['hash']
        return True

    def get_loan(self, c, loan_id):
        r=c.execute('SELECT * FROM loans WHERE id=?',(loan_id,)).fetchone()
        if not r: raise ValueError('Unknown loan ID')
        return dict(r)

    def add_loan(self, loan, actor='demo_seed'):
        if not re.fullmatch(r'DEMO-\d{3}', loan['id']):
            raise ValueError('This POC accepts synthetic DEMO-### identifiers only')
        if loan['loan_type'] not in ('purchase','refinance') or loan['stage'] not in STAGES:
            raise ValueError('Invalid loan type or stage')
        for k in ('application_at','stage_started_at','target_close_at'): dt(loan[k])
        if dt(loan['stage_started_at']) < dt(loan['application_at']): raise ValueError('Stage precedes application')
        with self.db() as c:
            fields=['id','loan_type','application_at','stage','stage_started_at','target_close_at',
                    'closed_at','status','checklist','conditions','external_wait','prior_followups']
            values=[encoded(loan[k]) if k=='checklist' else loan.get(k) for k in fields]
            c.execute(f"INSERT INTO loans({','.join(fields)}) VALUES({','.join('?' for _ in fields)})",values)
            self.log(c,'loan_seeded',loan['id'],{'stage':loan['stage']},actor)

    def intake_document(self, source_key, filename, text, selected_loan_id=None, upload_metadata=None):
        if len(text)>200_000: raise ValueError('Document exceeds text limit')
        matches=re.findall(r'^Loan-ID:[ \t]*([^\r\n]*)',text,re.M)
        matches=[x.strip() for x in matches]
        if selected_loan_id is None:
            if len(matches)!=1 or not re.fullmatch(r'DEMO-\d{3}',matches[0]):
                raise ValueError('Exactly one synthetic Loan-ID is required')
            loan_id=matches[0]
        else:
            if len(matches)>1 or (matches and matches[0]!=selected_loan_id):
                raise ValueError('Document Loan-ID conflicts with the selected loan; check the file association')
            loan_id=selected_loan_id
        with self.db() as c:
            if c.execute('SELECT 1 FROM documents WHERE source_key=?',(source_key,)).fetchone(): return False
            loan=self.get_loan(c,loan_id)
            result=self.check_document(text,loan)
            if upload_metadata: result['upload']=upload_metadata
            cur=c.execute('INSERT INTO documents(source_key,loan_id,filename,content,result,received_at) VALUES(?,?,?,?,?,?)',
                          (source_key,loan_id,filename,text,encoded(result),iso(self.clock())))
            self.log(c,'document_received',cur.lastrowid,{'loan_id':loan_id,'filename':filename,'result':result},'intake')
        return True

    def document_prediction(self,doc_id):
        """Conditional preview using the same model and inputs as the dashboard.

        Uploads never alter confirmed features. Only a clean, required document
        type can reduce the missing-type count if Trevon later verifies it.
        """
        state=self.snapshot()
        doc=next((d for d in state['documents'] if d['id']==doc_id),None)
        if not doc: raise ValueError('Document not found')
        loan=next(l for l in state['loans'] if l['id']==doc['loan_id'])
        before=dict(loan['features']);after=dict(before)
        present={d['result']['document_type'] for d in state['documents']
                 if d['loan_id']==loan['id'] and d['state']=='verified' and not d['result']['findings']}
        required=set(loan['checklist'].get('required_types',[]))
        eligible=doc['state'] in ('pending','verified') and not doc['result']['findings'] and doc['result']['document_type'] in required
        if eligible:
            present.add(doc['result']['document_type'])
            after['missing_doc_count']=len(required-present)
        score,reasons=self._model.score(after)
        return {'document':doc,'loan_id':loan['id'],'as_of':state['as_of'],
            'confirmed_score':loan['priority_score'],'provisional_score':score,
            'confirmed_features':before,'provisional_features':after,
            'score_reasons':reasons,'can_reduce_missing_types':eligible,
            'score_meaning':'Operational follow-up priority, 0–100; higher means more follow-up need under the synthetic model.',
            'assumption':'Provisional score assumes Trevon verifies this finding. Confirmed data stays unchanged until review.',
            'document_analysis_method':'Programmed text/date checks; ML scores follow-up priority, not document authenticity or loan eligibility.'}

    def check_document(self,text,loan):
        """Anchored fields only. A model or embedded instruction cannot change permissions."""
        findings=[]; evidence=[]
        kinds=re.findall(r'^Document-Type:\s*([a-z_]+)\s*$',text,re.M)
        dtype=kinds[0] if len(kinds)==1 else 'unknown'
        cfg=json.loads(loan['checklist']) if isinstance(loan['checklist'],str) else loan['checklist']
        if dtype=='unknown': findings.append('Document type needs manual review')
        if re.search(r'ignore\s+(previous|all)|approve\s+the\s+loan|system\s*prompt',text,re.I):
            findings.append('Embedded instruction detected; treat as untrusted text')
        def one_date(key):
            found=re.findall(r'^'+key+r':\s*(\d{4}-\d{2}-\d{2})\s*$',text,re.M)
            if len(found)!=1: return None
            try: return datetime.fromisoformat(found[0]).date()
            except ValueError: return None
        start=one_date('Period-Start'); end=one_date('Period-End')
        if dtype=='pay_stub':
            if not start or not end or start>end:
                findings.append('Pay period missing, invalid or conflicting')
            else:
                age=(self.clock().date()-end).days
                coverage=(end-start).days+1
                evidence=[f'Period-Start: {start}',f'Period-End: {end}']
                if age<0: findings.append('Future pay period requires review')
                if age>cfg.get('lookback_days',30): findings.append(f'Pay period ended {age} days ago; approved checklist limit is {cfg.get("lookback_days",30)} days')
                if coverage<cfg.get('coverage_days',30): findings.append(f'Only {coverage} days of coverage in this document; review the full document set')
        return dict(document_type=dtype,period_start=str(start) if start else None,
                    period_end=str(end) if end else None,findings=findings,evidence=evidence,
                    requires_review=True,method='anchored text rules; no OCR or loan approval')

    def intake_event(self, source_key, item):
        if set(item)-{'loan_id','stage','occurred_at'}: raise ValueError('Unexpected CRM event fields')
        if item.get('stage') not in STAGES: raise ValueError('Unknown stage')
        event_time=dt(item.get('occurred_at',''))
        with self.db() as c:
            if c.execute('SELECT 1 FROM events WHERE source_key=?',(source_key,)).fetchone(): return False
            loan=self.get_loan(c,item['loan_id']); reason=''
            if event_time < dt(loan['stage_started_at']): reason='Out-of-order event; reconcile manually'
            if event_time > self.clock(): reason='Future event; reconcile manually'
            if loan['loan_type']=='refinance' and item['stage']=='property_search': reason='Property search does not apply to refinance'
            state='hold' if reason else 'pending'
            cur=c.execute('INSERT INTO events(source_key,loan_id,stage,occurred_at,state,reason,received_at) VALUES(?,?,?,?,?,?,?)',
                (source_key,item['loan_id'],item['stage'],item['occurred_at'],state,reason,iso(self.clock())))
            self.log(c,'event_received',cur.lastrowid,dict(item,state=state,reason=reason),'intake')
        return True

    def review_document(self, doc_id, decision):
        if decision not in ('verified','rejected'): raise ValueError('Invalid review decision')
        with self.db() as c:
            doc=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
            if not doc or doc['state']!='pending': raise ValueError('Document is not pending')
            c.execute('UPDATE documents SET state=?,reviewed_at=? WHERE id=?',(decision,iso(self.clock()),doc_id))
            self.log(c,'document_'+decision,doc_id,{'loan_id':doc['loan_id']})
        self.refresh_alerts()

    def review_event(self,event_id,decision):
        if decision not in ('verified','rejected'): raise ValueError('Invalid review decision')
        with self.db() as c:
            e=c.execute('SELECT * FROM events WHERE id=?',(event_id,)).fetchone()
            if not e or e['state'] not in ('pending','hold'): raise ValueError('Event is not pending')
            loan=self.get_loan(c,e['loan_id'])
            if decision=='verified':
                if e['state']=='hold': raise ValueError('Held events require rejection and a corrected feed item')
                if dt(e['occurred_at'])<dt(loan['stage_started_at']): raise ValueError('Event is now stale')
                if STAGES.index(e['stage']) < STAGES.index(loan['stage']): raise ValueError('Backward event requires manual reconciliation')
                if e['stage']=='closed':
                    raise ValueError('Closing requires the separate human-confirmed closing action')
                c.execute('UPDATE loans SET stage=?,stage_started_at=? WHERE id=?',(e['stage'],e['occurred_at'],e['loan_id']))
                old_alerts=c.execute("SELECT id FROM alerts WHERE loan_id=? AND kind='stage_wait' AND state!='resolved'",(e['loan_id'],)).fetchall()
                for a in old_alerts:
                    now=iso(self.clock())
                    c.execute("UPDATE alerts SET state='resolved',response_at=COALESCE(response_at,?),resolved_at=?,action=? WHERE id=?",
                        (now,now,'Trevon verified a new stage event; prior stage wait ended',a['id']))
                    self.log(c,'alert_resolved_by_verified_event',a['id'],{'event_id':event_id})
            c.execute('UPDATE events SET state=? WHERE id=?',(decision,event_id))
            self.log(c,'event_'+decision,event_id,{'loan_id':e['loan_id'],'stage':e['stage']})
        self.refresh_alerts()

    def refresh_alerts(self):
        now=self.clock()
        with self.db() as c:
            for row in c.execute("SELECT * FROM loans WHERE status='open'").fetchall():
                loan=dict(row); age=(now-dt(loan['stage_started_at'])).total_seconds()/3600
                limit=LIMITS.get(loan['stage'])
                if limit and age>limit:
                    # Response clock starts when this alert is issued, not at a past stage breach.
                    created=iso(now)
                    self._alert(c,f"stage:{loan['id']}:{loan['stage']}:{loan['stage_started_at']}",loan['id'],
                        'stage_wait',f"{loan['stage'].replace('_',' ')} exceeds the demo {limit}-hour stage limit",created)
            for d in c.execute("SELECT * FROM documents WHERE state='verified'").fetchall():
                result=json.loads(d['result'])
                if result['findings']:
                    self._alert(c,f"doc:{d['id']}",d['loan_id'],'document_issue','; '.join(result['findings']),d['reviewed_at'])

    def _alert(self,c,key,loan_id,kind,message,created):
        cur=c.execute('INSERT OR IGNORE INTO alerts(alert_key,loan_id,kind,message,created_at) VALUES(?,?,?,?,?)',
                      (key,loan_id,kind,message,created))
        if cur.rowcount: self.log(c,'alert_opened',cur.lastrowid,{'loan_id':loan_id,'kind':kind},'workflow')

    def act_alert(self,alert_id,note,resolve=False):
        if not isinstance(note,str) or not 5<=len(note.strip())<=2000: raise ValueError('Action note must contain 5–2000 characters')
        with self.db() as c:
            a=c.execute('SELECT * FROM alerts WHERE id=?',(alert_id,)).fetchone()
            if not a or a['state']=='resolved': raise ValueError('Alert is unavailable or resolved')
            now=iso(self.clock())
            c.execute('UPDATE alerts SET response_at=COALESCE(response_at,?),resolved_at=?,state=?,action=? WHERE id=?',
                (now,now if resolve else None,'resolved' if resolve else 'acted',note.strip(),alert_id))
            self.log(c,'alert_resolved' if resolve else 'alert_action_recorded',alert_id,{'note':note.strip()})

    def draft(self,loan_id,use_ai=False):
        """Evidence-bound templates are the offline fallback, labeled as such."""
        with self.db() as c:
            self.get_loan(c,loan_id)
            alerts=c.execute("SELECT * FROM alerts WHERE loan_id=? AND state!='resolved' ORDER BY id",(loan_id,)).fetchall()
            if not alerts: raise ValueError('No confirmed outstanding issue to draft from')
            evidence=[dict(id=a['id'],kind=a['kind'],message=a['message'],state=a['state']) for a in alerts]
            if any(a['kind']=='document_issue' for a in alerts):
                body='Hello, I am following up on the documents for your application. I identified an item that needs clarification. Please contact me through our approved secure channel so I can explain the exact documents needed. Please do not email sensitive information. Thank you, Trevon.'
            else:
                body='Hello, I am checking the current status of this loan file and the outstanding items. Please confirm the next required step through our approved secure channel. I will review your response and coordinate the follow-up. Thank you, Trevon.'
            method='reviewed-evidence template (no generative model)'
            if use_ai:
                from .generative import generate
                body=generate([{'kind':a['kind'],'message':a['message']} for a in alerts])
                method='local Ollama draft; requires human review'
            cur=c.execute('INSERT INTO suggestions(loan_id,evidence,body,method,created_at) VALUES(?,?,?,?,?)',
                (loan_id,encoded(evidence),body,method,iso(self.clock())))
            self.log(c,'draft_created',cur.lastrowid,{'loan_id':loan_id,'evidence_ids':[a['id'] for a in alerts]},'workflow')
            return cur.lastrowid

    def review_draft(self,draft_id,decision,body,note):
        if decision not in ('approved','rejected'): raise ValueError('Invalid draft decision')
        if not isinstance(body,str) or not 10<=len(body.strip())<=5000: raise ValueError('Draft text must contain 10–5000 characters')
        if not isinstance(note,str) or not 5<=len(note.strip())<=2000: raise ValueError('Review note required')
        with self.db() as c:
            d=c.execute('SELECT * FROM suggestions WHERE id=?',(draft_id,)).fetchone()
            if not d or d['state']!='draft': raise ValueError('Draft is not pending')
            if decision=='approved':
                for old in json.loads(d['evidence']):
                    current=c.execute('SELECT * FROM alerts WHERE id=?',(old['id'],)).fetchone()
                    if not current or current['state']=='resolved' or current['message']!=old['message']:
                        raise ValueError('Draft evidence changed; reject and regenerate')
            c.execute('UPDATE suggestions SET state=?,body=?,review_note=?,reviewed_at=? WHERE id=?',
                (decision,body.strip(),note.strip(),iso(self.clock()),draft_id))
            self.log(c,'draft_'+decision,draft_id,{'note':note.strip(),'body':body.strip()})

    def close_loan(self,loan_id,note):
        if not isinstance(note,str) or len(note.strip())<10: raise ValueError('Human verification note required')
        with self.db() as c:
            loan=self.get_loan(c,loan_id)
            if loan['status']!='open' or loan['stage']!='closing': raise ValueError('Only an open file at closing can close')
            if c.execute("SELECT 1 FROM alerts WHERE loan_id=? AND state!='resolved'",(loan_id,)).fetchone(): raise ValueError('Resolve outstanding alerts before closing')
            if c.execute("SELECT 1 FROM documents WHERE loan_id=? AND state='pending'",(loan_id,)).fetchone(): raise ValueError('Review pending documents before closing')
            now=iso(self.clock())
            c.execute("UPDATE loans SET status='closed',stage='closed',closed_at=?,stage_started_at=? WHERE id=?",(now,now,loan_id))
            self.log(c,'closing_confirmed',loan_id,{'note':note.strip(),'decision_maker':'Trevon'})

    def snapshot(self):
        self.refresh_alerts()
        if self._model is None:
            from .model import PriorityModel
            self._model=PriorityModel()
        with self.db() as c:
            data={t:[dict(r) for r in c.execute(f'SELECT * FROM {t} ORDER BY id')] for t in
                  ('loans','documents','events','alerts','suggestions','audit')}
            data['feed_errors']=[dict(r) for r in c.execute('SELECT * FROM feed_errors ORDER BY recorded_at DESC')]
        now=self.clock()
        for d in data['documents']: d['result']=json.loads(d['result'])
        for l in data['loans']:
            docs=[d for d in data['documents'] if d['loan_id']==l['id'] and d['state']=='verified']
            cfg=json.loads(l['checklist'])
            present={d['result']['document_type'] for d in docs if not d['result']['findings']}
            missing=len(set(cfg.get('required_types',[]))-present)
            features={'stage_age_hours':max(0,(now-dt(l['stage_started_at'])).total_seconds()/3600),
                'hours_to_closing':max(0,(dt(l['target_close_at'])-now).total_seconds()/3600),
                'missing_doc_count':missing,'external_wait':l['external_wait'],
                'unresolved_conditions':l['conditions'],'prior_followups':l['prior_followups']}
            l['features']=features
            l['priority_score'],l['score_reasons']=self._model.score(features)
            l['checklist']=cfg
        for a in data['alerts']:
            a['due_at']=iso(dt(a['created_at'])+timedelta(hours=24))
            a['overdue']=a['response_at'] is None and now>=dt(a['due_at']) and a['state']!='resolved'
        closed=[l for l in data['loans'] if l['status']=='closed' and l['closed_at']]
        import statistics
        duration=lambda ls: round(statistics.median((dt(l['closed_at'])-dt(l['application_at'])).total_seconds()/86400 for l in ls),2) if ls else None
        answered=[a for a in data['alerts'] if a['response_at']]
        data['metrics']={'files':len(data['loans']),'open_files':sum(l['status']=='open' for l in data['loans']),
            'pending_documents':sum(d['state']=='pending' for d in data['documents']),
            'pending_events':sum(e['state'] in ('pending','hold') for e in data['events']),
            'overdue_alerts':sum(a['overdue'] for a in data['alerts']),
            'open_alerts':sum(a['state']!='resolved' for a in data['alerts']),
            'resolved_alerts':sum(a['state']=='resolved' for a in data['alerts']),
            'answered_alerts':len(answered),
            'response_within_24h':sum(dt(a['response_at'])<=dt(a['created_at'])+timedelta(hours=24) for a in answered),
            'closed_files':len(closed),'synthetic_median_closing_days':duration(closed),
            'purchase_median_days':duration([l for l in closed if l['loan_type']=='purchase']),
            'refinance_median_days':duration([l for l in closed if l['loan_type']=='refinance']),
            'pending_drafts':sum(d['state']=='draft' for d in data['suggestions']),
            'approved_drafts':sum(d['state']=='approved' for d in data['suggestions']),
            'audit_entries':len(data['audit']),'audit_chain_valid':self.audit_valid()}
        data['as_of']=iso(now)
        data['model_metrics']=self._model.metrics
        data['mode']='Synthetic POC. Trevon is the sole reviewer. No external messages are sent.'
        return data
