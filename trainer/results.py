"""Personal learning history, non-farmable points and explicit exam assignments."""
import json,time,secrets
from .study import StudyError

PASS_SCORE=7
ASSIGNMENT_DAYS=7

class Results:
 def __init__(self,store,clock=None):self.s=store;self.clock=clock or time.time
 def points(self,uid):
  practice=self.s.db.execute('SELECT COALESCE(SUM(points),0) FROM rating_scores WHERE uid=?',(uid,)).fetchone()[0]
  best={}
  for r in self.s.db.execute("SELECT department,snapshot,responses FROM exams WHERE uid=? AND status!='active'",(uid,)):
   qs=json.loads(r['snapshot']);rs=json.loads(r['responses']);score=sum(rs.get(str(i))==q['correct'] for i,q in enumerate(qs))
   best[r['department']]=max(best.get(r['department'],0),score*5)
  return {'practice':practice,'exam':sum(best.values()),'total':practice+sum(best.values()),'rules':'Задание: 10 баллов с первого раза, 4 после подсказки, 0 при ошибке. Для рейтинга хранится лучший результат по каждому вопросу. Экзамен: 5 баллов за верный ответ, учитывается лучший экзамен каждого отдела. Повторения и сброс не добавляют баллы повторно.'}
 def record(self,uid,token,index,q,score,selected):
  snapshot={k:q[k] for k in ('text','options','correct','explanation','topic','department','source')}
  snapshot['source_refs']=q.get('source_refs',[]);snapshot['first_wrong']=q.get('first_wrong')
  self.s.db.execute('INSERT OR IGNORE INTO learning_history VALUES(?,?,?,?,?,?,?,?)',(uid+':'+token+':'+str(index),uid,q['id'],q['topic'],self.clock(),score,json.dumps(snapshot,ensure_ascii=False),selected))
  points={2:10,1:4,0:0}[score]
  self.s.db.execute('INSERT INTO rating_scores VALUES(?,?,?) ON CONFLICT(uid,qid) DO UPDATE SET points=MAX(points,excluded.points)',(uid,q['id'],points))
 def history(self,uid,filter='all',offset=0):
  if filter not in ('all','first','errors','archive','exams'):raise StudyError('Неизвестный фильтр')
  if type(offset) is not int or offset<0:raise StudyError('Неизвестная страница')
  if filter=='exams':return self.exams(uid,offset)
  # Current completed tasks plus an immutable attempt history, including before resets.
  rows=[];seen=set()
  for r in self.s.db.execute('SELECT * FROM learning_history WHERE uid=? ORDER BY at DESC,id DESC',(uid,)):
   if r['qid'] in seen:continue
   seen.add(r['qid']);q=json.loads(r['snapshot'])
   rows.append({'id':r['id'],'qid':r['qid'],'topic':r['topic'],'text':q['text'],'score':r['score'],'at':r['at'],'current':False})
  for r in self.s.db.execute('SELECT a.*,q.data FROM answers a JOIN questions q ON q.id=a.qid WHERE a.uid=?',(uid,)):
   q=json.loads(r['data']);entry=next((x for x in rows if x['qid']==r['qid']),None)
   if entry:entry.update(current=True,current_score=r['score'])
   else:rows.append({'id':'current:'+r['qid'],'qid':r['qid'],'topic':q['topic'],'text':q['text'],'score':r['score'],'current_score':r['score'],'at':None,'current':True})
  if filter=='first':rows=[r for r in rows if r['current'] and r.get('current_score')==2]
  elif filter=='errors':rows=[r for r in rows if r['current'] and r.get('current_score')!=2]
  elif filter=='all':rows=[r for r in rows if r['current']]
  return {'items':rows[offset:offset+20],'total':len(rows),'offset':offset,'filter':filter}
 def question(self,uid,qid):
  q=self.s.question(qid)
  rows=self.s.db.execute('SELECT * FROM learning_history WHERE uid=? AND qid=? ORDER BY at DESC,id DESC',(uid,qid)).fetchall()
  current=self.s.db.execute('SELECT score FROM answers WHERE uid=? AND qid=?',(uid,qid)).fetchone()
  if not rows and not current:raise StudyError('История задания не найдена')
  snapshot=json.loads(rows[0]['snapshot']) if rows else q
  return {'qid':qid,'text':snapshot['text'],'correct_text':snapshot['options'][snapshot['correct']],'explanation':snapshot['explanation'],'source_refs':snapshot.get('source_refs',[]),
   'current':bool(current),'score':current[0] if current else None,'attempts':[{'at':r['at'],'score':r['score'],'selected':r['selected'],'first_wrong':json.loads(r['snapshot']).get('first_wrong')} for r in rows],
   'legacy_score':current[0] if current and not rows else None}
 def exams(self,uid,offset=0):
  from .exam import Exam
  exam=Exam(self.s,self.clock)
  ids=[r[0] for r in self.s.db.execute('SELECT id FROM exams WHERE uid=? ORDER BY started DESC,rowid DESC',(uid,))]
  items=[]
  for eid in ids:
   e=exam.get(uid,eid)
   if e['status']!='active':items.append({k:e[k] for k in ('id','department','started','status','score','count','percent')})
  return {'items':items[offset:offset+20],'total':len(items),'offset':offset,'filter':'exams'}
 def assign(self,uid,department):
  now=self.clock()
  if not self.s.db.execute('SELECT 1 FROM exam_assignments WHERE uid=? AND department=?',(uid,department)).fetchone():
   self.s.db.execute('INSERT INTO exam_assignments VALUES(?,?,?,?,?,NULL)',(secrets.token_hex(12),uid,department,now,now+ASSIGNMENT_DAYS*86400))
 def assignments(self,uid):
  # Expired active exams are finalized before assessing debts.
  from .exam import Exam
  Exam(self.s,self.clock).get(uid)
  out=[]
  for r in self.s.db.execute('SELECT * FROM exam_assignments WHERE uid=? ORDER BY assigned DESC',(uid,)).fetchall():
   passed=None
   for e in self.s.db.execute("SELECT id,snapshot,responses FROM exams WHERE uid=? AND department=? AND status!='active' AND started>=? ORDER BY started DESC",(uid,r['department'],r['assigned'])):
    qs=json.loads(e['snapshot']);rs=json.loads(e['responses'])
    if sum(rs.get(str(i))==q['correct'] for i,q in enumerate(qs))>=PASS_SCORE:passed=e['id'];break
   status='passed' if passed else 'overdue' if self.clock()>r['due'] else 'pending'
   if r['passed_exam']!=passed:
    with self.s.db:self.s.db.execute('UPDATE exam_assignments SET passed_exam=? WHERE id=?',(passed,r['id']))
   out.append({'id':r['id'],'department':r['department'],'due':r['due'],'status':status,'passed_exam':passed})
  return out
