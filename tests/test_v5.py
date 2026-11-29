import csv,io,json,sqlite3,tempfile,time,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from test_v4 import DatabaseCase
from test_system import FakeAPI
from trainer.results import Results
from trainer.exam import Exam
from trainer.study import Study,StudyError
from trainer.profile import Profile
from trainer.learning import Learning
from trainer.repository import Store
from trainer.export import tables,workbook,csv_archive
from trainer.catalog import load_seed,ROOT,fingerprint

class HistoryAndResetTests(DatabaseCase):
 def test_history_distinguishes_first_hint_and_failed_and_is_private(self):
  self.study.start('1');self.correct()
  for hinted in (True,False):
   row=self.study.session('1');q=self.s.question(json.loads(row['qids'])[row['idx']]);order=json.loads(row['orders'])[row['idx']]
   wrong=[i for i in range(4) if order[i]!=q['correct']]
   self.study.answer('1',row['token'],row['idx'],wrong[0])
   self.study.answer('1',row['token'],row['idx'],order.index(q['correct']) if hinted else wrong[1])
  report=Results(self.s)
  self.assertEqual(report.history('1')['total'],3);self.assertEqual(report.history('1','first')['total'],1)
  errors=report.history('1','errors');self.assertEqual({r['score'] for r in errors['items']},{0,1})
  qid=errors['items'][0]['qid'];detail=report.question('1',qid)
  self.assertTrue(detail['attempts'][0]['selected']);self.assertTrue(detail['explanation'])
  with self.assertRaises(StudyError):report.question('2',qid)
 def test_reset_requires_confirmation_and_valid_department(self):
  self.study.start('1');self.correct()
  for confirmed in (False,None,'true',1):
   with self.assertRaises(StudyError):self.study.reset_topic('1','transport-01',confirmed)
  with self.assertRaises(StudyError):self.study.reset_topic('1','energy-01',True)
  self.assertEqual(self.study.summary('1')['done'],1)
 def test_reset_clears_only_topic_preserves_history_points_and_other_users(self):
  self.study.start('1','transport-01');self.correct();self.study.start('1','transport-02');self.correct()
  self.study.ensure('2');self.study.department('2','transport');self.study.start('2')
  before=Results(self.s).points('1')['total'];other=self.study.session('2')['token']
  lesson=self.study.reset_topic('1','transport-01',True)
  self.assertTrue(lesson['replay']);self.assertGreaterEqual(lesson['count'],30)
  self.assertEqual(self.study.summary('1')['done'],1);self.assertEqual(Results(self.s).history('1','archive')['total'],2)
  self.assertEqual(Results(self.s).points('1')['total'],before);self.assertEqual(self.study.session('2')['token'],other)
  self.correct();self.assertEqual(Results(self.s).points('1')['total'],before)
 def test_legacy_answer_is_archived_before_reset_and_not_duplicated(self):
  qid=load_seed()['questions'][0]['id']
  with self.s.db:self.s.db.execute('INSERT INTO answers VALUES(?,?,?,?)',('1',qid,'2026-11-28',2))
  self.study.reset_topic('1','transport-01',True)
  d=Results(self.s).question('1',qid);self.assertEqual(len(d['attempts']),1);self.assertIsNone(d['attempts'][0]['selected'])
  self.study.reset_topic('1','transport-01',True);self.assertEqual(len(Results(self.s).question('1',qid)['attempts']),1)
 def test_points_improve_to_best_but_cannot_be_farmed(self):
  self.study.start('1');r=self.study.session('1');q=self.s.question(json.loads(r['qids'])[0]);order=json.loads(r['orders'])[0]
  wrong=next(i for i in range(4) if order[i]!=q['correct']);self.study.answer('1',r['token'],0,wrong);self.correct()
  self.assertEqual(Results(self.s).points('1')['practice'],4)
  self.study.reset_topic('1','transport-01',True);self.correct();self.assertEqual(Results(self.s).points('1')['practice'],10)
  self.study.reset_topic('1','transport-01',True);self.correct();self.assertEqual(Results(self.s).points('1')['practice'],10)
 def test_archived_snapshot_survives_question_changes(self):
  first=self.study.start('1');qid=first['question']['id'];self.correct();original=Results(self.s).question('1',qid)['text']
  q=self.s.question(qid);q['text']='Другой текст после обновления'
  with self.s.db:self.s.db.execute('UPDATE questions SET data=? WHERE id=?',(json.dumps(q),qid))
  self.assertEqual(Results(self.s).question('1',qid)['text'],original)

