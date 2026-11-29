#!/usr/bin/env python3
"""Rebuild v5 additions without replacing old question IDs or results."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from technical_cases import CASES
import cases_transport,cases_energy,cases_mechanics,cases_dispatch
from trainer.catalog import validate,fingerprint
bank=json.loads((ROOT/'content/bank.json').read_text())
library=json.loads((ROOT/'content/library.json').read_text());books={b['id']:b for b in library}
# References are reading/model foundations, never claims of verbatim textbook tests.
refs={
 'transport-01':[('tpu-pipeline',89)],'transport-02':[('tpu-pipeline',90)],'transport-03':[('tpu-pipeline',125)],
 'transport-04':[('tpu-pipeline',110)],'transport-05':[('tpu-pipeline',121)],'transport-06':[('tpu-pipeline',102)],
 'transport-07':[('tpu-pipeline',50),('ulstu-reliability',10)],'transport-08':[('ulstu-economics',110)],
 'energy-01':[('ulstu-substation',5)],'energy-02':[('ulstu-apparatus',26)],'energy-03':[('ulstu-apparatus',26)],
 'energy-04':[('ulstu-substation',8)],'energy-05':[('ulstu-substation',12)],'energy-06':[('spbstu-machines',3)],
 'energy-07':[('ulstu-apparatus',33)],'energy-08':[('ulstu-substation',9),('ulstu-economics',110)],
 'mechanics-01':[('ulstu-reliability',10)],'mechanics-02':[('ulstu-reliability',70)],'mechanics-03':[('ulstu-reliability',10)],
 'mechanics-04':[('ulstu-hydraulics',55),('tpu-pipeline',110)],'mechanics-05':[('ulstu-hydraulics',55)],
 'mechanics-06':[('ulstu-reliability',10)],'mechanics-07':[('ulstu-reliability',70)],'mechanics-08':[('ulstu-economics',110)],
 'dispatch-01':[('tpu-pipeline',110)],'dispatch-02':[('tpu-pipeline',102)],'dispatch-03':[('ulstu-reliability',70)],
 'dispatch-04':[('tpu-pipeline',110)],'dispatch-05':[('tpu-pipeline',102)],'dispatch-06':[('ulstu-hydraulics',53)],
 'dispatch-07':[('ulstu-reliability',70)],'dispatch-08':[('ulstu-reliability',10)],
}
base=[q for q in bank['questions'] if not q['id'].startswith('v5-')];new=[];cases=[]
for topic,items in CASES.items():
 assert len(items)==5,(topic,len(items))
 for ci,(context,checks,source) in enumerate(items,1):
  case_id=f'{topic}-case-{ci:02}'
  for qi,(prompt,options,solution,hint) in enumerate(checks,1):
   references=[{'title':books[bid]['title'],'url':books[bid]['download_url'],'relation':'recommended_reading'} for bid,page in refs[topic]]
   q={'id':f'v5-{topic}-{ci:02}-{qi:02}','department':bank['topics'][topic]['department'],'topic':topic,
    'text':context+'\n\n'+prompt,'options':options,'correct':0,'hint':hint,'explanation':solution,
    'source':'Авторский расчётный или ситуационный кейс. Литература — основа модели и рекомендуемое чтение; числа и формулировки составлены для курса.',
    'image':'','source_refs':references,'provenance':'worked_case','difficulty':'advanced','case_id':case_id}
   validate(q,bank['departments'],bank['topics']);new.append(q)
  cases.append({'id':case_id,'topic':topic,'checks':5})
bank['questions']=base+new
assert len({fingerprint(q['text']) for q in bank['questions']})==len(bank['questions'])
assert len(CASES)==32 and len(new)==800
for topic in CASES:assert sum(q['topic']==topic for q in bank['questions'])>=30
(ROOT/'content/bank.json').write_text(json.dumps(bank,ensure_ascii=False,indent=2)+'\n')
(ROOT/'content/technical-coverage.json').write_text(json.dumps({'version':'5.0.0','technical_departments':['transport','energy','mechanics','dispatch'],'topics':32,'worked_cases':len(cases),'new_questions':len(new),'minimum_per_topic':30,'cases':cases},ensure_ascii=False,indent=2)+'\n')
print(f'Published {len(new)} new questions from {len(cases)} fixed cases; total {len(bank["questions"])}')
