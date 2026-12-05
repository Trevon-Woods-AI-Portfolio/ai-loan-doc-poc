"""Loopback-only, authenticated single-reviewer proof of concept."""
import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from .engine import Workflow
from .intake import scan

ROOT=Path(__file__).resolve().parents[1]

def make_server(workflow, feeds, port=8765, password=None):
    password=password or os.getenv('MORTGAGE_PASSWORD') or 'TrevonDemo!2026'
    salt=secrets.token_bytes(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,200000)
    sessions={}; attempts={}; lock=threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,fmt,*args): pass
        def send(self,status,value,ctype='application/json',cookie=None):
            raw=json.dumps(value).encode() if ctype=='application/json' else value
            self.send_response(status)
            for k,v in {'Content-Type':ctype,'Content-Length':str(len(raw)),
                'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                'X-Frame-Options':'DENY','Referrer-Policy':'no-referrer',
                'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"}.items():self.send_header(k,v)
            if cookie:self.send_header('Set-Cookie',cookie)
            self.end_headers();self.wfile.write(raw)
        def session(self):
            jar=SimpleCookie()
            try:jar.load(self.headers.get('Cookie',''))
            except Exception:return None
            token=jar.get('mortgage_session')
            with lock:
                s=sessions.get(token.value) if token else None
                return s if s and s['expires']>time.monotonic() else None
        def do_GET(self):
            path=urlsplit(self.path).path
            if path in ('/','/static/app.js','/static/uploads.js','/static/style.css'):
                file=ROOT/'static'/('index.html' if path=='/' else path.split('/')[-1])
                ctype=mimetypes.guess_type(file)[0] or 'application/octet-stream'
                return self.send(200,file.read_bytes(),ctype+'; charset=utf-8')
            s=self.session()
            if not s:return self.send(401,{'error':'Sign in as Trevon'})
            try:
                if path=='/api/session':return self.send(200,{'user':'Trevon','csrf':s['csrf']})
                if path=='/api/state':return self.send(200,workflow.snapshot())
                if path=='/api/document/prediction':
                    values=parse_qs(urlsplit(self.path).query).get('id',[])
                    if len(values)!=1:raise ValueError('A document ID is required')
                    return self.send(200,workflow.document_prediction(int(values[0])))
                if path=='/api/export':return self.send(200,workflow.snapshot())
                return self.send(404,{'error':'Not found'})
            except (ValueError,TypeError) as exc:return self.send(400,{'error':str(exc)})
            except Exception:return self.send(500,{'error':'Internal failure; work remains pending. Check the local server.'})
        def do_POST(self):
            path=urlsplit(self.path).path
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=(3_000_000 if path=='/api/document/upload' else 1_000_000):return self.send(413,{'error':'Invalid request size'})
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):raise ValueError('JSON object required')
            except (ValueError,json.JSONDecodeError):return self.send(400,{'error':'Invalid JSON request'})
            if path=='/api/login':
                if self.headers.get('Origin') not in (None,f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):
                    return self.send(403,{'error':'Invalid origin'})
                now=time.monotonic();ip=self.client_address[0]
                with lock:
                    attempts[ip]=[t for t in attempts.get(ip,[]) if now-t<60]
                    if len(attempts[ip])>=8:return self.send(429,{'error':'Too many attempts. Wait one minute.'})
                    attempts[ip].append(now)
                supplied=data.get('password','')
                if not isinstance(supplied,str) or not hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',supplied.encode(),salt,200000),digest):
                    return self.send(401,{'error':'Incorrect password'})
                token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
                with lock:sessions[token]={'csrf':csrf,'expires':now+3600}
                return self.send(200,{'user':'Trevon','csrf':csrf},cookie=f'mortgage_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=3600')
            s=self.session()
            if not s:return self.send(401,{'error':'Sign in as Trevon'})
            if not hmac.compare_digest(self.headers.get('X-CSRF-Token',''),s['csrf']):
                return self.send(403,{'error':'Missing or invalid CSRF token'})
            try:
                if path=='/api/scan':result=scan(workflow,feeds)
                elif path=='/api/document/upload':
                    from .uploads import upload_document
                    result=upload_document(workflow,data)
                elif path=='/api/document/review':result=workflow.review_document(int(data['id']),data['decision'])
                elif path=='/api/event/review':result=workflow.review_event(int(data['id']),data['decision'])
                elif path=='/api/alert/action':result=workflow.act_alert(int(data['id']),data['note'],bool(data.get('resolve',False)))
                elif path=='/api/draft/create':result={'id':workflow.draft(data['loan_id'],bool(data.get('use_ai',False)))}
                elif path=='/api/draft/review':result=workflow.review_draft(int(data['id']),data['decision'],data['body'],data['note'])
                elif path=='/api/loan/close':result=workflow.close_loan(data['loan_id'],data['note'])
                elif path=='/api/logout':
                    jar=SimpleCookie(self.headers.get('Cookie',''))
                    with lock:sessions.pop(jar['mortgage_session'].value,None)
                    return self.send(200,{'ok':True},cookie='mortgage_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
                else:return self.send(404,{'error':'Not found'})
                return self.send(200,{'ok':True,'result':result})
            except (ValueError,KeyError,TypeError) as exc:return self.send(400,{'error':str(exc)})
            except Exception:return self.send(500,{'error':'Internal failure; work remains pending. Check the local server.'})
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.daemon_threads=True
    return server

def main():
    p=argparse.ArgumentParser();p.add_argument('--db',default='data/demo.sqlite3');p.add_argument('--feeds',default='feeds');p.add_argument('--port',default=8765,type=int)
    a=p.parse_args();w=Workflow(a.db)
    with w.db() as c:
        if not c.execute('SELECT COUNT(*) FROM loans').fetchone()[0]:
            from .demo import seed
            seed(w,a.feeds)
    # Train once at startup, rather than delaying the first dashboard load.
    w.snapshot();stop=threading.Event()
    def monitor():
        while not stop.wait(5):
            try:scan(w,a.feeds);w.refresh_alerts()
            except Exception:print('Feed monitor failure. Records remain pending; inspect input files.')
    threading.Thread(target=monitor,daemon=True).start()
    s=make_server(w,a.feeds,a.port)
    print(f'Open http://127.0.0.1:{a.port} (synthetic POC, Trevon only).',flush=True)
    print('Use MORTGAGE_PASSWORD, or the README demo password if it is unset.',flush=True)
    try:s.serve_forever()
    except KeyboardInterrupt:pass
    finally:stop.set();s.server_close()

if __name__=='__main__':main()
