"""MAX webhook ingress, encrypted durable inbox and explicit subscription setup.

Ingress acknowledges only after durable storage. A single application worker
executes each event once. Interrupted/failed execution is quarantined, never
silently replayed (admin toggles and password changes need this distinction).
"""
import base64
from contextlib import contextmanager
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse
from cryptography.fernet import Fernet
from .adapters import normalize

LOG=logging.getLogger('training')
SUPPORTED={'bot_started','message_created','message_callback'}
MAX_BODY=262144

def webhook_url(value):
    p=urlparse(value)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443) or p.query or p.fragment:
        raise ValueError('WEBHOOK_URL должен быть публичным HTTPS URL на порту 443 без query и логина')
    if p.path!='/webhook':
        raise ValueError('WEBHOOK_URL должен оканчиваться на /webhook')
    return value

def persistent_secret(folder,provided=''):
    if provided:
        if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',provided):
            raise ValueError('WEBHOOK_SECRET: нужны 32–128 латинских букв, цифр, дефисов или подчёркиваний')
        return provided
    from pathlib import Path
    import secrets
    p=Path(folder)/'max-webhook.key'
    if p.exists():
        secret=p.read_text().strip()
    else:
        secret=secrets.token_hex(32)
        with p.open('x') as f:
            os.chmod(p,0o600);f.write(secret+'\n');f.flush();os.fsync(f.fileno())
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',secret):
        raise ValueError('Повреждён файл секрета Webhook')
    return secret

def event_key(event):
    kind=event.get('update_type')
    if kind=='message_callback':
        value=(event.get('callback') or {}).get('callback_id')
    elif kind=='message_created':
        value=((event.get('message') or {}).get('body') or {}).get('mid')
    else:
        value=None
    if value:
        return kind+':'+str(value)
    # Exact retries have the same canonical payload. Salted HMAC avoids storing
    # a brute-forceable raw hash of a short admin password in a fallback event.
    return None

