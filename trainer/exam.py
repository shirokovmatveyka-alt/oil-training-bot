"""Ten questions, a persisted server deadline, and grading only at completion."""
import json
import random
import secrets
import time
from .study import Study,StudyError

class Exam:
    def __init__(self,store,clock=None):self.s=store;self.clock=clock or time.time
    def _row(self,uid,exam_id=None):
        if exam_id:return self.s.db.execute('SELECT * FROM exams WHERE uid=? AND id=?',(uid,exam_id)).fetchone()
        return self.s.db.execute("SELECT * FROM exams WHERE uid=? ORDER BY started DESC,rowid DESC LIMIT 1",(uid,)).fetchone()
    def _expire(self,row):
        if row and row['status']=='active' and self.clock()>=row['deadline']:
            self.s.db.execute("UPDATE exams SET status='expired',finished=deadline WHERE id=?",(row['id'],))
            return self._row(row['uid'],row['id'])
        return row
    def start(self,uid):
        user=Study(self.s).ensure(uid)
        if not user['department']:raise StudyError('Сначала выберите отдел')
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            active=self.s.db.execute("SELECT * FROM exams WHERE uid=? AND status='active'",(uid,)).fetchone()
            active=self._expire(active)
            if active and active['status']=='active':return self._state(active)
            rows=self.s.db.execute("SELECT data FROM questions WHERE department=? AND status='published'",(user['department'],)).fetchall()
            if len(rows)<10:raise StudyError('Для экзамена нужно не менее 10 заданий отдела')
            pool=[json.loads(row['data']) for row in rows]
            advanced=[q for q in pool if q.get('difficulty')=='advanced']
            if len(advanced)>=10:pool=advanced
            random.shuffle(pool);selected=[];topics=set();cases=set()
            # Cover topics first, then add distinct cases. Small legacy banks use
            # the fallback without changing the exact ten-question requirement.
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
            random.shuffle(selected);questions=[]
            for q in selected:
                order=random.sample(range(4),4)
                questions.append({**q,'options':[q['options'][i] for i in order],'correct':order.index(q['correct'])})
            now=self.clock();eid=secrets.token_hex(16)
            self.s.db.execute('INSERT INTO exams(id,uid,department,started,deadline,snapshot) VALUES(?,?,?,?,?,?)',
                (eid,uid,user['department'],now,now+900,json.dumps(questions,ensure_ascii=False)))
        return self.get(uid,eid)
    def _state(self,row):
        if not row:return {'exists':False}
        questions=json.loads(row['snapshot']);answers=json.loads(row['responses']);active=row['status']=='active'
        common={'exists':True,'id':row['id'],'department':row['department'],'status':row['status'],'started':row['started'],
                'deadline':row['deadline'],'server_time':self.clock(),'count':len(questions),'answered':len(answers),
                'remaining_seconds':max(0,int(row['deadline']-self.clock())) if active else 0,'index':row['cursor']}
        if active:
            q=questions[row['cursor']]
            return {**common,'selected_indices':[int(i) for i in answers],
                    'question':{'id':q['id'],'text':q['text'],'options':q['options'],
                                'image':'/'+q['image'] if q.get('image') and q.get('image_source') else None,
                                'selected':answers.get(str(row['cursor']))}}
        review=[]
        for i,q in enumerate(questions):
            selected=answers.get(str(i));good=selected==q['correct']
            review.append({'index':i,'text':q['text'],'selected':q['options'][selected] if selected is not None else None,
                           'correct':good,'correct_text':q['options'][q['correct']],'explanation':q['explanation'],'source_refs':q.get('source_refs',[])})
        score=sum(q['correct'] for q in review)
        return {**common,'score':score,'percent':round(score*100/len(questions)),'review':review}
    def get(self,uid,exam_id=None):
        with self.s.db:
            return self._state(self._expire(self._row(uid,exam_id)))
    def act(self,uid,exam_id,index=None,position=None,finish=False):
        with self.s.db:
            self.s.db.execute('BEGIN IMMEDIATE')
            row=self._expire(self._row(uid,exam_id))
            if not row:raise StudyError('Экзамен не найден')
            if row['status']!='active':return self._state(row)
            if finish:
                self.s.db.execute("UPDATE exams SET status='finished',finished=? WHERE id=?",(self.clock(),exam_id))
            else:
                if type(index) is not int or index not in range(10):raise StudyError('Неизвестный номер вопроса')
                answers=json.loads(row['responses'])
                if position is not None:
                    if type(position) is not int or position not in range(4):raise StudyError('Выберите вариант ответа')
                    answers[str(index)]=position
                self.s.db.execute('UPDATE exams SET cursor=?,responses=? WHERE id=?',(index,json.dumps(answers),exam_id))
            return self._state(self._row(uid,exam_id))
