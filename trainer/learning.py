import json
import random
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo
from .catalog import ROOT
from .paths import asset_path
from .adapters import APIError

TZ=ZoneInfo('Europe/Moscow')
HOME=[[('🚀 Начать занятие','lesson')],[('🏢 Мой отдел','departments'),('📊 Мой прогресс','stats')],[('🗺 Учебный план','plan'),('🔔 Уведомления','notify')],[('📖 Литература','sources'),('🆔 Мой ID','id')]]

class Learning:
    def __init__(self,store,api,admins,clock=None):
        self.s=store;self.api=api;self.admins=set(admins)
        self.clock=clock or (lambda:datetime.now(TZ))
        from .admin import Admin
        self.admin=Admin(self)
    def now(self):
        return self.clock().astimezone(TZ)
    def day(self):
        return self.now().date().isoformat()
    def window(self):
        return self.s.get('start')<=self.now().strftime('%H:%M')<self.s.get('end')
    def send(self,uid,text,rows=None):
        return self.api.send(uid,text,rows)
    def home(self,uid):
        user=self.s.user(uid);deps=self.s.departments()
        department=deps.get(user['department'],{}).get('name','Не выбран')
        rows=HOME+([[('⚙️ Управление ботом','adm:home')]] if uid in self.admins else [])
        status='Доступ открыт' if user['status']=='approved' else 'Ожидается одобрение администратора'
        if not self.admins:
            status='Владелец ещё не назначен. Ваш ID доступен по кнопке «Мой ID». Это не останавливает бота.'
        return self.send(uid,f'🛢 НЕФТЬ · ПРАКТИКА\n\nЗдравствуйте! Здесь короткие занятия, инженерные задачи и разбор решений для вашего отдела.\n\n🏢 {department}\n🕘 {self.s.get("start")}–{self.s.get("end")} МСК · ежедневно\n📚 До {self.s.get("daily_count")} новых вопросов за занятие\n🔑 {status}\n\nВыберите действие ниже.\nМатериалы авторские; это учебный тренажёр, не официальная аттестация предприятия.',rows)
    def handle(self,uid,text):
        if not uid.isdigit():
            return
        if len(text)>1500:
            return self.send(uid,'Сообщение слишком длинное. Используйте кнопки меню.')
        with self.s.db:
            status='approved' if uid in self.admins or self.s.get('open_join') else 'pending'
            self.s.db.execute('INSERT OR IGNORE INTO users(uid,status) VALUES(?,?)',(uid,status))
            if uid in self.admins:
                self.s.db.execute("UPDATE users SET status='approved' WHERE uid=?",(uid,))
        if text in ('/id','id'):
            return self.send(uid,f'🆔 Ваш ID: {uid}')
        if text.startswith('adm:') or text=='/admin' or self.s.input(uid)[0].startswith('admin:'):
            if text in ('/start','/cancel','home'):
                self.s.input(uid,'',None)
                return self.home(uid)
            return self.admin.handle(uid,text)
        if text in ('/start','/menu','/cancel','home'):
            if text=='/start':
                self.api.photo(uid,ROOT/'assets/welcome.png','🛢 Добро пожаловать в учебный тренажёр')
            self.s.input(uid,'',None)
            return self.home(uid)
        if text in ('departments','/courses'):
            deps=self.s.departments(True)
            return self.send(uid,'🏢 ВЫБЕРИТЕ ОТДЕЛ\n\nБанк и прогресс будут подобраны под специализацию.',[[(c['name'],'dept:'+code)] for code,c in deps.items()]+[[('← Главное меню','home')]])
        if text.startswith('dept:'):
            code=text[5:]
            if code not in self.s.departments(True):
                return self.send(uid,'Этот отдел сейчас недоступен.')
            with self.s.db:
                self.s.db.execute('UPDATE users SET department=? WHERE uid=?',(code,uid))
            return self.send(uid,'✅ Отдел выбран. Начатое сегодня занятие сохранит свои вопросы.',[[('🚀 К занятию','lesson'),('← Меню','home')]])
        if self.s.user(uid)['status']!='approved':
            return self.send(uid,f'🔐 Заявка ожидает одобрения. Ваш ID: {uid}.\nАдминистратор увидит её в меню «Участники».',[[('🏢 Выбрать отдел','departments'),('← Меню','home')]])
        if text in ('lesson','/lesson'):
            return self.lesson(uid)
        if text.startswith('answer:'):
            return self.answer(uid,text)
        if text=='sources':
            refs=json.loads((ROOT/'content/sources.json').read_text())
            lines=[r['title']+'\n'+r['url'] for r in refs['recommended_books']]
            return self.send(uid,'📖 РЕКОМЕНДОВАННАЯ ЛИТЕРАТУРА\n\nВопросы авторские; ссылки — для дальнейшего изучения. Полные тексты некоторых книг требуют регистрации.\n\n'+'\n\n'.join(lines),[[('← Меню','home')]])
        if text in ('stats','/stats'):
            rows=self.s.db.execute('SELECT * FROM answers WHERE uid=?',(uid,)).fetchall()
            first=sum(r['score']==2 for r in rows);second=sum(r['score']==1 for r in rows)
            points=sum(r['score'] for r in rows)
            return self.send(uid,f'📊 ВАШ ПРОГРЕСС\n\nРазобрано вопросов: {len(rows)}\n✅ С первого раза: {first}\n💡 После подсказки: {second}\n📝 С разбором ошибки: {len(rows)-first-second}\n🏅 Баллы: {points}/{2*len(rows)}\n\nУже разобранные вопросы повторно не выдаются.',[[('🚀 Продолжить','lesson'),('← Меню','home')]])
        if text in ('plan','/plan'):
            dep=self.s.user(uid)['department']
            if dep not in self.s.departments(True):
                return self.handle(uid,'departments')
            lines=[]
            for tid,t in self.s.topics().items():
                if t['department']!=dep:
                    continue
                count=self.s.db.execute("SELECT COUNT(*) FROM questions WHERE topic=? AND status='published'",(tid,)).fetchone()[0]
                done=self.s.db.execute('SELECT COUNT(*) FROM answers a JOIN questions q ON q.id=a.qid WHERE a.uid=? AND q.topic=?',(uid,tid)).fetchone()[0]
                lines.append(f'{"✅" if done>=count and count else "📘"} {t["title"]} · {done}/{count}')
            return self.send(uid,'🗺 ВАШ УЧЕБНЫЙ МАРШРУТ\n\n'+'\n'.join(lines),[[('← Меню','home')]])
        if text=='notify':
            new=not self.s.user(uid)['notify']
            with self.s.db:
                self.s.db.execute('UPDATE users SET notify=? WHERE uid=?',(int(new),uid))
            return self.send(uid,'🔔 Уведомления включены.' if new else '🔕 Уведомления выключены.',[[('← Меню','home')]])
        return self.home(uid)
    def session(self,uid):
        return self.s.db.execute('SELECT * FROM sessions WHERE uid=? AND day=?',(uid,self.day())).fetchone()
    def lesson(self,uid):
        if not self.window():
            return self.send(uid,f'🕘 Занятия открываются ежедневно с {self.s.get("start")} до {self.s.get("end")} МСК.\nПрогресс и план доступны всегда.',[[('📊 Прогресс','stats'),('← Меню','home')]])
        existing=self.session(uid)
        if existing:
            if existing['status']!='active':
                return self.send(uid,'🌟 Сегодняшнее занятие завершено. Следующая порция новых вопросов — завтра.',[[('📊 Прогресс','stats'),('← Меню','home')]])
            return self.ask(uid)
        dep=self.s.user(uid)['department']
        if dep not in self.s.departments(True):
            return self.handle(uid,'departments')
        rows=self.s.db.execute("SELECT q.id FROM questions q WHERE q.department=? AND q.status='published' AND NOT EXISTS(SELECT 1 FROM answers a WHERE a.uid=? AND a.qid=q.id) ORDER BY q.topic,q.id LIMIT ?",(dep,uid,self.s.get('daily_count'))).fetchall()
        if not rows:
            return self.send(uid,'🎓 Все опубликованные вопросы вашего отдела разобраны. Новые появятся после пополнения банка. Можно выбрать другой отдел.',[[('🏢 Другой отдел','departments'),('← Меню','home')]])
        qids=[r[0] for r in rows];orders=[random.sample(range(4),4) for _ in qids]
        with self.s.db:
            self.s.db.execute('INSERT INTO sessions(uid,day,token,qids,orders) VALUES(?,?,?,?,?)',(uid,self.day(),secrets.token_hex(5),json.dumps(qids),json.dumps(orders)))
        return self.ask(uid)
    def ask(self,uid):
        s=self.session(uid);qids=json.loads(s['qids']);q=self.s.question(qids[s['idx']]);topic=self.s.topics()[q['topic']]
        order=json.loads(s['orders'])[s['idx']];rejected=json.loads(s['rejected'])
        progress='●'*(s['idx']+1)+'○'*(len(qids)-s['idx']-1)
        if s['attempt']==0:
            self.api.photo(uid,asset_path(q['image']),f'📘 {topic["title"]}\n{progress} · {s["idx"]+1}/{len(qids)}')
        variants='\n\n'.join(f'{i+1}️⃣ {q["options"][o]}' for i,o in enumerate(order))
        rows=[[(f'{i+1}️⃣',f'answer:{s["token"]}:{s["idx"]}:{i}') for i in range(4) if i not in rejected],[('↻ Показать вопрос','lesson'),('← Меню','home')]]
        text=f'🧠 {topic["title"]}\n\n{q["text"]}\n\n{variants}\n\n'+('💡 Осталась одна попытка.' if s['attempt'] else 'Выберите ответ. При ошибке появится подсказка.')
        return self.send(uid,text,rows)
    def answer(self,uid,text):
        if not self.window():
            return self.send(uid,'🕘 Учебное окно закрыто. Этот ответ не засчитан.')
        s=self.session(uid);parts=text.split(':')
        if len(parts)!=4 or not parts[2].isdigit() or not parts[3].isdigit():
            return
        _,token,index,position=parts;pos=int(position)
        if not s or s['status']!='active' or token!=s['token'] or int(index)!=s['idx'] or pos not in range(4):
            return self.send(uid,'Эта кнопка уже устарела. Откройте актуальное занятие.',[[('🚀 Занятие','lesson')]])
        if pos in json.loads(s['rejected']):
            return self.send(uid,'Этот вариант уже исключён. Выберите другой.')
        qids=json.loads(s['qids']);q=self.s.question(qids[s['idx']]);good=json.loads(s['orders'])[s['idx']][pos]==q['correct']
        if not good and s['attempt']==0:
            with self.s.db:
                self.s.db.execute('UPDATE sessions SET attempt=1,rejected=? WHERE uid=? AND day=?',(json.dumps([pos]),uid,self.day()))
            self.send(uid,'💡 ПОДСКАЗКА\n\n'+q['hint'])
            return self.ask(uid)
        score=2 if good and s['attempt']==0 else 1 if good else 0;done=s['idx']+1>=len(qids)
        with self.s.db:
            self.s.db.execute('INSERT OR IGNORE INTO answers VALUES(?,?,?,?)',(uid,q['id'],self.day(),score))
            self.s.db.execute("UPDATE sessions SET idx=idx+1,attempt=0,rejected='[]',status=? WHERE uid=? AND day=?",('done' if done else 'active',uid,self.day()))
        self.send(uid,('✅ ВЕРНО\n\n' if good else '📝 РАЗБЕРЁМ ОТВЕТ\n\nПравильный вариант: '+q['options'][q['correct']]+'\n\n')+q['explanation'])
        if done:
            rows=self.s.db.execute('SELECT score FROM answers WHERE uid=? AND day=?',(uid,self.day())).fetchall()
            return self.send(uid,f'🌟 ЗАНЯТИЕ ЗАВЕРШЕНО\n\nРазобрано сегодня: {len(rows)}\nБаллы: {sum(r[0] for r in rows)}/{2*len(rows)}\n\nДо завтра! Новые вопросы откроются в {self.s.get("start")} МСК.',[[('📊 Мой прогресс','stats'),('← Меню','home')]])
        return self.ask(uid)
    def tick(self):
        with self.s.db:
            self.s.db.execute("UPDATE sessions SET status='missed' WHERE status='active' AND (day<? OR (day=? AND ?))",(self.day(),self.day(),int(self.now().strftime('%H:%M')>=self.s.get('end'))))
        if not self.window() or not self.s.get('notifications'):
            return
        for user in self.s.db.execute("SELECT * FROM users WHERE status='approved' AND notify=1 AND department IS NOT NULL").fetchall():
            if user['notice']==self.day() or user['department'] not in self.s.departments(True):
                continue
            try:
                self.send(user['uid'],f'☀️ ДОБРОЕ УТРО!\n\nВаше занятие доступно до {self.s.get("end")} МСК. Несколько новых вопросов — один шаг к уверенным решениям.',[[('🚀 Начать','lesson')]])
                with self.s.db:
                    self.s.db.execute('UPDATE users SET notice=? WHERE uid=?',(self.day(),user['uid']))
            except APIError:
                pass