class Inbox:
    def __init__(self,path,secret):
        self.path=str(path);self.secret=secret
        self.changed=threading.Event()
        self.cipher=Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))
        with self.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS webhook_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT,event_key TEXT UNIQUE,payload BLOB,
                status TEXT DEFAULT 'queued',created REAL,updated REAL,owner_uid TEXT)''')
            if 'owner_uid' not in {r[1] for r in db.execute('PRAGMA table_info(webhook_events)')}:db.execute('ALTER TABLE webhook_events ADD COLUMN owner_uid TEXT')
            db.execute('CREATE TABLE IF NOT EXISTS ignored_events(digest TEXT PRIMARY KEY,expires REAL)')
            db.execute("UPDATE webhook_events SET status='failed',payload=NULL WHERE status='running'")
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=3)
        db.row_factory=sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()
    def enqueue(self,event):
        raw=json.dumps(event,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
        key=event_key(event) or 'fallback:'+hmac.new(self.secret.encode(),raw,hashlib.sha256).hexdigest()
        encrypted=self.cipher.encrypt(raw);now=time.time()
        with self.connect() as db:
            # Forgotten updates retain only an unlinkable HMAC for retry suppression.
            ignored=hmac.new(self.secret.encode(),key.encode(),hashlib.sha256).hexdigest()
            if db.execute('SELECT 1 FROM ignored_events WHERE digest=? AND expires>?',(ignored,now)).fetchone():return False
            db.execute('DELETE FROM ignored_events WHERE expires<?',(now,))
            # Check duplicates before applying capacity limits.
            if db.execute('SELECT 1 FROM webhook_events WHERE event_key=?',(key,)).fetchone(): return False
            if db.execute("SELECT COUNT(*) FROM webhook_events WHERE status='queued'").fetchone()[0]>=10000:
                raise RuntimeError('Очередь Webhook заполнена')
            item=normalize('max',event)
            db.execute('INSERT OR IGNORE INTO webhook_events(event_key,payload,created,updated,owner_uid) VALUES(?,?,?,?,?)',(key,encrypted,now,now,item[0] if item else None))
        self.changed.set()
        return True
    def take(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            r=db.execute("SELECT * FROM webhook_events WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
            if not r: return None
            db.execute("UPDATE webhook_events SET status='running',updated=? WHERE id=?",(time.time(),r['id']))
        try: event=json.loads(self.cipher.decrypt(r['payload']))
        except Exception:
            self.finish(r['id'],'failed');raise ValueError('Не удалось расшифровать входящее событие') from None
        return r['id'],event
    def finish(self,uid,status='done'):
        if status not in ('done','failed'): raise ValueError('Недопустимый статус')
        with self.connect() as db:
            db.execute('UPDATE webhook_events SET status=?,payload=NULL,updated=? WHERE id=?',(status,time.time(),uid))
            db.execute("DELETE FROM webhook_events WHERE status IN ('done','failed') AND updated<?",(time.time()-7*86400,))

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass  # No payloads, headers, passwords or tokens.
    def setup(self):
        super().setup();self.connection.settimeout(5)
    def reply(self,status,body=None,headers=None):
        raw=json.dumps(body or {'ok':status==200}).encode()
        self.send_response(status);self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store')
        for key,value in (headers or {}).items():self.send_header(key,value)
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Connection','close');self.end_headers()
        if self.command!='HEAD': self.wfile.write(raw)
        self.close_connection=True
    def do_GET(self):
        from urllib.parse import urlsplit
        path=urlsplit(self.path).path
        app=getattr(self.server,'miniapp',None)
        if app and app.handle(self,path):return
        if app and path.startswith('/assets/library/'):
            from .catalog import ROOT
            import mimetypes
            target=(ROOT/path.lstrip('/')).resolve()
            if not target.is_relative_to((ROOT/'assets/library').resolve()) or not target.is_file():return self.reply(404)
            raw=target.read_bytes();self.send_response(200)
            self.send_header('Content-Type',mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
            self.send_header('Content-Length',str(len(raw)));self.end_headers()
            if self.command!='HEAD':self.wfile.write(raw)
            return
        if app and path.startswith('/app'):
            from .catalog import ROOT
            from pathlib import Path
            import mimetypes
            relative=path[5:] if path.startswith('/app/') else ''
            target=(ROOT/'web'/(relative or 'index.html')).resolve()
            if not target.is_relative_to((ROOT/'web').resolve()) or not target.is_file():return self.reply(404)
            raw=target.read_bytes();self.send_response(200)
            self.send_header('Content-Type',mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
            self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-cache')
            self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers()
            if self.command!='HEAD':self.wfile.write(raw)
            return
        if self.path in ('/','/health'):
            healthy=time.monotonic()-self.server.heartbeat()<180
            self.reply(200 if healthy else 503,{'ok':healthy,'service':'oil-training','mode':'webhook'})
        else: self.reply(404)
    def do_HEAD(self):
        if self.path=='/webhook': self.reply(200)
        else: self.do_GET()
    def do_POST(self):
        from urllib.parse import urlsplit
        app=getattr(self.server,'miniapp',None)
        if app and app.handle(self,urlsplit(self.path).path):return
        if self.path!='/webhook': return self.reply(404)
        supplied=self.headers.get('X-Max-Bot-Api-Secret','')
        if not hmac.compare_digest(supplied.encode(),self.server.secret.encode()): return self.reply(403)
        if self.headers.get('Transfer-Encoding'): return self.reply(400)
        try: size=int(self.headers.get('Content-Length','0'))
        except ValueError: return self.reply(400)
        if not 0<size<=MAX_BODY: return self.reply(413 if size>MAX_BODY else 400)
        if self.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json': return self.reply(415)
        try:
            raw=self.rfile.read(size)
            if len(raw)!=size: return self.reply(400)
            event=json.loads(raw)
            if not isinstance(event,dict) or not isinstance(event.get('update_type'),str): return self.reply(400)
            if event['update_type'] not in SUPPORTED: return self.reply(200,{'ok':True,'ignored':True})
            normalized=normalize('max',event)
            if normalized is None: return self.reply(200,{'ok':True,'ignored':True})
            if not normalized[0].isdigit(): return self.reply(400)
            self.server.inbox.enqueue(event)
        except (ValueError,TypeError,KeyError): return self.reply(400)
        except Exception:
            LOG.warning('Не удалось сохранить Webhook; MAX должен повторить доставку')
            return self.reply(503)
        self.reply(200)

def start_server(inbox,secret,port=3000,host='0.0.0.0',heartbeat=None,miniapp=None):
    server=Server((host,port),Handler)
    server.inbox=inbox;server.secret=secret
    server.miniapp=miniapp
    server.heartbeat=heartbeat or time.monotonic
    thread=threading.Thread(target=server.serve_forever,name='webhook-http',daemon=True)
    thread.start()
    return server

def register(api,url,secret):
    webhook_url(url)
    # Only the known MAX API receives the token. Secret goes in subscription JSON,
    # never into the public endpoint URL.
    api.call('POST','subscriptions',payload={'url':url,'update_types':sorted(SUPPORTED),'secret':secret})
    response=api.call('GET','subscriptions')
    if not any(s.get('url')==url for s in response.get('subscriptions',[])):
        raise ValueError('MAX не подтвердил регистрацию Webhook')
