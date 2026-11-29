"""ID allowlist plus password sessions; private, short-lived report downloads."""
import hashlib
import hmac
import io
import secrets
import time
from .repository import password_hash
from .study import Study, StudyError
from .results import Results
from .profile import Profile
from .exam import Exam

# Salted PBKDF2 bootstrap; the password itself never reaches the client or logs.
BOOTSTRAP_HASH = 'c50bc629a321494cf3c00a36e81a749d:38c3a7911f52533b68666a2ef022708f3fb49616f7c0a8a43bea928f1ee25b73'

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

class AdminError(ValueError):
    pass

class Administration:
    def __init__(self, store, admins):
        self.s = store
        self.admins = set(admins)

    def allow(self, uid):
        if uid not in self.admins:
            raise AdminError('Доступ разрешён только назначенному администратору')

    def epoch(self):
        return self.s.get('portal_admin_epoch', 0)

    def verify(self, password):
        if not isinstance(password, str) or len(password) > 256:
            return False
        encoded = self.s.get('portal_admin_password', BOOTSTRAP_HASH)
        salt = encoded.split(':')[0]
        return hmac.compare_digest(password_hash(password, salt), encoded)

    def login(self, uid, web_digest, password):
        self.allow(uid)
        now = time.time()
        row = self.s.db.execute('SELECT * FROM admin_failures WHERE uid=?', (uid,)).fetchone()
        if row and row['blocked'] > now:
            raise AdminError('Слишком много попыток. Повторите вход через 15 минут')
        if not self.verify(password):
            failures = (row['failures'] if row and row['blocked'] == 0 else 0) + 1
            with self.s.db:
                self.s.db.execute('INSERT OR REPLACE INTO admin_failures VALUES(?,?,?)',
                                  (uid, failures, now + 900 if failures >= 5 else 0))
            raise AdminError('Неверный пароль администратора')
        token = secrets.token_urlsafe(32)
        expires = now + 1200
        with self.s.db:
            self.s.db.execute('DELETE FROM admin_failures WHERE uid=?', (uid,))
            self.s.db.execute('DELETE FROM admin_sessions WHERE expires<?', (now,))
            self.s.db.execute('INSERT INTO admin_sessions VALUES(?,?,?,?,?)',
                              (digest(token), uid, web_digest, self.epoch(), expires))
        self.s.audit(now, uid, 'portal_admin_login')
        return {'admin_session': token, 'expires': expires}

    def require(self, uid, web_digest, token):
        self.allow(uid)
        row = self.valid_session(digest(token))
        if not row or row['uid'] != uid or row['web_digest'] != web_digest:
            raise AdminError('Введите пароль администратора заново')
        return row

    def valid_session(self, hashed):
        row = self.s.db.execute('SELECT a.* FROM admin_sessions a JOIN web_sessions w ON w.digest=a.web_digest AND w.uid=a.uid WHERE a.digest=? AND a.expires>? AND w.expires>?',
                                (hashed, time.time(), time.time())).fetchone()
        return row if row and row['uid'] in self.admins and row['epoch'] == self.epoch() else None

    def change_password(self, uid, current, new):
        if not self.verify(current):
            raise AdminError('Текущий пароль неверен')
        if not isinstance(new, str) or not 10 <= len(new) <= 128 or new.isspace():
            raise StudyError('Новый пароль: от 10 до 128 символов')
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            self.s.db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',
                              ('portal_admin_password', __import__('json').dumps(password_hash(new))))
            self.s.db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',
                              ('portal_admin_epoch', str(self.epoch() + 1)))
            self.s.db.execute('DELETE FROM admin_sessions')
            self.s.db.execute('DELETE FROM report_tickets')
        self.s.audit(time.time(), uid, 'portal_admin_password_changed')
        return {'ok': True}

    def selected(self, query='', debts=False):
        if not isinstance(query, str) or len(query) > 180 or type(debts) is not bool:
            raise StudyError('Проверьте параметры поиска')
        # Escape LIKE wildcards: searching a literal ID/nickname must not broaden access/results.
        terms = query.casefold().replace('ё', 'е').split()
        # Refresh only due assignments. Completed exams clear the cached debt;
        # expired active attempts are finalized before the dashboard counts them.
        due_users=self.s.db.execute('SELECT DISTINCT uid FROM exam_assignments WHERE due<? AND passed_exam IS NULL',(time.time(),)).fetchall()
        for user in due_users:Results(self.s).assignments(user[0])
        rows = self.s.db.execute('''SELECT u.uid,u.department,p.full_name,p.position,m.username,m.first_name,m.last_name,m.phone,m.phone_consent,a.first_seen,a.last_seen,
            (SELECT COUNT(*) FROM answers r WHERE r.uid=u.uid) answered,
            (SELECT COUNT(*) FROM answers r WHERE r.uid=u.uid AND r.score=2) first_try
            FROM users u LEFT JOIN user_profiles p ON p.uid=u.uid LEFT JOIN messenger_profiles m ON m.uid=u.uid
            LEFT JOIN user_activity a ON a.uid=u.uid ORDER BY COALESCE(a.last_seen,0) DESC,u.uid''').fetchall()
        deps = self.s.departments()
        items = []
        for row in rows:
            item = dict(row)
            hay = ' '.join(str(item.get(k) or '') for k in ('uid','full_name','position','username','first_name','last_name','phone'))
            hay += ' ' + deps.get(item['department'], {}).get('name', '')
            if not all(t in hay.casefold().replace('ё', 'е') for t in terms):
                continue
            if debts and not self.s.db.execute('SELECT 1 FROM exam_assignments WHERE uid=? AND passed_exam IS NULL AND due<?', (item['uid'],time.time())).fetchone():
                continue
            items.append(item)
        return items

    def people(self, query='', debts=False, offset=0):
        if type(offset) is not int or offset < 0:
            raise StudyError('Неверная страница')
        items = self.selected(query, debts)
        overview = self.s.db.execute('''SELECT COUNT(*),SUM(EXISTS(SELECT 1 FROM user_profiles p WHERE p.uid=u.uid AND p.full_name!='' AND p.position!='')),
            SUM(EXISTS(SELECT 1 FROM exam_assignments a WHERE a.uid=u.uid AND a.passed_exam IS NULL AND a.due<?)) FROM users u''', (time.time(),)).fetchone()
        return {'items': items[offset:offset+20], 'total':len(items), 'offset':offset,
                'overview':{'people':overview[0], 'profiles':overview[1] or 0, 'overdue':overview[2] or 0}}

    def person(self, uid, offset=0):
        if not self.s.user(uid):
            raise StudyError('Участник не найден')
        summary = Study(self.s).summary(uid, track=False)
        row = self.s.db.execute('SELECT * FROM messenger_profiles WHERE uid=?', (uid,)).fetchone()
        topics = []
        for tid, topic in self.s.topics().items():
            counts = self.s.db.execute("SELECT COUNT(*),COUNT(a.qid) FROM questions q LEFT JOIN answers a ON a.qid=q.id AND a.uid=? WHERE q.topic=? AND q.status='published'", (uid,tid)).fetchone()
            if counts[1] or topic['department'] == summary['department']:
                topics.append({'id':tid, **topic, 'total':counts[0], 'done':counts[1]})
        session = self.s.db.execute('SELECT topic,idx,qids,status,history FROM practice_sessions WHERE uid=?', (uid,)).fetchone()
        active = None
        if session:
            import json
            active = {'topic':session['topic'], 'done':max(session['idx'],len(json.loads(session['history']))),
                      'count':len(json.loads(session['qids'])), 'status':session['status']}
        activity=self.s.db.execute('SELECT first_seen,last_seen FROM user_activity WHERE uid=?',(uid,)).fetchone()
        current_exam=Exam(self.s).get(uid)
        return {'summary': summary, 'messenger':dict(row) if row else {}, 'topics':topics,
                'assignments': Results(self.s).assignments(uid), 'history':Results(self.s).history(uid,'archive',offset),
                'exams':Results(self.s).exams(uid), 'practice':active,'activity':dict(activity) if activity else {},
                'active_exam':{k:current_exam[k] for k in ('id','started','deadline','answered','count')} if current_exam.get('status')=='active' else None}

    def ticket(self, admin_digest, fmt, query='', debts=False):
        if fmt not in ('xlsx','csv'):
            raise StudyError('Выберите Excel или CSV')
        self.selected(query, debts)  # Validate the filter before issuing a ticket.
        token = secrets.token_urlsafe(32)
        with self.s.db:
            self.s.db.execute('DELETE FROM report_tickets WHERE expires<?', (time.time(),))
            self.s.db.execute('INSERT INTO report_tickets VALUES(?,?,?,?,?,?)',
                              (digest(token),admin_digest,fmt,query,int(debts),time.time()+300))
        name = 'training-report.xlsx' if fmt == 'xlsx' else 'training-csv.zip'
        return {'url':'/api/admin/download/'+token+'/'+name, 'filename':name, 'expires_in':300}

    def download(self, token, head=False):
        from .export import tables, workbook, csv_archive
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            row = self.s.db.execute('SELECT * FROM report_tickets WHERE digest=? AND expires>?', (digest(token),time.time())).fetchone()
            if not row or not self.valid_session(row['admin_digest']):
                raise AdminError('Ссылка устарела. Подготовьте файл заново')
            if not head:
                self.s.db.execute('DELETE FROM report_tickets WHERE digest=?', (digest(token),))
        buf = io.BytesIO()
        fmt = row['format']
        (workbook if fmt == 'xlsx' else csv_archive)(buf,tables(self.s,[r['uid'] for r in self.selected(row['query'],bool(row['debts']))]))
        owner=self.valid_session(row['admin_digest'])
        if not owner:raise AdminError('Сессия завершена. Войдите заново')
        self.s.audit(time.time(),owner['uid'],'portal_download:'+fmt)
        return buf.getvalue(), ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if fmt=='xlsx' else 'application/zip'), ('training-report.xlsx' if fmt=='xlsx' else 'training-csv.zip')
