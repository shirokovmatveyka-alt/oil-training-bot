"""Private supervisor workbook/CSV archive; no public download URL."""
import csv,io,json,zipfile
from xml.sax.saxutils import escape
from .results import Results
from .profile import Profile
from .study import Study

SHEETS=['Участники','Темы','Попытки','Экзамены','Задолженности','Ответы экзаменов']
def tables(store,uids):
 from .supervisor import date
 deps=store.departments();topics=store.topics();out=[[] for _ in SHEETS]
 out[0].append(['ID','ФИО','Должность','Отдел','Разобрано всего','С первого раза','После подсказки','С ошибкой','Баллы заданий','Баллы экзаменов','Баллы всего','Первый вход','Последний вход','Ник MAX','Имя MAX','Фамилия MAX','Телефон','Подтверждение телефона','Основной отдел','Направление обучения'])
 out[1].append(['ID','ФИО','Отдел','Тема','Разобрано','Всего','Процент'])
 out[2].append(['ID','ФИО','Вопрос ID','Тема','Время','Результат','Выбранный ответ','Вопрос','Верный ответ','Первый неверный ответ','Разбор','Источники'])
 out[3].append(['ID','ФИО','Отдел','Начало','Статус','Правильно','Всего','Процент','Назначение ID','Попытка'])
 out[5].append(['ID','ФИО','Экзамен ID','Время','Вопрос','Ваш ответ','Правильный ответ','Результат','Разбор'])
 out[4].append(['ID','ФИО','Должность','Отдел','Срок','Статус','Успешный экзамен ID'])
 report=Results(store)
 for uid in uids:
  p=Profile(store).get(uid);summary=Study(store).summary(uid,track=False);report.assignments(uid)
  activity=store.db.execute('SELECT * FROM user_activity WHERE uid=?',(uid,)).fetchone()
  counts={r[0]:r[1] for r in store.db.execute('SELECT score,COUNT(*) FROM answers WHERE uid=? GROUP BY score',(uid,))}
  name=p['full_name'] or 'Профиль не заполнен';dep=deps.get(summary['department'],{}).get('name','Не выбран')
  identity=store.db.execute('SELECT * FROM messenger_profiles WHERE uid=?',(uid,)).fetchone()
  identity=dict(identity) if identity else {}
  out[0].append([uid,name,p['position'],dep,summary['answered'],counts.get(2,0),counts.get(1,0),counts.get(0,0),summary['rating']['practice'],summary['rating']['exam'],summary['rating']['total'],date(activity['first_seen']) if activity else '',date(activity['last_seen']) if activity else '',identity.get('username',''),identity.get('first_name',''),identity.get('last_name',''),identity.get('phone',''),'Подтверждён MAX' if identity.get('phone_consent') else 'Не предоставлен',deps.get(summary.get('primary_department'),{}).get('name','Не выбран'),next((d['title'] for d in summary.get('directions',[]) if d['id']==summary.get('direction')),'Все направления')])
  for tid,t in topics.items():
   r=store.db.execute("SELECT COUNT(*),COUNT(a.qid) FROM questions q LEFT JOIN answers a ON a.qid=q.id AND a.uid=? WHERE q.topic=? AND q.status='published'",(uid,tid)).fetchone()
   if t['department']==summary['department'] or r[1]:out[1].append([uid,name,deps[t['department']]['name'],t['title'],r[1],r[0],round(r[1]/r[0]*100,1) if r[0] else 0])
  recorded=set()
  for r in store.db.execute('SELECT * FROM learning_history WHERE uid=? ORDER BY at',(uid,)):
   q=json.loads(r['snapshot']);recorded.add(r['qid']);out[2].append([uid,name,r['qid'],topics.get(r['topic'],{}).get('title',r['topic']),date(r['at']),{2:'С первого раза',1:'После подсказки',0:'Ошибка'}[r['score']],r['selected'] or 'Не сохранялся',q['text'],q['options'][q['correct']],q.get('first_wrong') or '',q['explanation'],' '.join(x['url'] for x in q.get('source_refs',[]))])
  for r in store.db.execute('SELECT a.*,q.data FROM answers a JOIN questions q ON q.id=a.qid WHERE a.uid=?',(uid,)):
   if r['qid'] not in recorded:
    q=json.loads(r['data']);out[2].append([uid,name,r['qid'],topics[q['topic']]['title'],r['day'],{2:'С первого раза',1:'После подсказки',0:'Ошибка'}[r['score']],'Не сохранялся в прежней версии',q['text'],q['options'][q['correct']],q.get('first_wrong') or '',q['explanation'],' '.join(x['url'] for x in q.get('source_refs',[]))])
  offset=0
  while True:
   batch=report.exams(uid,offset)
   for e in batch['items']:
    out[3].append([uid,name,deps[e['department']]['name'],date(e['started']),e['status'],e['score'],e['count'],e['percent'],e.get('assignment_id') or 'Архив',e.get('attempt_no') or 'Архив'])
    from .exam import Exam
    for q in Exam(store).get(uid,e['id'],reveal=True)['review']:
     out[5].append([uid,name,e['id'],date(e['started']),q['text'],q['selected'] or '',q['correct_text'],'Верно' if q['correct'] else 'Без ответа' if q['selected'] is None else 'Ошибка',q['explanation']])
   offset+=20
   if offset>=batch['total']:break
  for item in report.assignments(uid):out[4].append([uid,name,p['position'],deps[item['department']]['name'],date(item['due']),{'passed':'Сдан','pending':'Назначен','overdue':'Просрочен','active':'В процессе','failed':'Не сдан'}[item['status']],item['passed_exam'] or ''])
 return dict(zip(SHEETS,out))
def column(n):
 out=''
 while n:n,r=divmod(n-1,26);out=chr(65+r)+out
 return out

def workbook(path,data):
 with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
  types=''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1,len(data)+1))
  z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'+types+'</Types>')
  z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
  z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'+''.join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>' for i,name in enumerate(data,1))+'</sheets></workbook>')
  z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1,len(data)+1))+'</Relationships>')
  for idx,rows in enumerate(data.values(),1):
   body=[]
   for ri,row in enumerate(rows,1):
    cells=[]
    for ci,value in enumerate(row,1):
     ref=f'{column(ci)}{ri}'
     if type(value) in (int,float):cells.append(f'<c r="{ref}"><v>{value}</v></c>')
     else:
      value=''.join(c for c in str(value) if c in '\n\t' or ord(c)>=32)
      cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>')
    body.append(f'<row r="{ri}">'+''.join(cells)+'</row>')
   end=f'{column(len(rows[0]))}{len(rows)}'
   z.writestr(f'xl/worksheets/sheet{idx}.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="30" width="24" customWidth="1"/></cols><sheetData>'+''.join(body)+f'</sheetData><autoFilter ref="A1:{end}"/></worksheet>')
def csv_archive(path,data):
 with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
  for name,rows in data.items():
   buf=io.StringIO();writer=csv.writer(buf,delimiter=';')
   for row in rows:writer.writerow([("'"+v if v.lstrip().startswith(('=','+','-','@')) else v) if isinstance(v,str) else v for v in row])
   z.writestr(name+'.csv',buf.getvalue().encode('utf-8-sig'))
