import hmac
import json
import re
from datetime import timedelta
from .catalog import ROOT
from .paths import asset_path
from .repository import password_hash

BACK=[[('← Админ-меню','adm:home')]]

class Admin:
    def __init__(self,app):
        self.app=app;self.s=app.s
    def send(self,uid,text,rows=None):
        return self.app.send(uid,text,rows or BACK)
    def authenticated(self,uid):
        r=self.s.db.execute('SELECT * FROM auth WHERE uid=?',(uid,)).fetchone()
        return bool(r and r['expires']>self.app.now().timestamp())
    def handle(self,uid,text):
        if uid not in self.app.admins:
            return self.app.send(uid,'🔐 Админ-меню доступно только назначенным администраторам.')
        now=self.app.now().timestamp();kind,data=self.s.input(uid)
        if not self.authenticated(uid):
            r=self.s.db.execute('SELECT * FROM auth WHERE uid=?',(uid,)).fetchone()
            if r and r['blocked']>now:
                return self.app.send(uid,'⏳ Вход временно заблокирован после пяти неверных попыток. Повторите через 15 минут.',[[('← Главное меню','home')]])
            if kind=='admin:login' and not text.startswith('adm:') and text!='/admin':
                stored=self.s.get('password');salt=stored.split(':')[0]
                if hmac.compare_digest(password_hash(text,salt),stored):
                    with self.s.db:
                        self.s.db.execute('INSERT OR REPLACE INTO auth VALUES(?,0,0,?)',(uid,now+1200))
                    self.s.input(uid,'',None);self.s.audit(now,uid,'admin_login')
                    return self.home(uid)
                failures=(r['failures'] if r and not r['blocked'] else 0)+1
                with self.s.db:
                    self.s.db.execute('INSERT OR REPLACE INTO auth VALUES(?,?,?,0)',(uid,failures,now+900 if failures>=5 else 0))
                return self.send(uid,'Неверный пароль. '+('Вход заблокирован на 15 минут.' if failures>=5 else f'Осталось попыток: {5-failures}.'),[[('← Главное меню','home')]])
            self.s.input(uid,'admin:login')
            return self.app.send(uid,'🔐 ВХОД В УПРАВЛЕНИЕ\n\nВведите пароль. Начальный пароль — 0000, если вы ещё его не меняли.\nСессия действует 20 минут. /cancel — отмена.',[[('← Главное меню','home')]])
        if text.startswith('adm:') or text=='/admin':
            self.s.input(uid,'',None)
        elif kind.startswith('admin:'):
            return self.input(uid,text,kind,data)
        if text in ('adm:home','/admin'):
            return self.home(uid)
        if text=='adm:logout':
            with self.s.db:
                self.s.db.execute('UPDATE auth SET expires=0 WHERE uid=?',(uid,))
            return self.app.home(uid)
        if text=='adm:settings':
            return self.settings(uid)
        if text=='adm:schedule':
            self.s.input(uid,'admin:schedule')
            return self.send(uid,'🕘 Введите начало и конец в формате 07:00 08:00.\nЧасовой пояс — Москва. Окно должно укладываться в одни сутки.')
        if text=='adm:count':
            self.s.input(uid,'admin:count')
            return self.send(uid,'🧠 Сколько новых вопросов давать за день? Введите число от 1 до 10. Изменение применяется к новым занятиям.')
        if text=='adm:password':
            self.s.input(uid,'admin:new_password')
            return self.send(uid,'🔑 Введите новый пароль (4–64 символа). Затем потребуется повторить его. /cancel — отмена.')
        if text.startswith('adm:toggle:'):
            key=text.split(':')[-1]
            if key in ('notifications','open_join','auto_publish','replenish'):
                self.s.set(key,not self.s.get(key));self.s.audit(now,uid,'toggle:'+key)
            return self.settings(uid)
        if text=='adm:departments':
            rows=[[(('✅ ' if d['enabled'] else '⏸ ')+d['name'],'adm:dep:'+code)] for code,d in self.s.departments().items()]
            return self.send(uid,'🏢 ОТДЕЛЫ\nНажатие включает или выключает отдел для новых занятий.\nИстория и уже начатые занятия сохраняются.',rows+[[('✏️ Переименовать отдел','adm:rename')]]+BACK)
        if text.startswith('adm:dep:'):
            code=text.split(':')[-1]
            with self.s.db:
                self.s.db.execute('UPDATE departments SET enabled=1-enabled WHERE code=?',(code,))
            self.s.audit(now,uid,'department_toggle:'+code)
            return self.handle(uid,'adm:departments')
        if text=='adm:rename':
            self.s.input(uid,'admin:rename')
            return self.send(uid,'Введите код отдела и новое название через |.\nНапример: energy|⚡ Служба главного энергетика\n\nКоды: '+', '.join(self.s.departments()))
        if text=='adm:users':
            users=self.s.db.execute("SELECT * FROM users WHERE status='pending' LIMIT 6").fetchall()
            if not users:
                self.send(uid,'👥 Ожидающих заявок нет.',[[('✏️ Выдать / отозвать доступ','adm:user_edit')]]+BACK)
            for u in users:
                dep=self.s.departments().get(u['department'],{}).get('name','Отдел не выбран')
                self.send(uid,f'👤 ID {u["uid"]}\n{dep}',[[('✅ Одобрить','adm:approve:'+u['uid']),('⛔ Отклонить','adm:deny:'+u['uid'])],[('✏️ Управление доступом','adm:user_edit')]]+BACK)
            return
        if text.startswith(('adm:approve:','adm:deny:')):
            target=text.split(':')[-1]
            if target.isdigit() and target not in self.app.admins:
                with self.s.db:
                    self.s.db.execute('UPDATE users SET status=? WHERE uid=?',('approved' if ':approve:' in text else 'rejected',target))
                self.s.audit(now,uid,'access_changed:'+target)
            return self.handle(uid,'adm:users')
        if text=='adm:user_edit':
            self.s.input(uid,'admin:user_edit')
            return self.send(uid,'Введите +ID для выдачи доступа или -ID для отзыва. Например: +123456789.\nID участник получает командой /id.')
        if text=='adm:bank':
            counts=dict(self.s.db.execute('SELECT status,COUNT(*) FROM questions GROUP BY status').fetchall())
            last=self.s.get('last_sync',{})
            return self.send(uid,f'📚 БАНК ВОПРОСОВ\n\nОпубликовано: {counts.get("published",0)}\nОжидают проверки: {counts.get("draft",0)}\nОтклонено: {counts.get("rejected",0)}\n\nПоследнее пополнение: {last.get("summary","Ещё не выполнялось")}\nИсточники подключаются в .env на сервере.',[[('🔎 Следующий черновик','adm:draft')],[('🔄 Запросить пополнение','adm:sync')]]+BACK)
        if text=='adm:sync':
            self.s.set('sync_requested',now)
            return self.send(uid,'🔄 Задача поставлена в очередь. Результат появится в «Банке вопросов». Если источник или API-ключ не настроен, будет показано соответствующее состояние.')
        if text=='adm:draft':
            row=self.s.db.execute("SELECT * FROM questions WHERE status='draft' ORDER BY id LIMIT 1").fetchone()
            if not row:
                return self.send(uid,'✅ Черновиков на проверке нет.')
            q=json.loads(row['data'])
            self.app.api.photo(uid,asset_path(q['image']),'🔎 Предпросмотр нового вопроса')
            return self.send(uid,q['text']+'\n\n'+'\n'.join(f'{i+1}. {o}' for i,o in enumerate(q['options']))+'\n\nВерный ответ: '+q['options'][q['correct']]+'\nОбъяснение: '+q['explanation']+'\nИсточник: '+q['source'],[[('✅ Опубликовать','adm:publish:'+q['id']),('🗑 Отклонить','adm:reject:'+q['id'])]]+BACK)
        if text.startswith(('adm:publish:','adm:reject:')):
            qid=text.split(':')[-1]
            with self.s.db:
                self.s.db.execute("UPDATE questions SET status=? WHERE id=? AND status='draft'",('published' if ':publish:' in text else 'rejected',qid))
            self.s.audit(now,uid,'question_review:'+qid)
            return self.handle(uid,'adm:draft')
        if text=='adm:report':
            start=(self.app.now().date()-timedelta(days=6)).isoformat();lines=[]
            for code,d in self.s.departments().items():
                r=self.s.db.execute('SELECT COUNT(*),COUNT(DISTINCT a.uid),COALESCE(SUM(a.score),0) FROM answers a JOIN questions q ON q.id=a.qid WHERE q.department=? AND a.day>=?',(code,start)).fetchone()
                lines.append(f'{d["name"]}\n  Участников: {r[1]} · ответов: {r[0]} · баллы: {r[2]}/{r[0]*2}')
            return self.send(uid,'📊 СВОДКА ЗА 7 ДНЕЙ\n\n'+'\n\n'.join(lines))
        return self.home(uid)
    def home(self,uid):
        return self.send(uid,'⚙️ УПРАВЛЕНИЕ БОТОМ\n\nВыберите раздел. Настройки сохраняются после перезапуска.',[[('🕘 Обучение и расписание','adm:settings')],[('🏢 Отделы','adm:departments'),('👥 Участники','adm:users')],[('📚 Банк вопросов','adm:bank'),('📊 Сводка','adm:report')],[('🔑 Изменить пароль','adm:password')],[('🔒 Завершить вход','adm:logout'),('← Главное меню','home')]])
    def settings(self,uid):
        def mark(k):
            return '✅' if self.s.get(k) else '⏸'
        return self.send(uid,f'🛠 НАСТРОЙКИ\n\n🕘 {self.s.get("start")}–{self.s.get("end")} МСК\n🧠 Вопросов в день: {self.s.get("daily_count")}\n\nАвтопубликация выключена по умолчанию: новые вопросы проходят проверку в меню банка. Её можно включить для настроенного доверенного источника.',[[('🕘 Изменить время','adm:schedule'),('🧠 Число вопросов','adm:count')],[(mark('notifications')+' Уведомления','adm:toggle:notifications')],[(mark('open_join')+' Свободная регистрация','adm:toggle:open_join')],[(mark('replenish')+' Автопополнение','adm:toggle:replenish')],[(mark('auto_publish')+' Автопубликация','adm:toggle:auto_publish')]]+BACK)
    def input(self,uid,text,kind,data):
        if kind=='admin:new_password':
            if not 4<=len(text)<=64 or text.strip()!=text:
                return self.send(uid,'Пароль должен содержать 4–64 символа, без пробелов по краям.')
            self.s.input(uid,'admin:confirm_password',password_hash(text))
            return self.send(uid,'Повторите новый пароль.')
        if kind=='admin:confirm_password':
            if not hmac.compare_digest(password_hash(text,data.split(':')[0]),data):
                return self.send(uid,'Пароли не совпадают. Повторите подтверждение или /cancel.')
            self.s.set('password',data)
            with self.s.db:
                self.s.db.execute('UPDATE auth SET expires=0')
            self.s.input(uid,'',None);self.s.audit(self.app.now().timestamp(),uid,'password_changed')
            return self.app.send(uid,'✅ Пароль изменён. Все административные сессии завершены.',[[('🔐 Войти снова','adm:home')]])
        if kind=='admin:count':
            if not text.isdigit() or int(text) not in range(1,11):
                return self.send(uid,'Введите целое число от 1 до 10.')
            self.s.set('daily_count',int(text))
        elif kind=='admin:schedule':
            if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d ([01]\d|2[0-3]):[0-5]\d',text) or text[:5]>=text[6:]:
                return self.send(uid,'Нужен формат 07:00 08:00; начало должно быть раньше конца.')
            self.s.set('start',text[:5]);self.s.set('end',text[6:])
        elif kind=='admin:rename':
            code,sep,name=text.partition('|')
            if not sep or code not in self.s.departments() or not 3<=len(name)<=65:
                return self.send(uid,'Проверьте код и название (3–65 символов).')
            d=self.s.departments()[code];d['name']=name
            with self.s.db:
                self.s.db.execute('UPDATE departments SET data=? WHERE code=?',(json.dumps(d,ensure_ascii=False),code))
        elif kind=='admin:user_edit':
            if not re.fullmatch(r'[+-]\d{1,20}',text) or text[1:] in self.app.admins:
                return self.send(uid,'Используйте +ID или -ID. Список администраторов меняется только в .env.')
            with self.s.db:
                self.s.db.execute('INSERT OR IGNORE INTO users(uid) VALUES(?)',(text[1:],))
                self.s.db.execute('UPDATE users SET status=? WHERE uid=?',('approved' if text[0]=='+' else 'rejected',text[1:]))
        else:
            return self.home(uid)
        self.s.audit(self.app.now().timestamp(),uid,kind)
        self.s.input(uid,'',None)
        return self.send(uid,'✅ Настройка сохранена.')
