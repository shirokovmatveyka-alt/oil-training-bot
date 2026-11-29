"""Compile authored, distinct prompts; never multiply questions by numeric substitutions."""
import json
import random
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from trainer.catalog import ROOT, validate, fingerprint


def build():
    departments={};topics={};questions=[];seen=set();counts={};topic_counts={}
    for line in (ROOT/'content/authoring.txt').read_text().splitlines():
        if not line:
            continue
        if line.startswith('@'):
            dep,name=line[1:].split('|',1)
            departments[dep]={'name':name,'enabled':True}
            counts[dep]=0;topic_counts[dep]=0
        elif line.startswith('#'):
            title,kind,summary=line[1:].split('|',2)
            topic_counts[dep]+=1
            topic=f'{dep}-{topic_counts[dep]:02}'
            topics[topic]={'department':dep,'title':title,'kind':kind,'summary':summary}
            local_idx=0
        elif line.startswith('='):
            options=line[1:].split('|')
            assert len(options)==5
        else:
            text,right,why,hint=line.split('~')
            correct=int(right)
            local_idx+=1;counts[dep]+=1
            uid=f'{topic}-{local_idx:02}'
            rng=random.Random(uid)
            wrong=rng.sample([x for i,x in enumerate(options) if i!=correct],3)
            final=[options[correct]]+wrong
            rng.shuffle(final)
            q=dict(id=uid,department=dep,topic=topic,text=text,options=final,correct=final.index(options[correct]),
                   hint=hint,explanation=why,source='Авторский учебный кейс v2; литература по направлению — content/sources.json.',image=f'assets/{uid}.png')
            validate(q,departments)
            fp=fingerprint(text)
            assert fp not in seen,text
            seen.add(fp);questions.append(q)
    assert all(c==40 for c in counts.values()),counts
    assert len(questions)==400
    result=dict(version=2,departments=departments,topics=topics,questions=questions)
    (ROOT/'content/bank.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(counts)
    return result

if __name__=='__main__':
    build()