class AssignmentsAndAdminTests(DatabaseCase):
 def make_passed(self,score=7):
  e=Exam(self.s);exam=e.start('1');questions=json.loads(e._row('1')['snapshot'])
  for i,q in enumerate(questions):e.act('1',exam['id'],i,q['correct'] if i<score else (q['correct']+1)%4)
  return e.act('1',exam['id'],finish=True)
 def test_assignment_has_real_deadline_and_requires_seven_correct(self):
  report=Results(self.s);assignment=report.assignments('1')[0]
  self.assertEqual(assignment['status'],'pending')
  self.make_passed(6);self.assertEqual(report.assignments('1')[0]['status'],'pending')
  self.make_passed(7);self.assertEqual(report.assignments('1')[0]['status'],'passed')
 def test_failed_or_missing_exam_becomes_overdue_and_pass_clears_debt(self):
  with self.s.db:self.s.db.execute('UPDATE exam_assignments SET due=? WHERE uid=?',(time.time()-1,'1'))
  self.assertEqual(Results(self.s).assignments('1')[0]['status'],'overdue')
  self.make_passed(7);self.assertEqual(Results(self.s).assignments('1')[0]['status'],'passed')
 def test_reselecting_department_does_not_extend_assignment(self):
  due=Results(self.s).assignments('1')[0]['due'];self.study.department('1','energy');self.study.department('1','transport')
  self.assertEqual(next(x for x in Results(self.s).assignments('1') if x['department']=='transport')['due'],due)
 def test_exam_rating_uses_best_per_department(self):
  self.make_passed(7);self.assertEqual(Results(self.s).points('1')['exam'],35)
  self.make_passed(3);self.assertEqual(Results(self.s).points('1')['exam'],35)
  self.make_passed(10);self.assertEqual(Results(self.s).points('1')['exam'],50)
 def test_admin_button_private_details_search_and_no_false_last_seen(self):
  api=FakeAPI();app=Learning(self.s,api,admins={'9'});Profile(self.s).save('1','Иванов Иван Иванович','Инженер энергетик');Profile(self.s).save('9','Руководителев Пётр','Руководитель')
  app.handle('9','/start');self.assertTrue(any(t=='Администратор' for row in api.out[-1][2] for t,_ in row))
  app.handle('1','/start');self.assertFalse(any(t=='Администратор' for row in api.out[-1][2] for t,_ in row))
  app.handle('1','super:person:9');self.assertIn('только назначенному',api.out[-1][1]);self.assertNotIn('Руководителев',api.out[-1][1])
  from trainer.administration import Administration
  report=Administration(self.s,{'9'});report.allow('9')
  self.assertEqual(report.people('иванов энергетик')['total'],1)
  before=self.s.db.execute('SELECT last_seen FROM user_activity WHERE uid=?',('1',)).fetchone()[0]
  person=report.person('1');self.assertEqual(person['summary']['profile']['full_name'],'Иванов Иван Иванович')
  self.assertEqual(before,self.s.db.execute('SELECT last_seen FROM user_activity WHERE uid=?',('1',)).fetchone()[0])
 def test_all_visitors_including_unfinished_profile_are_visible(self):
  from trainer.administration import Administration
  app=Learning(self.s,FakeAPI(),admins={'9'});app.handle('55','/start');app.handle('9','/admin')
  people=Administration(self.s,{'9'}).people()
  self.assertEqual(people['total'],3);self.assertIn('55',[u['uid'] for u in people['items']])
 def test_migration_and_reopen_keep_deadline_and_points(self):
  self.study.start('1');self.correct();due=Results(self.s).assignments('1')[0]['due'];self.study.reset_topic('1','transport-01',True)
  self.s.close();self.s=Store(self.path)
  self.assertEqual(Results(self.s).points('1')['practice'],10);self.assertEqual(Results(self.s).assignments('1')[0]['due'],due)

