"""Reproduce synthetic evaluation, timings and the meaningful workflow test suite."""
import csv
import io
import json
import platform
import statistics
import sys
import tempfile
import time
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.engine import Workflow
from app.demo import seed
from app.model import train

def main():
    root=Path(__file__).resolve().parents[1];out=root/'artifacts';out.mkdir(exist_ok=True)
    _, model=train();(out/'model_metrics.json').write_text(json.dumps(model,indent=2))
    suite=unittest.defaultTestLoader.discover(str(root/'tests'))
    log=io.StringIO();start=time.perf_counter()
    tests=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
    elapsed=time.perf_counter()-start
    (out/'test_results.txt').write_text(log.getvalue())
    rules=[];timings=[]
    now=datetime(2026,12,4,18,tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory() as tmp:
        w=Workflow(Path(tmp)/'eval.sqlite3',lambda:now);seed(w,Path(tmp)/'feeds')
        with w.db() as c:loans=[dict(r) for r in c.execute('SELECT * FROM loans WHERE status="open" LIMIT 4')]
        for loan in loans:
            for name,age,coverage,invalid in [('current',2,30,False),('old_40',40,30,False),('old_180',180,30,False),('short',2,14,False),('future',-3,30,False),('malformed',2,30,True)]:
                end=now.date()-timedelta(days=age);start=end-timedelta(days=coverage-1)
                text=f'Loan-ID: {loan["id"]}\nDocument-Type: pay_stub\nPeriod-Start: {start}\nPeriod-End: {"2026-99-99" if invalid else end}\n'
                expected=name!='current';result=w.check_document(text,loan)
                rules.append({'loan_id':loan['id'],'scenario':name,'expected_issue':expected,
                    'detected_issue':bool(result['findings']),'correct':bool(result['findings'])==expected})
                for _ in range(20):
                    begin=time.perf_counter();w.check_document(text,loan);timings.append((time.perf_counter()-begin)*1000)
        snapshot=w.snapshot()
    with (out/'document_cases.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rules[0].keys());writer.writeheader();writer.writerows(rules)
    tp=sum(r['expected_issue'] and r['detected_issue'] for r in rules)
    fp=sum(not r['expected_issue'] and r['detected_issue'] for r in rules)
    fn=sum(r['expected_issue'] and not r['detected_issue'] for r in rules)
    summary={'evaluation_scope':'Synthetic fixtures only; no live company, borrower or lender data.',
        'evaluation_anchor_utc':now.isoformat(),'python':platform.python_version(),
        'workflow_tests':{'run':tests.testsRun,'passed':tests.testsRun-len(tests.failures)-len(tests.errors),
                          'failures':len(tests.failures),'errors':len(tests.errors),'seconds':round(elapsed,3)},
        'document_rules':{'cases':len(rules),'correct':sum(r['correct'] for r in rules),
            'precision':tp/(tp+fp),'recall':tp/(tp+fn),'true_positives':tp,'false_positives':fp,'false_negatives':fn,
            'caveat':'24 constructed UTF-8 pay-period cases, four files and six cases per file. Not OCR accuracy.'},
        'document_rule_runtime_ms':{'runs':len(timings),'p50':statistics.median(timings),
            'p95':sorted(timings)[int(len(timings)*.95)-1],
            'caveat':'In-memory anchored-field check only. Excludes upload, OCR, review, model loading and network time.'},
        'seeded_dashboard':snapshot['metrics'],'model':model,
        'not_measured':['real closing-time improvement','human labor savings','real ROI','borrower outcomes',
                        'Ollama model output quality','production fairness','live CRM availability']}
    (out/'evaluation.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))
    if not tests.wasSuccessful():raise SystemExit(1)

if __name__=='__main__':main()
