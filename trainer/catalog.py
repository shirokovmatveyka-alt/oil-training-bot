import hashlib
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def normalized(text):
    return re.sub(r'[\W_]+', ' ', text.casefold().replace('ё','е'),flags=re.UNICODE).strip()

def fingerprint(text):
    return hashlib.sha256(normalized(text).encode()).hexdigest()

def validate(q, departments, topic_ids=None):
    required = ['id','department','topic','text','options','correct','hint','explanation','source','image']
    if not isinstance(q,dict) or any(k not in q for k in required):
        raise ValueError('Неполная карточка вопроса')
    if q['department'] not in departments or (topic_ids is not None and q['topic'] not in topic_ids):
        raise ValueError('Неизвестный отдел или тема')
    if not re.fullmatch(r'[a-z0-9_-]{3,90}',q['id']):
        raise ValueError('Некорректный ID')
    for key,limit in [('text',700),('hint',400),('explanation',900),('source',500)]:
        if not isinstance(q[key],str) or not 5<=len(q[key])<=limit:
            raise ValueError('Некорректное поле '+key)
    options=q['options']
    if not isinstance(options,list) or len(options)!=4 or any(not isinstance(o,str) or not 1<=len(o)<=180 for o in options):
        raise ValueError('Нужны четыре варианта')
    if len({normalized(o) for o in options})!=4 or type(q['correct']) is not int or q['correct'] not in range(4):
        raise ValueError('Варианты или индекс ответа некорректны')
    if q['image'] and (not isinstance(q['image'],str) or not re.fullmatch(r'assets/[a-zA-Z0-9_/-]+\.(png|jpg)',q['image']) or '..' in q['image']):
        raise ValueError('Изображение должно быть локальным файлом источника')
    if q['image'] and not q.get('image_source'):
        raise ValueError('У иллюстрации должен быть указан источник')
    return q

def is_similar(text, others):
    n=normalized(text)
    for other in others:
        b=normalized(other)
        if n==b or SequenceMatcher(None,n,b).ratio()>=0.90:
            return True
    return False

def load_seed():
    return json.loads((ROOT/'content/bank.json').read_text(encoding='utf-8'))
