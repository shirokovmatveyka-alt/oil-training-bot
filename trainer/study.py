"""One learning model shared by the chat and the mini app. No calendar gates."""
import json
import random
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

TZ=ZoneInfo('Europe/Moscow')

class StudyError(ValueError):
    pass

class Study:
    def __init__(self,store,clock=None):
        self.s=store
        self.clock=clock or (lambda:datetime.now(TZ))
    def day(self):
        return self.clock().astimezone(TZ).date().isoformat()
    def ensure(self,uid):
        if not isinstance(uid,str) or not uid.isascii() or not uid.isdigit() or len(uid)>20:
            raise StudyError('Некорректный профиль')
        with self.s.db:
            self.s.db.execute("INSERT OR IGNORE INTO users(uid,status,notify) VALUES(?,'approved',0)",(uid,))
            self.s.db.execute("UPDATE users SET status='approved',notify=0 WHERE uid=?",(uid,))
        return self.s.user(uid)
    def department(self,uid,code):
        self.ensure(uid)
        if code not in self.s.departments(True): raise StudyError('Выберите доступный отдел')
        with self.s.db:
            self.s.db.execute('UPDATE users SET department=? WHERE uid=?',(code,uid))
            self.s.db.execute('DELETE FROM practice_sessions WHERE uid=?',(uid,))
        return self.summary(uid)
    def session(self,uid):
        return self.s.db.execute('SELECT * FROM practice_sessions WHERE uid=?',(uid,)).fetchone()
    def summary(self,uid):
        user=self.ensure(uid);dep=user['department'];topics=[]
        for tid,t in self.s.topics().items():
            if t['department']!=dep: continue
            r=self.s.db.execute('''SELECT COUNT(*) total,COUNT(a.qid) done,COALESCE(SUM(a.score),0) points
                FROM questions q LEFT JOIN answers a ON a.qid=q.id AND a.uid=?
                WHERE q.topic=? AND q.status='published' ''',(uid,tid)).fetchone()
            topics.append({'id':tid,'title':t['title'],'total':r['total'],'done':r['done'],'points':r['points']})
        r=self.s.db.execute('''SELECT COUNT(*) n,COALESCE(SUM(score=2),0) first,COALESCE(SUM(score),0) points
            FROM answers WHERE uid=?''',(uid,)).fetchone()
        done=sum(t['done'] for t in topics);total=sum(t['total'] for t in topics)
        active=self.session(uid)
        return {'uid':uid,'department':dep,'topics':topics,'done':done,'total':total,
                'percent':round(done*100/total) if total else 0,'answered':r['n'],'first_try':r['first'],
                'points':r['points'],'accuracy':round(r['first']*100/r['n']) if r['n'] else 0,
                'has_active':bool(active and active['status']=='active')}
    def start(self,uid,topic=None):
        user=self.ensure(uid);dep=user['department']
        if dep not in self.s.departments(True): raise StudyError('Сначала выберите свой отдел')
        if topic and (topic not in self.s.topics() or self.s.topics()[topic]['department']!=dep):
            raise StudyError('Эта тема относится к другому отделу')
        # Serialize session creation with submissions from another tab or chat.
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            active=self.session(uid)
            if active and active['status']=='active' and (not topic or active['topic']==topic):
                return self.current(uid)
            rows=self.s.db.execute('''SELECT q.id FROM questions q WHERE q.department=? AND q.status='published'
                AND (? IS NULL OR q.topic=?) AND NOT EXISTS(SELECT 1 FROM answers a WHERE a.uid=? AND a.qid=q.id)
                ORDER BY q.topic,q.id LIMIT 5''',(dep,topic,topic,uid)).fetchall()
            if not rows: return {'complete':True,'question':None}
            qids=[r[0] for r in rows];orders=[random.sample(range(4),4) for _ in qids]
            self.s.db.execute('''INSERT OR REPLACE INTO practice_sessions(uid,day,token,qids,orders,topic)
                VALUES(?,?,?,?,?,?)''',(uid,self.day(),secrets.token_hex(12),json.dumps(qids),json.dumps(orders),topic))
        return self.current(uid)
    def current(self,uid):
        s=self.session(uid)
        if not s or s['status']!='active': return {'complete':True,'question':None}
        ids=json.loads(s['qids']);q=self.s.question(ids[s['idx']])
        if not q: raise StudyError('Вопрос обновлён. Откройте новое занятие')
        order=json.loads(s['orders'])[s['idx']]
        return {'complete':False,'token':s['token'],'index':s['idx'],'count':len(ids),'question':{
            'id':q['id'],'title':self.s.topics()[q['topic']]['title'],'text':q['text'],
            'options':[q['options'][i] for i in order],'rejected':json.loads(s['rejected']),
            'hint':q['hint'] if s['attempt'] else None,
            'image':('/'+q['image']) if q.get('image') and q.get('image_source') else None,
            'source_refs':q.get('source_refs',[]),'source':q['source']}}
    def answer(self,uid,token,index,position):
        self.ensure(uid)
        if type(index) is not int or type(position) is not int or position not in range(4):
            raise StudyError('Выберите вариант ответа')
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            s=self.session(uid)
            if not s or s['status']!='active' or token!=s['token'] or index!=s['idx']:
                raise StudyError('Этот ответ уже обработан. Продолжите текущее занятие')
            rejected=json.loads(s['rejected'])
            if position in rejected: raise StudyError('Этот вариант уже исключён')
            ids=json.loads(s['qids']);q=self.s.question(ids[index]);order=json.loads(s['orders'])[index]
            correct=order[position]==q['correct']
            if not correct and s['attempt']==0:
                self.s.db.execute('UPDATE practice_sessions SET attempt=1,rejected=? WHERE uid=?',(json.dumps([position]),uid))
                return {'retry':True,'correct':False,'hint':q['hint'],'lesson':self.current(uid)}
            score=2 if correct and s['attempt']==0 else 1 if correct else 0
            complete=index+1>=len(ids)
            self.s.db.execute('INSERT OR IGNORE INTO answers VALUES(?,?,?,?)',(uid,q['id'],self.day(),score))
            self.s.db.execute("UPDATE practice_sessions SET idx=idx+1,attempt=0,rejected='[]',status=? WHERE uid=?",('done' if complete else 'active',uid))
        return {'retry':False,'correct':correct,'correct_text':q['options'][q['correct']],
                'explanation':q['explanation'],'source':q['source'],'source_refs':q.get('source_refs',[]),
                'score':score,'lesson':self.current(uid)}
