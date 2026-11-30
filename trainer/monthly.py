"""Calendar-month assignments in Europe/Moscow; attempts share one frozen paper."""
import json
import random
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from .study import StudyError
from .user_locks import users as user_locks

MSK=ZoneInfo('Europe/Moscow')
LIMIT=3
PASS=7

def month_window(now):
    date=datetime.fromtimestamp(now,MSK)
    start=date.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    end=start.replace(year=start.year+1,month=1) if start.month==12 else start.replace(month=start.month+1)
    return start.strftime('%Y-%m'),start.timestamp(),end.timestamp()

def make_paper(store, department, exclude=()):
    pool=[json.loads(r[0]) for r in store.db.execute("SELECT data FROM questions WHERE department=? AND status='published'",(department,))]
    fresh=[q for q in pool if q['id'] not in exclude]
    if len(fresh)>=10:pool=fresh
    if len(pool)<10:raise StudyError('В отделе пока недостаточно вопросов для экзамена')
    advanced=[q for q in pool if q.get('difficulty')=='advanced']
    if len(advanced)>=10:pool=advanced
    random.shuffle(pool);selected=[];topics=set();cases=set()
    for q in pool:
        if q['topic'] not in topics and len(selected)<10:
            selected.append(q);topics.add(q['topic']);cases.add(q.get('case_id',q['id']))
    for q in pool:
        if len(selected)>=10:break
        if q.get('case_id',q['id']) not in cases:
            selected.append(q);cases.add(q.get('case_id',q['id']))
    for q in pool:
        if len(selected)>=10:break
        if q not in selected:selected.append(q)
    random.shuffle(selected);paper=[]
    for q in selected:
        order=random.sample(range(4),4)
        paper.append({**q,'options':[q['options'][i] for i in order],'correct':order.index(q['correct'])})
    return json.dumps(paper,ensure_ascii=False)

def grade(row):
    qs=json.loads(row['snapshot']);answers=json.loads(row['responses'])
    return sum(answers.get(str(i))==q['correct'] for i,q in enumerate(qs))

class Monthly:
    def __init__(self,store,clock=None):self.s=store;self.clock=clock or time.time
    def ensure(self,uid):
        period,start,end=month_window(self.clock())
        old=self.s.db.execute('SELECT * FROM monthly_exams WHERE uid=? AND period=?',(uid,period)).fetchone()
        if old:return old
        profile=self.s.db.execute('SELECT primary_department FROM user_profiles WHERE uid=?',(uid,)).fetchone()
        if not profile or not profile[0]:return None
        dep=profile[0]
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            old=self.s.db.execute('SELECT * FROM monthly_exams WHERE uid=? AND period=?',(uid,period)).fetchone()
            if old:return old
            profile=self.s.db.execute('SELECT primary_department FROM user_profiles WHERE uid=?',(uid,)).fetchone()
            if not profile or not profile[0]:return None
            dep=profile[0]
            self.s.db.execute("UPDATE exams SET status='expired',deadline=MIN(deadline,?),finished=MIN(deadline,?) WHERE uid=? AND status='active' AND started<?",(start,start,uid,start))
            # Adopt the current active/latest paper once. Earlier free-form exams stay archived.
            legacy=self.s.db.execute("SELECT * FROM exams WHERE uid=? AND assignment_id IS NULL AND origin!='legacy_unattempted' AND NOT(status!='active' AND responses='{}') AND started>=? AND started<? ORDER BY (status='active') DESC,(department=?) DESC,started DESC,rowid DESC LIMIT 1",(uid,start,end,dep)).fetchone()
            if legacy:dep=legacy['department']
            previous=self.s.db.execute('SELECT snapshot FROM monthly_exams WHERE uid=? AND department=? ORDER BY period DESC LIMIT 1',(uid,dep)).fetchone()
            exclude={q['id'] for q in json.loads(previous[0])} if previous else set()
            eid=secrets.token_hex(16);snapshot=legacy['snapshot'] if legacy else make_paper(self.s,dep,exclude)
            self.s.db.execute('INSERT INTO monthly_exams VALUES(?,?,?,?,?,?,?)',(eid,uid,period,dep,self.clock(),end,snapshot))
            if legacy:self.s.db.execute('UPDATE exams SET assignment_id=?,attempt_no=1,deadline=MIN(deadline,?) WHERE id=?',(eid,end,legacy['id']))
            self.s.db.execute('INSERT INTO exam_notices(assignment_id) VALUES(?)',(eid,))
        return self.s.db.execute('SELECT * FROM monthly_exams WHERE id=?',(eid,)).fetchone()
    def describe(self,row):
        now=self.clock()
        with self.s.db:
            self.s.db.execute("UPDATE exams SET status='expired',finished=deadline WHERE assignment_id=? AND status='active' AND deadline<=?",(row['id'],now))
        attempts=self.s.db.execute('SELECT * FROM exams WHERE assignment_id=? ORDER BY attempt_no',(row['id'],)).fetchall()
        passed=next((r for r in attempts if r['status']!='active' and grade(r)>=PASS),None)
        active=next((r for r in attempts if r['status']=='active'),None)
        remaining=max(0,LIMIT-len(attempts));closed=now>=row['due']
        status='passed' if passed else 'active' if active else 'unstarted' if closed and not attempts else 'failed' if len(attempts)>=LIMIT or closed else 'pending'
        return {'id':row['id'],'period':row['period'],'department':row['department'],'assigned':row['created'],'due':row['due'],
                'status':status,'passed_exam':passed['id'] if passed else None,'attempts_left':remaining,
                'can_retake':not passed and not active and not closed and remaining>0,
                'active_attempt':active['id'] if active else None,'attempts':[
                    {'id':r['id'],'number':r['attempt_no'],'started':r['started'],'finished':r['finished'],
                     'status':r['status'],'score':grade(r) if r['status']!='active' else None,'count':len(json.loads(r['snapshot']))} for r in attempts]}
    def catalog(self,uid):
        current=self.ensure(uid)
        rows=self.s.db.execute('SELECT * FROM monthly_exams WHERE uid=? ORDER BY period DESC',(uid,)).fetchall()
        items=[self.describe(r) for r in rows]
        groups={}
        for r in self.s.db.execute("SELECT * FROM exams WHERE uid=? AND assignment_id IS NULL AND status!='active' AND origin!='legacy_unattempted' AND responses!='{}' ORDER BY started DESC",(uid,)):
            period,_,due=month_window(r['started']);key=(period,r['department'])
            groups.setdefault(key,[]).append(r)
        for (period,department),attempts in groups.items():
            items.append({'id':'legacy-'+period+'-'+department,'period':period,'department':department,'legacy':True,
                'assigned':attempts[-1]['started'],'due':month_window(attempts[0]['started'])[2],
                'status':'passed' if any(grade(r)>=PASS for r in attempts) else 'failed','passed_exam':None,
                'attempts_left':0,'can_retake':False,'active_attempt':None,'attempts':[
                    {'id':r['id'],'number':i+1,'started':r['started'],'finished':r['finished'],'status':r['status'],'score':grade(r),'count':len(json.loads(r['snapshot']))} for i,r in enumerate(reversed(attempts))]})
        return {'current_id':current['id'] if current else None,'items':items,
                'next_assignment_at':month_window(self.clock())[2],'server_time':self.clock(),'timezone':'Europe/Moscow'}

