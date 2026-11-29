"""Read-only supervisor menu in the bot; personal data is allowlist protected."""
from datetime import datetime
from zoneinfo import ZoneInfo
from .results import Results
from .study import Study
from .profile import Profile

TZ=ZoneInfo('Europe/Moscow')
def date(ts):return datetime.fromtimestamp(ts,TZ).strftime('%d.%m.%Y %H:%M') if ts else 'нет данных'

class Supervisor:
 def __init__(self,app):self.app=app;self.s=app.s
 def send(self,uid,text,rows=None):return self.app.send(uid,text,rows or [[('Администратор','super:home'),('Главное меню','home')]])
 def handle(self,uid,text):
  if uid not in self.app.admins:return self.send(uid,'Доступ к статистике участников разрешён только назначенному администратору.',[[('Главное меню','home')]])
  parts=text.split(':');action=parts[1] if len(parts)>1 else 'home'
  users=self.s.db.execute('SELECT u.uid,u.department,a.first_seen,a.last_seen FROM users u LEFT JOIN user_activity a ON a.uid=u.uid ORDER BY COALESCE(a.last_seen,0) DESC,u.uid').fetchall()
  deps=self.s.departments();report=Results(self.s)
  if action=='search':
   self.s.input(uid,'supervisor:search',None)
   return self.send(uid,'Введите часть ФИО, должности, отдела или ID участника. Можно несколько слов.')
  if action=='query':
   query=':'.join(parts[2:]).strip()[:180]
   self.s.input(uid,'supervisor:filter',{'query':query});action='found';parts=['super','found','0']
  query=(self.s.input(uid)[1] or {}).get('query','') if self.s.input(uid)[0]=='supervisor:filter' else ''
  if action=='export':
   fmt=parts[2] if len(parts)>2 else ''
   if fmt not in ('xlsx','csv'):return self.send(uid,'Выберите формат выгрузки всех участников или текущего поиска.',[[('Excel · все','super:export:xlsx:all'),('CSV · все','super:export:csv:all')]]+([[('Excel · найденные','super:export:xlsx:found'),('CSV · найденные','super:export:csv:found')]] if query else [])+[[('Администратор','super:home')]])
   filtered=len(parts)>3 and parts[3]=='found'
   chosen=[u['uid'] for u in users if not filtered or self.matches(u,query,deps)]
   if getattr(self.app,'async_exports',False):
    import threading
    with self.app.export_lock:
     if uid in self.app.export_jobs:return self.send(uid,'Предыдущая выгрузка ещё готовится')
     self.app.export_jobs.add(uid)
    database=self.s.db.execute('PRAGMA database_list').fetchone()[2]
    try:self.send(uid,'Готовлю файл статистики. Бот продолжает принимать ответы участников.')
    except Exception:
     with self.app.export_lock:self.app.export_jobs.discard(uid)
     raise
    def work():
     from .repository import Store
     from types import SimpleNamespace
     store=None
     try:
      store=Store(database)
      Supervisor(SimpleNamespace(s=store,api=self.app.api,send=self.app.send)).send_export(uid,fmt,chosen)
     except Exception as exc:
      import logging
      from .adapters import APIError
      logging.getLogger('training').warning('statistics_export_failed: %s',str(exc) if isinstance(exc,APIError) else type(exc).__name__)
      try:self.app.send(uid,'Не удалось отправить выгрузку. Попробуйте ещё раз через меню администратора.')
      except Exception:pass
     finally:
      if store:store.close()
      with self.app.export_lock:self.app.export_jobs.discard(uid)
    threading.Thread(target=work,name='statistics-export',daemon=True).start();return
   return self.send_export(uid,fmt,chosen)
  if action=='person' and len(parts)==3:
   target=parts[2]
   if not self.s.user(target):return self.send(uid,'Участник не найден')
   p=Profile(self.s).get(target);summary=Study(self.s).summary(target,track=False);activity=self.s.db.execute('SELECT * FROM user_activity WHERE uid=?',(target,)).fetchone()
   assignments=report.assignments(target);lines=[]
   for a in assignments:
    status={'passed':'Сдан','pending':'Ожидается','overdue':'Просрочен'}[a['status']]
    lines.append(f"{deps[a['department']]['name']}: {status}, срок {date(a['due'])}")
   exams=report.exams(target)['total'];first=summary['first_try'];wrong=summary['answered']-first
   topics='\n'.join(f"• {t['title']}: {t['done']}/{t['total']}" for t in summary['topics'])
   return self.send(uid,f"{p['full_name'] or 'Профиль не заполнен'}\n{p['position'] or 'Должность не указана'}\nID: {target}\n\nОтдел: {deps.get(summary['department'],{}).get('name','не выбран')}\nЗаданий: {summary['answered']}\nС первого раза: {first}\nС подсказкой или ошибкой: {wrong}\nЭкзаменов завершено: {exams}\nРейтинговых баллов: {summary['rating']['total']}\n\n{topics}\n\nЭкзамены (проходной результат 7/10):\n"+('\n'.join(lines) or 'Не назначены — отдел ещё не выбран')+f"\n\nПервое посещение: {date(activity['first_seen']) if activity else 'до обновления'}\nПоследнее посещение: {date(activity['last_seen']) if activity else 'нет данных'}")
  overdue=[]
  for u in users:
   if any(a['status']=='overdue' for a in report.assignments(u['uid'])):overdue.append(u['uid'])
  if action=='home':
   complete=self.s.db.execute("SELECT COUNT(*) FROM user_profiles WHERE full_name!='' AND position!=''").fetchone()[0]
   return self.send(uid,f'Администратор · статистика обучения\n\nУчастников: {len(users)}\nЗаполнили профиль: {complete}\nС просроченным экзаменом: {len(overdue)}\n\nНажмите имя, чтобы увидеть задания, темы, баллы и экзамены. Экзамен назначается после выбора отдела; срок — 7 дней, сдача — от 7/10. Простой вход в чат до нажатия «Старт» MAX боту не передаёт.',[[('Все участники','super:people:0'),('Задолженности','super:debts:0')],[('Найти участника','super:search'),('Выгрузить статистику','super:export')],[('Обновить','super:home'),('Главное меню','home')]])
  offset=int(parts[2]) if len(parts)>2 and parts[2].isdigit() else 0
  selected=[u for u in users if (action!='debts' or u['uid'] in overdue) and (action!='found' or self.matches(u,query,deps))]
  rows=[]
  for u in selected[offset:offset+8]:
   p=Profile(self.s).get(u['uid']);n=self.s.db.execute('SELECT COUNT(*) FROM answers WHERE uid=?',(u['uid'],)).fetchone()[0]
   rows.append([((p['full_name'] or 'Профиль не заполнен · '+u['uid'])+f' · {n} заданий','super:person:'+u['uid'])])
  nav=[]
  if offset:nav.append(('Назад',f'super:{action}:{max(0,offset-8)}'))
  if offset+8<len(selected):nav.append(('Далее',f'super:{action}:{offset+8}'))
  if nav:rows.append(nav)
  if action=='found':rows.append([('Выгрузить найденных','super:export'),('Новый поиск','super:search')])
  rows.append([('Администратор','super:home'),('Главное меню','home')])
  return self.send(uid,('Задолженности по экзаменам' if action=='debts' else 'Участники')+f' · {len(selected)}'+('\nНет записей' if not selected else ''),rows)

 def matches(self,user,query,deps):
  p=Profile(self.s).get(user['uid'])
  hay=(' '.join([user['uid'],p['full_name'],p['position'],deps.get(user['department'],{}).get('name','')])).casefold().replace('ё','е')
  return bool(query) and all(t in hay for t in query.casefold().replace('ё','е').split())

 def send_export(self,uid,fmt,chosen):
  from .export import tables,workbook,csv_archive
  from tempfile import TemporaryDirectory
  from pathlib import Path
  with TemporaryDirectory(prefix='tn-statistics-') as folder:
   path=Path(folder)/('training-report.xlsx' if fmt=='xlsx' else 'training-csv.zip')
   (workbook if fmt=='xlsx' else csv_archive)(path,tables(self.s,chosen))
   self.app.api.document(uid,path,f'Статистика обучения · {len(chosen)} участников. Листы: участники, темы, попытки, экзамены, задолженности и ответы экзаменов. '+('Excel с фильтрами.' if fmt=='xlsx' else 'Архив CSV в UTF-8 для Excel.'))
  self.s.audit(__import__('time').time(),uid,'statistics_export:'+fmt+':'+str(len(chosen)))
  return self.send(uid,'Выгрузка отправлена в этот чат')
