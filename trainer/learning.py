"""Chat entry points share the Study model with the mini application."""
from .study import Study,StudyError,TZ
from .adapters import APIError
from .profile import Profile
import threading

HOME=[[('ФИО и должность','profile')]]

class Learning:
    def __init__(self,store,api,admins=(),clock=None,library=None,web_search=None):
        self.s=store;self.api=api;self.study=Study(store,clock);self.library=library;self.web_search=web_search;self.admins=set(admins);self.async_exports=False;self.export_jobs=set();self.export_lock=threading.Lock()
    def session(self,uid):return self.study.session(uid)
    def send(self,uid,text,rows=None):return self.api.send(uid,text,rows)
    def home(self,uid):
        user=self.study.ensure(uid);deps=self.s.departments(True)
        name=deps.get(user['department'],{}).get('name','Выберите отдел, чтобы подобрать учебный план')
        profile=Profile(self.s).get(uid)
        if not self.study.summary(uid).get('primary_department'):
            return self.send(uid,'Добро пожаловать в «ТН · Обучение»!\n\nСначала выберите основной отдел. По нему будет назначаться ежемесячный экзамен. Другие отделы останутся доступны для обучения.',[[(d['name'],'primary:'+code)] for code,d in deps.items()])
        rows=list(HOME)
        if uid in self.admins:rows.append([('Администратор','super:home')])
        launch=getattr(self.api,'launch_url',None)
        if launch:
            factory=getattr(self.api,'application_button',None)
            try:button=factory(uid) if factory else {'url':launch(uid)}
            except APIError:
                # Retry identity lookup on tap; never silently open an external
                # browser instead of the native mini app requested by the user.
                button='open-app'
            rows=[[('Открыть портал обучения',button)]]+rows
        if not profile['complete']:
            self.s.input(uid,'profile:name',{})
            return self.send(uid,'Добро пожаловать в «ТН · Обучение»!\n\nДля начала введите ваши ФИО: фамилию, имя и, при наличии, отчество. '
                'Следующим сообщением укажите должность. Эти данные появятся в приложении и в вашем прогрессе. '
                'Также можно заполнить профиль внутри приложения.',rows)
        return self.send(uid,'Добро пожаловать в «ТН · Обучение»!\n\n'+profile['full_name']+'\n'+profile['position']+'\n\n'
            'Разбирайте практические задачи, находите ответы в литературе и следите за своим прогрессом. '
            'Занимайтесь в удобное время и в своём темпе.\n\n'+name+'\n\nНажмите «Открыть портал обучения» — задания, экзамен, поиск и прогресс находятся там.',rows)
    def handle(self,uid,text):
        try:return self._handle(uid,text)
        except StudyError as exc:return self.send(uid,str(exc),[[('Продолжить','lesson'),('Главное меню','home')]])
    def _handle(self,uid,text):
        if not uid.isascii() or not uid.isdigit():return
        first=self.s.user(uid) is None
        self.study.ensure(uid)
        if len(text)>1500:return self.send(uid,'Сократите запрос до 180 символов.')
        if text=='/admin' or text.startswith('super:'):
            from .supervisor import Supervisor
            if uid not in self.admins:return self.send(uid,'Доступ разрешён только назначенному администратору.')
            return self.send(uid,'Статистика, поиск участников и скачивание Excel находятся в портале: Настройки → Администратор. Для входа нужны ваш ID и пароль.',self._app_rows(uid)+[[('Главное меню','home')]])
        if text in ('/start','/menu','/cancel','home','open-app','Старт','Начать') or text.startswith('/start '):
            self.s.input(uid,'',None);return self.home(uid)
        if text.startswith('primary:'):
            self.study.department(uid,text[8:],primary=True);self.s.input(uid,'',None);return self.home(uid)
        if not self.study.summary(uid).get('primary_department'):
            if text.startswith('dept:'):
                self.study.department(uid,text[5:],primary=True);return self.home(uid)
            return self.home(uid)
        if text in ('/id','id'):return self.send(uid,'Ваш ID: '+uid)
        if text in ('profile','/profile'):
            self.s.input(uid,'profile:name',{'edit':True})
            return self.send(uid,'Введите ваши ФИО. Следующим сообщением запрошу должность. Изменения сохранятся и в мини-приложении.',[[('Главное меню','home')]])
        kind,data=self.s.input(uid)
        if kind=='supervisor:search':
            from .supervisor import Supervisor
            self.s.input(uid,'',None)
            return self._handle(uid,'/admin')
        if kind.startswith('profile:'):
            if text in ('lesson','departments','plan','stats','sources','exam') or text.startswith(('dept:','topic:','answer:')):
                return self.send(uid,'Сначала заполните профиль: '+('введите ФИО.' if kind=='profile:name' else 'введите должность.'))
            if kind=='profile:name':
                value=Profile.name(text);self.s.input(uid,'profile:position',{'full_name':value})
                return self.send(uid,'Спасибо. Теперь введите вашу должность.')
            Profile(self.s).save(uid,data['full_name'],text)
            return self.home(uid)
        if not Profile(self.s).get(uid)['complete']:return self.home(uid)
        if first:return self.home(uid)
        if text in ('departments','/courses'):
            return self.send(uid,'Выберите свой отдел',[[(d['name'],'dept:'+code)] for code,d in self.s.departments(True).items()]+[[('Главное меню','home')]])
        if text.startswith('dept:'):
            self.study.department(uid,text[5:]);return self.send(uid,'Отдел выбран. Можно сразу начать занятие.',[[('Начать задания','lesson'),('Учебный план','plan')],[('Главное меню','home')]])
        if text in ('lesson','/lesson'):return self.lesson(uid)
        if text.startswith('topic:'):return self.lesson(uid,text[6:])
        if text.startswith('repeat:'):
            tid=text[7:]
            if tid not in self.s.topics():raise StudyError('Тема не найдена')
            return self.send(uid,'Вы точно хотите сбросить прогресс темы «'+self.s.topics()[tid]['title']+'»? Все вопросы темы снова станут неразобранными. История попыток и заработанные рейтинговые баллы сохранятся.',[[('Да, сбросить прогресс','reset-topic:'+tid)],[('Отмена','plan')]])
        if text.startswith('reset-topic:'):return self.show(uid,self.study.reset_topic(uid,text[12:],confirmed=True))
        if text in ('previous','next-view'):
            return self.show(uid,self.study.navigate(uid,-1 if text=='previous' else 1))
        if text in ('exam','/exam'):
            return self.send(uid,'Экзамен\n\n10 вопросов по выбранному отделу. На весь экзамен — 15 минут. '
                'Ответы и время сохраняются при закрытии приложения. Откройте обучение и выберите вкладку «Экзамен».',
                self._app_rows(uid)+[[('Главное меню','home')]])
        if text.startswith('answer:'):
            parts=text.split(':')
            if len(parts)!=4 or not parts[2].isdigit() or not parts[3].isdigit():return
            result=self.study.answer(uid,parts[1],int(parts[2]),int(parts[3]))
            if result['retry']:return self.show(uid,result['lesson'])
            heading='Верно.' if result['correct'] else 'Правильный ответ: '+result['correct_text']
            label='Следующий вопрос' if not result['lesson']['complete'] else 'Начать следующие задания'
            return self.send(uid,heading+'\n\n'+result['explanation']+'\n\n'+result['source'],[[(label,'lesson'),('Предыдущий вопрос','previous')],[('Мой прогресс','stats'),('Главное меню','home')]])
        if text in ('stats','/stats'):
            p=self.study.summary(uid)
            return self.send(uid,f'Мой прогресс\n\n{p["profile"]["full_name"]}\n{p["profile"]["position"]}\n\nПо текущему отделу: {p["done"]} из {p["total"]} заданий · {p["percent"]}%\n'
                f'Всего разобрано: {p["answered"]}\nС первого раза: {p["first_try"]}\nРейтинговые баллы: {p["rating"]["total"]}\n\n'
                'Прогресс сохраняется при смене отдела и перезапуске.',[[('Продолжить','lesson'),('Учебный план','plan')],[('Главное меню','home')]])
        if text in ('plan','/plan'):
            p=self.study.summary(uid)
            if not p['department']:return self._handle(uid,'departments')
            return self.send(uid,'Учебный план\n\nВыберите тему. Можно заниматься в любом порядке.',
                [[(f'{t["title"]} · {t["done"]}/{t["total"]}','topic:'+t['id'])]+([('Пройти заново','repeat:'+t['id'])] if t['done'] else []) for t in p['topics']]+[[('Главное меню','home')]])
        if text in ('sources','/search'):
            self.s.input(uid,'search',None)
            return self.send(uid,'Литература и поиск\n\nНапишите слово или вопрос, например «кавитация», «потери напора», '
                '«себестоимость». Выберите, где искать.',[[('В литературе','search:library'),('В интернете','search:web')],[('Главное меню','home')]])
        if text in ('search:library','search:web'):
            self.s.input(uid,'search',{'mode':text.split(':')[1]})
            return self.send(uid,'Введите поисковый запрос.',[[('Главное меню','home')]])
        if text.startswith('/search '):text=text[8:]
        if self.library and (self.s.input(uid)[0]=='search' or not text.startswith(('/','adm:'))):
            mode=(self.s.input(uid)[1] or {}).get('mode','library')
            if mode=='web':
                if not self.web_search:return self.send(uid,'Интернет-поиск ещё не подключён.')
                results=self.web_search.search(uid,text[:180])['results'][:3]
            else:results=self.library.search(text[:180])[:3]
            if not results:return self.send(uid,'По этому запросу ничего не найдено. Попробуйте более короткий термин, например «насос» или «затраты».',[[('Главное меню','home')]])
            return self.send(uid,'\n\n'.join(r['title']+(f' · с. {r["page"]}' if r.get('page') else ' · интернет' if mode=='web' else ' · карточка книги')+'\n'+r['snippet'][:450]+'\n'+r['url'] for r in results),[[('Главное меню','home')]])
        return self.home(uid)
    def _app_rows(self,uid):
        if not getattr(self.api,'launch_url',None):return []
        try:
            factory=getattr(self.api,'application_button',None)
            value=factory(uid) if factory else {'url':self.api.launch_url(uid)}
            return [[('Открыть обучение',value)]]
        except APIError:return [[('Открыть обучение','open-app')]]
    def lesson(self,uid,topic=None):
        if not self.s.user(uid)['department']:return self._handle(uid,'departments')
        return self.show(uid,self.study.start(uid,topic))
    def show(self,uid,lesson):
        if lesson['complete']:
            return self.send(uid,'Все задания выбранной темы разобраны. Можно открыть другую тему или выбрать отдел.',[[('Учебный план','plan'),('Другой отдел','departments')],[('Главное меню','home')]])
        q=lesson['question'];variants='\n\n'.join(f'{i+1}. {v}' for i,v in enumerate(q['options']))
        if lesson.get('reviewed'):
            feedback=lesson['feedback']
            return self.send(uid,q['text']+'\n\nПравильный ответ: '+feedback['correct_text']+'\n\n'+feedback['explanation'],
                [[('Предыдущий вопрос','previous'),('Далее','next-view')],[('Главное меню','home')]])
        if q.get('image'):
            from .catalog import ROOT
            self.api.photo(uid,ROOT/q['image'].lstrip('/'),'Схема из учебника. Источник указан в разборе задания.')
        rows=[[(str(i+1),f'answer:{lesson["token"]}:{lesson["index"]}:{i}') for i in range(4) if i not in q['rejected']],[('Главное меню','home')]]
        if lesson.get('can_previous'):rows.insert(1,[('Предыдущий вопрос','previous')])
        return self.send(uid,f'{q["title"]} · {lesson["index"]+1}/{lesson["count"]}\n\n{q["text"]}\n\n{variants}'+(' · Подсказка: '+q['hint'] if q['hint'] else ''),rows)
    def tick(self):pass