class ExamScheduler:
    def __init__(self,path,api):self.path=path;self.api=api
    def tick(self):
        from .repository import Store
        from .adapters import APIError
        import logging
        store=Store(self.path)
        try:
            users=store.db.execute('SELECT uid FROM user_profiles WHERE primary_department IS NOT NULL').fetchall()
            monthly=Monthly(store)
            for user in users:
                try:monthly.ensure(user[0])
                except StudyError:continue
            pending=store.db.execute("SELECT n.assignment_id,m.uid,m.department,m.period,m.due FROM exam_notices n JOIN monthly_exams m ON m.id=n.assignment_id WHERE n.state='pending' AND n.next_attempt<=? AND m.due>? ORDER BY m.created LIMIT 20",(time.time(),time.time())).fetchall()
            for item in pending:
                with user_locks(item['uid']):
                    with store.db:
                        claimed=store.db.execute("UPDATE exam_notices SET state='sending',attempts=attempts+1,updated=? WHERE assignment_id=? AND state='pending'",(time.time(),item['assignment_id'])).rowcount
                    if not claimed:continue
                    try:
                        button=self.api.application_button(item['uid'])
                        entry='exam_'+item['assignment_id']
                        if button.get('type')=='open_app':button={**button,'payload':entry}
                        else:button={'url':self.api.launch_url(item['uid'],entry=entry)}
                        name=store.departments()[item['department']]['name']
                        self.api.send(item['uid'],f"Назначен ежемесячный экзамен · {item['period']}\n{name}\n\n10 вопросов · 15 минут · 3 попытки\nСдать до {datetime.fromtimestamp(item['due'],MSK).strftime('%d.%m.%Y %H:%M')} МСК. Нажмите кнопку, чтобы открыть экзамен в портале.",[[('Открыть экзамен',button)]])
                    except Exception as exc:
                        with store.db:store.db.execute("UPDATE exam_notices SET state=CASE WHEN attempts>=3 THEN 'failed' ELSE 'pending' END,next_attempt=?,updated=? WHERE assignment_id=?",(time.time()+900,time.time(),item['assignment_id']))
                        logging.getLogger('training').warning('exam_notice_failed: %s',type(exc).__name__)
                    else:
                        with store.db:store.db.execute("UPDATE exam_notices SET state='sent',updated=? WHERE assignment_id=?",(time.time(),item['assignment_id']))
        finally:store.close()
    def run(self,stop):
        from .repository import Store
        # A crash after remote acknowledgement is ambiguous; do not spam a duplicate automatically.
        store=Store(self.path)
        with store.db:store.db.execute("UPDATE exam_notices SET state='uncertain' WHERE state='sending'")
        store.close()
        while not stop.is_set():
            try:self.tick()
            except Exception:
                import logging
                logging.getLogger('training').exception('monthly_exam_scheduler_failed')
            stop.wait(30)
