import json
import sqlite3
import hashlib
import secrets
import time
from .catalog import fingerprint, validate

DEFAULTS={'daily_count':5,'notifications':False,'open_join':True,
          'auto_publish':False,'replenish':False,'sync_hours':24}

def password_hash(password,salt=None):
    salt=salt or secrets.token_hex(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),180000).hex()
    return salt+':'+digest

class Store:
    def __init__(self,path):
        self.db=sqlite3.connect(path,timeout=15)
        self.db.row_factory=sqlite3.Row
        self.db.executescript('''
        PRAGMA journal_mode=WAL;
        PRAGMA busy_timeout=15000;
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS departments(code TEXT PRIMARY KEY,data TEXT,enabled INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS topics(id TEXT PRIMARY KEY,data TEXT);
        CREATE TABLE IF NOT EXISTS questions(id TEXT PRIMARY KEY,department TEXT,topic TEXT,data TEXT,status TEXT,fp TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS users(uid TEXT PRIMARY KEY,department TEXT,status TEXT DEFAULT 'pending',notify INTEGER DEFAULT 1,notice TEXT);
        CREATE TABLE IF NOT EXISTS answers(uid TEXT,qid TEXT,day TEXT,score INTEGER,PRIMARY KEY(uid,qid));
        CREATE TABLE IF NOT EXISTS sessions(uid TEXT,day TEXT,token TEXT,qids TEXT,orders TEXT,idx INTEGER DEFAULT 0,
           attempt INTEGER DEFAULT 0,rejected TEXT DEFAULT '[]',status TEXT DEFAULT 'active',PRIMARY KEY(uid,day));
        CREATE TABLE IF NOT EXISTS auth(uid TEXT PRIMARY KEY,failures INTEGER DEFAULT 0,blocked REAL DEFAULT 0,expires REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS inputs(uid TEXT PRIMARY KEY,kind TEXT,data TEXT);
        CREATE TABLE IF NOT EXISTS audit(at REAL,uid TEXT,action TEXT);
        CREATE INDEX IF NOT EXISTS question_selection ON questions(department,status,topic);
        CREATE TABLE IF NOT EXISTS practice_sessions(uid TEXT PRIMARY KEY,day TEXT,token TEXT,qids TEXT,orders TEXT,
           idx INTEGER DEFAULT 0,attempt INTEGER DEFAULT 0,rejected TEXT DEFAULT '[]',status TEXT DEFAULT 'active',topic TEXT);
        CREATE TABLE IF NOT EXISTS web_sessions(digest TEXT PRIMARY KEY,uid TEXT,expires REAL);
        CREATE TABLE IF NOT EXISTS used_launch(digest TEXT PRIMARY KEY,expires REAL);
        CREATE TABLE IF NOT EXISTS user_profiles(uid TEXT PRIMARY KEY,full_name TEXT DEFAULT '',position TEXT DEFAULT '',preferences TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS practice_attempts(uid TEXT,token TEXT,idx INTEGER,qid TEXT,score INTEGER,day TEXT,PRIMARY KEY(uid,token,idx));
        CREATE TABLE IF NOT EXISTS exams(id TEXT PRIMARY KEY,uid TEXT,department TEXT,started REAL,deadline REAL,
           snapshot TEXT,responses TEXT DEFAULT '{}',cursor INTEGER DEFAULT 0,status TEXT DEFAULT 'active',finished REAL);
        CREATE UNIQUE INDEX IF NOT EXISTS exam_active ON exams(uid) WHERE status='active';
        CREATE TABLE IF NOT EXISTS user_activity(uid TEXT PRIMARY KEY,first_seen REAL,last_seen REAL);
        CREATE TABLE IF NOT EXISTS learning_history(id TEXT PRIMARY KEY,uid TEXT,qid TEXT,topic TEXT,at REAL,score INTEGER,snapshot TEXT,selected TEXT);
        CREATE INDEX IF NOT EXISTS history_user ON learning_history(uid,at);
        CREATE TABLE IF NOT EXISTS rating_scores(uid TEXT,qid TEXT,points INTEGER,PRIMARY KEY(uid,qid));
        CREATE TABLE IF NOT EXISTS exam_assignments(id TEXT PRIMARY KEY,uid TEXT,department TEXT,assigned REAL,due REAL,passed_exam TEXT);
        CREATE INDEX IF NOT EXISTS assignment_user ON exam_assignments(uid,department);
        CREATE TABLE IF NOT EXISTS web_search_cache(query_hash TEXT PRIMARY KEY,response TEXT,expires REAL);
        CREATE TABLE IF NOT EXISTS web_search_usage(id INTEGER PRIMARY KEY,uid TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS messenger_profiles(uid TEXT PRIMARY KEY,platform TEXT,username TEXT DEFAULT '',first_name TEXT DEFAULT '',last_name TEXT DEFAULT '',phone TEXT DEFAULT '',phone_consent REAL,updated REAL);
        CREATE TABLE IF NOT EXISTS admin_sessions(digest TEXT PRIMARY KEY,uid TEXT,web_digest TEXT,epoch INTEGER,expires REAL);
        CREATE TABLE IF NOT EXISTS admin_failures(uid TEXT PRIMARY KEY,failures INTEGER DEFAULT 0,blocked REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS public_profiles(uid TEXT PRIMARY KEY,slug TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS reset_requests(digest TEXT PRIMARY KEY,actor TEXT,target TEXT,mode TEXT,admin_digest TEXT,expires REAL);
        CREATE TABLE IF NOT EXISTS news_refresh(id INTEGER PRIMARY KEY CHECK(id=1),token TEXT,state TEXT,requested REAL,finished REAL,errors TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS monthly_exams(id TEXT PRIMARY KEY,uid TEXT,period TEXT,department TEXT,created REAL,due REAL,snapshot TEXT,UNIQUE(uid,period));
        CREATE TABLE IF NOT EXISTS exam_notices(assignment_id TEXT PRIMARY KEY,state TEXT DEFAULT 'pending',attempts INTEGER DEFAULT 0,next_attempt REAL DEFAULT 0,updated REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS news_items(url TEXT PRIMARY KEY,category TEXT,title TEXT,snippet TEXT,source TEXT,published REAL,fetched REAL);
        CREATE TABLE IF NOT EXISTS news_categories(url TEXT,category TEXT,PRIMARY KEY(url,category));
        CREATE INDEX IF NOT EXISTS news_category ON news_items(category,published);
        CREATE TABLE IF NOT EXISTS report_tickets(digest TEXT PRIMARY KEY,admin_digest TEXT,format TEXT,query TEXT,debts INTEGER,expires REAL);
        ''')
        with self.db:
            fields={r[1] for r in self.db.execute('PRAGMA table_info(practice_sessions)')}
            for name,definition in [('history',"TEXT DEFAULT '{}'"),('replay','INTEGER DEFAULT 0'),('cursor','INTEGER DEFAULT 0')]:
                if name not in fields:self.db.execute('ALTER TABLE practice_sessions ADD COLUMN '+name+' '+definition)
            # Existing v3 sessions resume at the next unanswered question.
            if 'cursor' not in fields:self.db.execute('UPDATE practice_sessions SET cursor=idx')
            if 'retries' not in fields:
                self.db.execute("ALTER TABLE practice_sessions ADD COLUMN retries TEXT DEFAULT '{}'")
                for row in self.db.execute('SELECT uid,idx,attempt,rejected FROM practice_sessions WHERE attempt>0').fetchall():
                    self.db.execute('UPDATE practice_sessions SET retries=? WHERE uid=?',(json.dumps({str(row['idx']):json.loads(row['rejected'])}),row['uid']))
            self.db.execute('''INSERT INTO rating_scores(uid,qid,points) SELECT uid,qid,CASE score WHEN 2 THEN 10 WHEN 1 THEN 4 ELSE 0 END FROM answers WHERE 1
                ON CONFLICT(uid,qid) DO UPDATE SET points=MAX(points,excluded.points)''')
            news_fields={r[1] for r in self.db.execute('PRAGMA table_info(news_items)')}
            if 'provider' not in news_fields:self.db.execute("ALTER TABLE news_items ADD COLUMN provider TEXT DEFAULT 'yandex'")
            self.db.execute('INSERT OR IGNORE INTO news_categories SELECT url,category FROM news_items')
            profile_fields={r[1] for r in self.db.execute('PRAGMA table_info(user_profiles)')}
            if 'primary_department' not in profile_fields:
                self.db.execute('ALTER TABLE user_profiles ADD COLUMN primary_department TEXT')
                self.db.execute('INSERT OR IGNORE INTO user_profiles(uid) SELECT uid FROM users')
                self.db.execute('UPDATE user_profiles SET primary_department=(SELECT department FROM users WHERE users.uid=user_profiles.uid)')
            if 'direction' not in profile_fields:self.db.execute('ALTER TABLE user_profiles ADD COLUMN direction TEXT')
            exam_fields={r[1] for r in self.db.execute('PRAGMA table_info(exams)')}
            if 'origin' not in exam_fields:
                self.db.execute("ALTER TABLE exams ADD COLUMN origin TEXT DEFAULT 'native'")
                if 'assignment_id' in exam_fields:
                    self.db.execute("""UPDATE exams SET origin='legacy_unattempted' WHERE responses='{}' AND status!='active' AND
                        (assignment_id IS NULL OR EXISTS(SELECT 1 FROM monthly_exams m WHERE m.id=exams.assignment_id AND exams.started<m.created-1))""")
                    self.db.execute("UPDATE exams SET assignment_id=NULL,attempt_no=NULL WHERE origin='legacy_unattempted'")
            if 'assignment_id' not in exam_fields:self.db.execute('ALTER TABLE exams ADD COLUMN assignment_id TEXT')
            if 'attempt_no' not in exam_fields:self.db.execute('ALTER TABLE exams ADD COLUMN attempt_no INTEGER')
            self.db.execute('CREATE UNIQUE INDEX IF NOT EXISTS exam_attempt_number ON exams(assignment_id,attempt_no) WHERE assignment_id IS NOT NULL')
            for k,v in DEFAULTS.items():
                self.db.execute('INSERT OR IGNORE INTO settings VALUES(?,?)',(k,json.dumps(v)))
    def get(self,key,default=None):
        r=self.db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        return json.loads(r[0]) if r else default
    def set(self,key,value):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(value,ensure_ascii=False)))
    def seed(self,bank):
        with self.db:
            for code,data in bank['departments'].items():
                self.db.execute('''INSERT INTO departments(code,data) VALUES(?,?) ON CONFLICT(code)
                    DO UPDATE SET data=excluded.data,enabled=1''',(code,json.dumps(data,ensure_ascii=False)))
            for uid,data in bank['topics'].items():
                self.db.execute('INSERT INTO topics VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',(uid,json.dumps(data,ensure_ascii=False)))
            for q in bank['questions']:
                validate(q,bank['departments'],bank['topics'])
                self.db.execute('''INSERT INTO questions VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    department=excluded.department,topic=excluded.topic,data=excluded.data,
                    status=excluded.status,fp=excluded.fp''',(q['id'],q['department'],q['topic'],json.dumps(q,ensure_ascii=False),q.get('status','published'),fingerprint(q['text'])))
    def departments(self,enabled=False):
        rows=self.db.execute('SELECT * FROM departments'+(' WHERE enabled=1' if enabled else '')).fetchall()
        return {r['code']:{**json.loads(r['data']),'enabled':bool(r['enabled'])} for r in rows}
    def topics(self):
        return {r['id']:json.loads(r['data']) for r in self.db.execute('SELECT * FROM topics')}
    def question(self,qid):
        r=self.db.execute('SELECT data FROM questions WHERE id=?',(qid,)).fetchone()
        return json.loads(r[0]) if r else None
    def user(self,uid):
        return self.db.execute('SELECT * FROM users WHERE uid=?',(uid,)).fetchone()
    def input(self,uid,kind=None,data=None):
        if kind is None:
            r=self.db.execute('SELECT kind,data FROM inputs WHERE uid=?',(uid,)).fetchone()
            return (r['kind'],json.loads(r['data'])) if r else ('',None)
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO inputs VALUES(?,?,?)',(uid,kind,json.dumps(data)))
    def audit(self,at,uid,action):
        with self.db:
            self.db.execute('INSERT INTO audit VALUES(?,?,?)',(at,uid,action))
    def close(self):
        self.db.close()
