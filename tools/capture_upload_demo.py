"""Capture a reproducible local HTTP upload demo, without browser automation."""
import base64
import http.cookiejar
import json
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.demo import seed
from app.engine import Workflow
from app.server import make_server


def main():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        workflow = Workflow(root / 'demo.sqlite3', lambda: datetime(2026, 12, 5, 18, tzinfo=timezone.utc))
        seed(workflow, root / 'feeds')
        server = make_server(workflow, root / 'feeds', 0, 'UploadDemo!')
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        client = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            urllib.request.ProxyHandler({}))

        def post(path, body, csrf=None):
            headers = {'Content-Type': 'application/json'}
            if csrf:
                headers['X-CSRF-Token'] = csrf
            request = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers)
            with client.open(request) as response:
                return json.load(response)

        try:
            token = post('/api/login', {'password': 'UploadDemo!'})['csrf']
            sample = ROOT / 'samples/uploads/DEMO-001_current_pay_stub.pdf'
            start = time.perf_counter()
            before = post('/api/document/upload', {
                'loan_id': 'DEMO-001', 'filename': sample.name,
                'content_base64': base64.b64encode(sample.read_bytes()).decode()}, token)['result']
            elapsed = (time.perf_counter() - start) * 1000
            state = workflow.snapshot()
            post('/api/document/review', {'id': before['document']['id'], 'decision': 'verified'}, token)
            with client.open(base + '/api/document/prediction?id=' + str(before['document']['id'])) as response:
                after = json.load(response)
            assert before['provisional_score'] < before['confirmed_score']
            assert after['confirmed_score'] == before['provisional_score']
            result = {
                'scope': 'Authenticated HTTP upload of the supplied text PDF; no browser automation',
                'upload_round_trip_ms': round(elapsed, 2),
                'result_before_review': before, 'result_after_review': after,
                'state_before_review': state}
            (ROOT / 'artifacts/upload_demo_result.json').write_text(json.dumps(result, indent=2) + '\n')
            print(json.dumps({'confirmed': before['confirmed_score'], 'provisional': before['provisional_score'],
                              'verified': after['confirmed_score'], 'round_trip_ms': round(elapsed, 2)}))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()
