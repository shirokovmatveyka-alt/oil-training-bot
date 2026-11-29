"""Validated per-user identity and appearance preferences."""
import json
import re
from .study import StudyError

DEFAULTS={'mode':'light','palette':'blue','custom_color':'#005aa9','text_size':'normal'}
PALETTES={'blue':'#005aa9','teal':'#007f7a','slate':'#455e86','burgundy':'#9b2948','custom':None}

class Profile:
    def __init__(self,store):self.s=store
    def get(self,uid):
        r=self.s.db.execute('SELECT * FROM user_profiles WHERE uid=?',(uid,)).fetchone()
        name=r['full_name'] if r else '';position=r['position'] if r else ''
        prefs={**DEFAULTS,**(json.loads(r['preferences']) if r else {})}
        return {'full_name':name,'position':position,'complete':bool(name and position),'preferences':prefs}
    @staticmethod
    def name(value):
        if not isinstance(value,str):raise StudyError('Укажите ФИО')
        value=' '.join(value.split())
        if not 4<=len(value)<=140 or len(value.split())<2 or any(not (c.isalpha() or c in " -.'’") for c in value):
            raise StudyError('Введите фамилию и имя, при наличии — отчество (до 140 символов)')
        return value
    @staticmethod
    def position(value):
        if not isinstance(value,str):raise StudyError('Укажите должность')
        value=' '.join(value.split())
        if not 2<=len(value)<=120 or any(ord(c)<32 for c in value):raise StudyError('Должность: от 2 до 120 символов')
        return value
    def save(self,uid,full_name,position):
        full_name=self.name(full_name);position=self.position(position)
        with self.s.db:
            self.s.db.execute('''INSERT INTO user_profiles(uid,full_name,position) VALUES(?,?,?)
                ON CONFLICT(uid) DO UPDATE SET full_name=excluded.full_name,position=excluded.position''',(uid,full_name,position))
            self.s.db.execute("DELETE FROM inputs WHERE uid=? AND kind LIKE 'profile:%'",(uid,))
        return self.get(uid)
    def preferences(self,uid,settings):
        if not isinstance(settings,dict) or set(settings)-set(DEFAULTS):raise StudyError('Неизвестная настройка оформления')
        value={**self.get(uid)['preferences'],**settings}
        if value['mode'] not in ('light','dark','system') or value['palette'] not in PALETTES or value['text_size'] not in ('small','normal','large'):
            raise StudyError('Выберите настройки из предложенного списка')
        if not isinstance(value['custom_color'],str) or not re.fullmatch('#[0-9a-fA-F]{6}',value['custom_color']):raise StudyError('Цвет должен быть в формате #005aa9')
        with self.s.db:
            self.s.db.execute('''INSERT INTO user_profiles(uid,preferences) VALUES(?,?)
                ON CONFLICT(uid) DO UPDATE SET preferences=excluded.preferences''',(uid,json.dumps(value)))
        return self.get(uid)
