"""One learning model shared by the chat and the mini app. No calendar gates."""
import json
import random
import secrets
import time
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
    def ensure(self,uid,track=True):
        if not isinstance(uid,str) or not uid.isascii() or not uid.isdigit() or len(uid)>20:
            raise StudyError('Некорректный профиль')
        with self.s.db:
            self.s.db.execute("INSERT OR IGNORE INTO users(uid,status,notify) VALUES(?,'approved',0)",(uid,))
            self.s.db.execute("UPDATE users SET status='approved',notify=0 WHERE uid=?",(uid,))
            now=time.time()
            if track:self.s.db.execute('INSERT INTO user_activity VALUES(?,?,?) ON CONFLICT(uid) DO UPDATE SET last_seen=excluded.last_seen',(uid,now,now))
        return self.s.user(uid)
    def department(self,uid,code,primary=False):
        self.ensure(uid)
        if code not in self.s.departments(True): raise StudyError('Выберите доступный отдел')
        with self.s.db:
            self.s.db.execute('UPDATE users SET department=? WHERE uid=?',(code,uid))
            self.s.db.execute('INSERT INTO user_profiles(uid,primary_department) VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET primary_department=CASE WHEN ? OR primary_department IS NULL THEN excluded.primary_department ELSE primary_department END,direction=NULL',(uid,code,int(primary)))
            self.s.db.execute('DELETE FROM practice_sessions WHERE uid=?',(uid,))
        return self.summary(uid)
    def direction(self,uid,code):
        user=self.ensure(uid)
        from .directions import allowed_ids
        if code is not None:allowed_ids(self.s,user['department'],code)
        with self.s.db:
            self.s.db.execute('UPDATE user_profiles SET direction=? WHERE uid=?',(code,uid))
            self.s.db.execute('DELETE FROM practice_sessions WHERE uid=?',(uid,))
        return self.summary(uid)
    def session(self,uid):
        return self.s.db.execute('SELECT * FROM practice_sessions WHERE uid=?',(uid,)).fetchone()
    def summary(self,uid,track=True):
        user=self.ensure(uid,track=track);dep=user['department'];topics=[]
        for tid,t in self.s.topics().items():
            if t['department']!=dep: continue
            r=self.s.db.execute('''SELECT COUNT(*) total,COUNT(a.qid) done,COALESCE(SUM(a.score),0) points
                FROM questions q LEFT JOIN answers a ON a.qid=q.id AND a.uid=?
                WHERE q.topic=? AND q.status='published' ''',(uid,tid)).fetchone()
            topics.append({'id':tid,'title':t['title'],'total':r['total'],'done':r['done'],'points':r['points']})
        r=self.s.db.execute('''SELECT COUNT(*) n,COALESCE(SUM(score=2),0) first,COALESCE(SUM(score),0) points
            FROM answers WHERE uid=?''',(uid,)).fetchone()
        done=sum(t['done'] for t in topics);total=sum(t['total'] for t in topics)
        with self.s.db:self.s.db.execute("UPDATE exams SET status='expired',finished=deadline WHERE uid=? AND status='active' AND deadline<=?",(uid,time.time()))
        active=self.session(uid)
        from .profile import Profile
        exams=self.s.db.execute("SELECT COUNT(DISTINCT COALESCE(assignment_id,id)),COALESCE(MAX(finished),0) FROM exams WHERE uid=? AND status!='active' AND origin!='legacy_unattempted'",(uid,)).fetchone()
        from .results import Results
        rating=Results(self.s).points(uid)
        from .directions import catalog
        identity=self.s.db.execute('SELECT primary_department,direction FROM user_profiles WHERE uid=?',(uid,)).fetchone()
        direction=identity['direction'] if identity else None
        if direction:
            from .directions import allowed_ids
            allowed=set(allowed_ids(self.s,dep,direction))
            for topic in topics:
                ids=[r[0] for r in self.s.db.execute("SELECT id FROM questions WHERE topic=? AND status='published'",(topic['id'],)) if r[0] in allowed]
                topic['total']=len(ids);topic['done']=sum(bool(self.s.db.execute('SELECT 1 FROM answers WHERE uid=? AND qid=?',(uid,qid)).fetchone()) for qid in ids)
            topics=[t for t in topics if t['total']]
        done=sum(t['done'] for t in topics);total=sum(t['total'] for t in topics)
        return {'primary_department':identity['primary_department'] if identity else None,'direction':direction,'directions':catalog(self.s,dep),'rating':rating,'uid':uid,'department':dep,'topics':topics,'done':done,'total':total,
                'percent':round(done*100/total) if total else 0,'answered':r['n'],'first_try':r['first'],
                'points':r['points'],'accuracy':round(r['first']*100/r['n']) if r['n'] else 0,
                'has_active':bool(active and active['status']=='active'),'profile':Profile(self.s).get(uid),'exams_completed':exams[0]}
    def reset_topic(self,uid,topic,confirmed=False):
        user=self.ensure(uid)
        if confirmed is not True:raise StudyError('Подтвердите сброс прогресса темы')
        if topic not in self.s.topics() or self.s.topics()[topic]['department']!=user['department']:raise StudyError('Выберите тему своего отдела')
        from .results import Results
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            # Save legacy completions before deleting the current-progress projection.
            for row in self.s.db.execute('SELECT a.*,q.data FROM answers a JOIN questions q ON q.id=a.qid WHERE a.uid=? AND q.topic=?',(uid,topic)).fetchall():
                q=json.loads(row['data'])
                if not self.s.db.execute('SELECT 1 FROM learning_history WHERE uid=? AND qid=?',(uid,q['id'])).fetchone():Results(self.s).record(uid,'legacy-'+q['id'],0,q,row['score'],None)
            self.s.db.execute('DELETE FROM answers WHERE uid=? AND qid IN (SELECT id FROM questions WHERE topic=?)',(uid,topic))
            self.s.db.execute('DELETE FROM practice_sessions WHERE uid=?',(uid,))
            self.s.audit(time.time(),uid,'topic_reset:'+topic)
        return self.start(uid,topic,replay=True)
    def start(self,uid,topic=None,replay=False):
        user=self.ensure(uid);dep=user['department']
        if dep not in self.s.departments(True): raise StudyError('Сначала выберите свой отдел')
        if topic and (topic not in self.s.topics() or self.s.topics()[topic]['department']!=dep):
            raise StudyError('Эта тема относится к другому отделу')
        if type(replay) is not bool or (replay and not topic):raise StudyError('Для повторения выберите тему')
        # Serialize session creation with submissions from another tab or chat.
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            active=self.session(uid)
            if not replay and active and active['status']=='active' and (not topic or active['topic']==topic):
                return self.current(uid)
            rows=self.s.db.execute('''SELECT q.id FROM questions q WHERE q.department=? AND q.status='published'
                AND (? IS NULL OR q.topic=?) AND (? OR NOT EXISTS(SELECT 1 FROM answers a WHERE a.uid=? AND a.qid=q.id))
                ORDER BY q.topic,q.id LIMIT ?''',(dep,topic,topic,replay,uid,1000)).fetchall()
            profile=self.s.db.execute('SELECT direction FROM user_profiles WHERE uid=?',(uid,)).fetchone()
            if profile and profile[0]:
                from .directions import allowed_ids
                allowed=set(allowed_ids(self.s,dep,profile[0]))
                if not allowed:raise StudyError('Банк этого направления ещё наполняется. Выберите другое направление или все темы отдела')
                rows=[r for r in rows if r[0] in allowed]
            if not replay and not topic:rows=rows[:5]
            if not rows: return {'complete':True,'question':None}
            qids=[r[0] for r in rows];orders=[random.sample(range(4),4) for _ in qids]
            self.s.db.execute('''INSERT OR REPLACE INTO practice_sessions(uid,day,token,qids,orders,topic,replay)
                VALUES(?,?,?,?,?,?,?)''',(uid,self.day(),secrets.token_hex(12),json.dumps(qids),json.dumps(orders),topic,int(replay)))
        return self.current(uid)
    def current(self,uid,index=None):
        s=self.session(uid)
        if not s:return {'complete':True,'question':None,'has_history':False,'questions':[]}
        ids=json.loads(s['qids']);cursor=s['cursor'] if index is None else index
        history=json.loads(s['history']);retries=json.loads(s['retries'])
        # Old sessions used a contiguous completed prefix; migrate it lazily into history.
        for i in range(s['idx']):
            if str(i) not in history:
                q=self.s.question(ids[i])
                history[str(i)]={'correct_text':q['options'][q['correct']],'explanation':q['explanation'],'source':q['source'],'source_refs':q.get('source_refs',[])}
        questions=[]
        for i,qid in enumerate(ids):
            result=history.get(str(i));score=result.get('score') if result else None
            status=('correct' if score==2 else 'hint' if score==1 else 'wrong' if score==0 else 'done') if result else ('retry' if str(i) in retries else 'pending')
            questions.append({'index':i,'status':status})
        common={'token':s['token'],'index':cursor,'count':len(ids),'replay':bool(s['replay']),
                'has_history':bool(history),'done':len(history),'can_previous':cursor>0,'can_next':cursor<len(ids)-1 or (s['status']=='done' and cursor==len(ids)-1),'questions':questions}
        if cursor>=len(ids):return {**common,'complete':True,'question':None}
        q=self.s.question(ids[cursor])
        if not q:raise StudyError('Вопрос обновлён. Откройте новое занятие')
        order=json.loads(s['orders'])[cursor];reviewed=str(cursor) in history;rejected=retries.get(str(cursor),[])
        return {**common,'complete':False,'reviewed':reviewed,'feedback':history.get(str(cursor)),'question':{
            'id':q['id'],'title':self.s.topics()[q['topic']]['title'],'text':q['text'],
            'options':[q['options'][i] for i in order],'rejected':[] if reviewed else rejected,
            'hint':q['hint'] if rejected and not reviewed else None,
            'image':('/'+q['image']) if q.get('image') and q.get('image_source') else None,
            'source_refs':q.get('source_refs',[]),'source':q['source']}}
    def navigate(self,uid,delta=None,index=None):
        s=self.session(uid)
        if not s:raise StudyError('Сначала откройте занятие')
        count=len(json.loads(s['qids']))
        if index is not None:
            if type(index) is not int or not 0<=index<count:raise StudyError('Вопрос не найден')
            cursor=index
        else:
            if type(delta) is not int or delta not in (-1,1):raise StudyError('Неизвестное направление')
            cursor=max(0,min(count if s['status']=='done' else count-1,s['cursor']+delta))
        with self.s.db:self.s.db.execute('UPDATE practice_sessions SET cursor=? WHERE uid=?',(cursor,uid))
        return self.current(uid)
    def answer(self,uid,token,index,position):
        self.ensure(uid)
        if type(index) is not int or type(position) is not int or position not in range(4):
            raise StudyError('Выберите вариант ответа')
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            s=self.session(uid)
            if not s or s['status']!='active' or token!=s['token'] or index!=s['cursor']:
                raise StudyError('Этот ответ уже обработан. Продолжите текущее занятие')
            ids=json.loads(s['qids']);history=json.loads(s['history']);retries=json.loads(s['retries'])
            if not 0<=index<len(ids) or str(index) in history or index<s['idx']:
                raise StudyError('Этот ответ уже обработан')
            rejected=retries.get(str(index),[])
            if position in rejected:raise StudyError('Этот вариант уже исключён')
            q=self.s.question(ids[index]);order=json.loads(s['orders'])[index]
            correct=order[position]==q['correct']
            if not correct and not rejected:
                retries[str(index)]=[position]
                self.s.db.execute('UPDATE practice_sessions SET retries=?,attempt=1,rejected=? WHERE uid=?',(json.dumps(retries),json.dumps([position]),uid))
                return {'retry':True,'correct':False,'hint':q['hint'],'lesson':self.current(uid)}
            score=2 if correct and not rejected else 1 if correct else 0
            feedback={'retry':False,'correct':correct,'correct_text':q['options'][q['correct']],
                      'explanation':q['explanation'],'source':q['source'],'source_refs':q.get('source_refs',[]),'score':score,'selected':position}
            # Preserve compatibility with sessions started before arbitrary navigation.
            for i in range(s['idx']):
                if str(i) not in history:
                    old=self.s.question(ids[i]);history[str(i)]={'correct_text':old['options'][old['correct']],'explanation':old['explanation'],'source':old['source']}
            history[str(index)]=feedback;retries.pop(str(index),None)
            next_index=next((i for i in range(len(ids)) if str(i) not in history),len(ids))
            cursor=next((i for i in range(index+1,len(ids)) if str(i) not in history),next_index)
            complete=next_index==len(ids)
            self.s.db.execute('INSERT OR IGNORE INTO answers VALUES(?,?,?,?)',(uid,q['id'],self.day(),score))
            self.s.db.execute('INSERT INTO practice_attempts VALUES(?,?,?,?,?,?)',(uid,token,index,q['id'],score,self.day()))
            from .results import Results
            Results(self.s).record(uid,token,index,{**q,'first_wrong':q['options'][order[rejected[0]]] if rejected else None},score,q['options'][order[position]])
            self.s.db.execute("UPDATE practice_sessions SET idx=?,cursor=?,attempt=0,rejected='[]',history=?,retries=?,status=? WHERE uid=?",(next_index,cursor,json.dumps(history),json.dumps(retries),'done' if complete else 'active',uid))
        return {**feedback,'lesson':self.current(uid)}
