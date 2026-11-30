"""Explicit, password-confirmed participant reset. No backup copies of forgotten profiles."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from cryptography.fernet import Fernet
from .administration import digest,AdminError
from .study import StudyError
from .user_locks import users

class ParticipantReset:
    def __init__(self,administration,secret,platform):self.admin=administration;self.s=administration.s;self.secret=secret;self.platform=platform
    def prepare(self,actor,admin_digest,target,mode,password):
        if mode not in ('progress','factory') or not isinstance(target,str) or not self.s.user(target):raise StudyError('Участник не найден')
        if not self.admin.verify(password):raise AdminError('Пароль администратора неверен')
        token=secrets.token_urlsafe(32)
        with self.s.db:
            self.s.db.execute('DELETE FROM reset_requests WHERE expires<?',(time.time(),))
            self.s.db.execute('INSERT INTO reset_requests VALUES(?,?,?,?,?,?)',(digest(token),actor,target,mode,admin_digest,time.time()+120))
        return {'confirmation':token,'target':target,'mode':mode,'expires_in':120}
    def confirm(self,actor,admin_digest,token,typed_target):
        row=self.s.db.execute('SELECT * FROM reset_requests WHERE digest=?',(digest(token or ''),)).fetchone()
        if not row or row['actor']!=actor or row['admin_digest']!=admin_digest or row['expires']<time.time():raise AdminError('Подтверждение устарело. Начните действие заново')
        if typed_target!=row['target']:raise StudyError('Введите ID выбранного участника для подтверждения')
        target=row['target'];mode=row['mode']
        with users(target),self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            consumed=self.s.db.execute('DELETE FROM reset_requests WHERE digest=?',(row['digest'],)).rowcount
            if not consumed or not self.s.user(target):raise StudyError('Действие уже выполнено')
            assignments=[r[0] for r in self.s.db.execute('SELECT id FROM monthly_exams WHERE uid=?',(target,))]
            for eid in assignments:self.s.db.execute('DELETE FROM exam_notices WHERE assignment_id=?',(eid,))
            tables=['answers','sessions','practice_sessions','practice_attempts','learning_history','rating_scores','exams','exam_assignments','monthly_exams','inputs','auth','web_sessions','admin_sessions','admin_failures']
            if mode=='factory':tables+=['public_profiles','messenger_profiles','user_profiles','user_activity','web_search_usage','users']
            for table in tables:self.s.db.execute('DELETE FROM '+table+' WHERE uid=?',(target,))
            self.s.db.execute('DELETE FROM reset_requests WHERE actor=? OR target=?',(target,target))
            self.s.db.execute('DELETE FROM report_tickets')
            self.s.db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('report_generation',str(self.s.get('report_generation',0)+1)))
            self._purge_events(target)
            if mode=='factory':
                self.s.db.execute('DELETE FROM audit WHERE uid=?',(target,))
                self.s.db.execute("DELETE FROM inputs WHERE kind LIKE 'supervisor:%'")
            # Keep an administrative action record without retaining the forgotten MAX ID.
            self.s.db.execute('INSERT INTO audit VALUES(?,?,?)',(time.time(),'system' if actor==target else actor,'participant_'+mode+'_reset'))
        return {'ok':True,'mode':mode,'self_reset':actor==target}
    def _purge_events(self,target):
        if not self.s.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='webhook_events'").fetchone():return
        from .adapters import normalize
        key=self.secret.encode() if isinstance(self.secret,str) else self.secret
        def remember(event_key):
            hashed=hmac.new(key,event_key.encode(),hashlib.sha256).hexdigest()
            self.s.db.execute('INSERT OR REPLACE INTO ignored_events VALUES(?,?)',(hashed,time.time()+7*86400))
        self.s.db.execute('CREATE TABLE IF NOT EXISTS ignored_events(digest TEXT PRIMARY KEY,expires REAL)')
        if 'owner_uid' in {r[1] for r in self.s.db.execute('PRAGMA table_info(webhook_events)')}:
            for item in self.s.db.execute('SELECT event_key FROM webhook_events WHERE owner_uid=?',(target,)).fetchall():remember(item[0])
            self.s.db.execute('DELETE FROM webhook_events WHERE owner_uid=?',(target,))
        cipher=Fernet(base64.urlsafe_b64encode(hashlib.sha256(key).digest()))
        for row in self.s.db.execute('SELECT id,event_key,payload FROM webhook_events WHERE payload IS NOT NULL').fetchall():
            event=json.loads(cipher.decrypt(row['payload']))
            item=normalize(self.platform,event)
            if item and item[0]==target:
                remember(row['event_key']);self.s.db.execute('DELETE FROM webhook_events WHERE id=?',(row['id'],))
