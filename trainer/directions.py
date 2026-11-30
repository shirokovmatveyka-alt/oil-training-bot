"""Activity directions are independent of academic topics; only explicit matches count."""
import re
from .study import StudyError
import json
from .catalog import ROOT
DIRECTIONS=json.loads((ROOT/'content/directions.json').read_text())

def matches(q,direction):
 if 'directions' in q:return direction['id'] in q['directions']
 return q['topic'] in direction.get('topics',[]) or any(re.search(p,q['text'],re.I) for p in direction.get('patterns',[]))
def allowed_ids(store,department,code):
 definitions=DIRECTIONS.get(department,[])
 direction=next((d for d in definitions if d['id']==code),None)
 if not direction:raise StudyError('Выберите направление своего отдела')
 import json
 return [r['id'] for r in store.db.execute("SELECT id,data FROM questions WHERE department=? AND status='published'",(department,)) if matches(json.loads(r['data']),direction)]
def catalog(store,department):
 questions=[json.loads(r[0]) for r in store.db.execute("SELECT data FROM questions WHERE department=? AND status='published'",(department,))]
 return [{'id':d['id'],'title':d['title'],'count':sum(matches(q,d) for q in questions)} for d in DIRECTIONS.get(department,[])]