class ExportTests(DatabaseCase):
 def test_xlsx_has_five_filterable_sheets_and_literal_user_text(self):
  Profile(self.s).save('1','Иванов Иван','Инженер');self.study.start('1');self.correct()
  with self.s.db:self.s.db.execute('UPDATE user_profiles SET position=? WHERE uid=?',('=1+1','1'))
  data=tables(self.s,['1']);path=Path(self.tmp.name)/'report.xlsx';workbook(path,data)
  with zipfile.ZipFile(path) as z:
   ns={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
   root=ET.fromstring(z.read('xl/workbook.xml'));self.assertEqual(len(root.findall('m:sheets/m:sheet',ns)),6)
   sheet=ET.fromstring(z.read('xl/worksheets/sheet1.xml'));self.assertIsNotNone(sheet.find('m:autoFilter',ns));self.assertFalse(sheet.findall('.//m:f',ns))
   self.assertIn('=1+1',z.read('xl/worksheets/sheet1.xml').decode())
 def test_csv_archive_utf8_and_formula_injection_guard(self):
  path=Path(self.tmp.name)/'report.zip';csv_archive(path,{'Проверка':[['ФИО','Должность'],['Иванов Иван',' =HYPERLINK("https://bad")']]})
  with zipfile.ZipFile(path) as z:
   rows=list(csv.reader(io.StringIO(z.read('Проверка.csv').decode('utf-8-sig')),delimiter=';'))
   self.assertTrue(rows[1][1].startswith("'"));self.assertEqual(rows[1][0],'Иванов Иван')
 def test_admin_export_only_to_owner_and_temporary_file_removed(self):
  class API(FakeAPI):
   def document(self,uid,path,caption):self.sent=(uid,Path(path),Path(path).read_bytes(),caption)
  api=API();app=Learning(self.s,api,admins={'9'})
  app.handle('1','super:export:xlsx:all');self.assertFalse(hasattr(api,'sent'))
  from trainer.supervisor import Supervisor
  Supervisor(app).handle('9','super:export:xlsx:all');self.assertEqual(api.sent[0],'9');self.assertTrue(api.sent[2].startswith(b'PK'));self.assertFalse(api.sent[1].exists())
 def test_export_of_search_filters_participants(self):
  class API(FakeAPI):
   def document(self,uid,path,caption):self.data=Path(path).read_bytes()
  api=API();app=Learning(self.s,api,admins={'9'});Profile(self.s).save('1','Иванов Иван','Инженер');Profile(self.s).save('2','Петров Пётр','Механик')
  from trainer.supervisor import Supervisor
  self.study.ensure('2');supervisor=Supervisor(app);supervisor.handle('9','super:query:иванов');supervisor.handle('9','super:export:csv:found')
  with zipfile.ZipFile(io.BytesIO(api.data)) as z:
   people=z.read('Участники.csv').decode('utf-8-sig');self.assertIn('Иванов',people);self.assertNotIn('Петров',people)

class TechnicalContentTests(unittest.TestCase):
 def test_four_technical_departments_have_thirty_per_topic_with_worked_cases(self):
  bank=load_seed();self.assertEqual(len(bank['questions']),1224)
  for tid,t in bank['topics'].items():
   if t['department'] in ('transport','energy','mechanics','dispatch'):
    qs=[q for q in bank['questions'] if q['topic']==tid];self.assertGreaterEqual(len(qs),30,tid)
    self.assertEqual(sum(q['provenance']=='worked_case' for q in qs),25,tid)
  new=[q for q in bank['questions'] if q['provenance']=='worked_case'];self.assertEqual(len(new),800)
  self.assertEqual(len({q['case_id'] for q in new}),160);self.assertEqual(len({fingerprint(q['text']) for q in new}),800)
  self.assertTrue(all(q['explanation'] and q['source_refs'] and not q['image'] for q in new))
 def test_numerical_answers_of_independent_representative_cases(self):
  qs={q['id']:q for q in load_seed()['questions']}
  self.assertEqual(qs['v5-transport-01-01-01']['options'][0],'1.325 МПа')
  self.assertEqual(qs['v5-energy-01-01-02']['options'][0],'1440 кВт·ч')
  self.assertEqual(qs['v5-mechanics-04-01-03']['options'][0],'200 кВт')
  self.assertEqual(qs['v5-dispatch-02-01-02']['options'][0],'10300 м³')
 def test_new_sources_are_reviewed_fulltext_not_unread_catalog(self):
  books=json.loads((ROOT/'content/library.json').read_text());full=[b for b in books if b.get('download_url')]
  self.assertEqual(len(full),9);self.assertTrue(all(len(b['sha256'])==64 for b in full))

class NativeExportTests(DatabaseCase):
 def test_max_file_upload_uses_document_protocol_and_rejects_unknown_hosts(self):
  from trainer.media import MediaAPI
  from trainer.adapters import APIError
  from unittest.mock import Mock
  api=MediaAPI.__new__(MediaAPI);api.platform='max';api.call=Mock(side_effect=[{'url':'https://upload.max.ru/file'},{}]);api.multipart=Mock(return_value={'token':'test-file-token'})
  with patch('trainer.media.time.sleep'):
   api.document('9',Path(self.tmp.name)/'report.xlsx','Статистика')
  self.assertEqual(api.call.call_args_list[0].args,('POST','uploads',{'type':'file'}))
  self.assertEqual(api.call.call_args_list[1].args[3]['attachments'],[{'type':'file','payload':{'token':'test-file-token'}}])
  api.call=Mock(return_value={'url':'https://max.ru.evil.example/upload'})
  with self.assertRaises(APIError):api.document('9',Path(self.tmp.name)/'report.xlsx','Статистика')
 def test_background_export_does_not_block_other_chat_users(self):
  import threading
  started=threading.Event();release=threading.Event();finished=threading.Event()
  class API(FakeAPI):
   def document(self,uid,path,caption):started.set();release.wait(3)
   def send(self,uid,text,rows=None):
    super().send(uid,text,rows)
    if text=='Выгрузка отправлена в этот чат':finished.set()
  api=API();app=Learning(self.s,api,admins={'9'});app.async_exports=True
  try:
   from trainer.supervisor import Supervisor
   Supervisor(app).handle('9','super:export:xlsx:all');self.assertTrue(started.wait(3))
   from trainer.supervisor import Supervisor
   Supervisor(app).handle('9','super:export:xlsx:all');self.assertIn('ещё готовится',api.out[-1][1])
   app.handle('1','/start');self.assertIn('Добро пожаловать',api.out[-1][1]);self.assertFalse(finished.is_set())
  finally:release.set();self.assertTrue(finished.wait(3))
 def test_exam_uses_eight_topics_and_ten_distinct_cases(self):
  e=Exam(self.s);e.start('1');qs=json.loads(e._row('1')['snapshot'])
  self.assertEqual(len({q['topic'] for q in qs}),8);self.assertEqual(len({q['case_id'] for q in qs}),10)
