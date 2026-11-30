import base64,hashlib,hmac,io,json,tempfile,time,unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
from trainer.repository import Store
from trainer.catalog import load_seed
from trainer.study import Study,StudyError
from trainer.exam import Exam
from trainer.monthly import Monthly,ExamScheduler,month_window
from trainer.identity import save_phone
from trainer.news import News,canonical
from trainer.web_search import WebSearch
from test_v4 import DatabaseCase
from test_system import FakeAPI
import test_miniapp

def utc(text):return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()

class MonthlyTests(DatabaseCase):
 def setUp(self):
  super().setUp();self.now=utc('2026-11-20T10:00:00');self.exam=Exam(self.s,lambda:self.now);self.monthly=Monthly(self.s,lambda:self.now)
 def finish(self,score=0):
  e=self.exam.start('1');paper=json.loads(self.exam._row('1',e['id'])['snapshot'])
  for i,q in enumerate(paper):self.exam.act('1',e['id'],i,q['correct'] if i<score else (q['correct']+1)%4)
  return self.exam.act('1',e['id'],finish=True)
 def test_three_attempts_one_assignment_frozen_paper_and_no_answers_leaked(self):
  snapshots=[];assignment=None
  for i in range(1,4):
   e=self.exam.start('1');self.assertEqual(e['attempt_no'],i)
   assignment=assignment or e['assignment_id'];self.assertEqual(e['assignment_id'],assignment)
   snapshots.append(self.exam._row('1',e['id'])['snapshot']);r=self.finish(0)
   self.assertEqual(r['review'],[]);self.assertEqual(self.monthly.catalog('1')['items'][0]['attempts_left'],3-i)
  self.assertEqual(len(set(snapshots)),1)
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM monthly_exams').fetchone()[0],1)
  self.assertEqual(self.monthly.catalog('1')['items'][0]['status'],'failed')
  with self.assertRaises(StudyError):self.exam.start('1')
 def test_pass_closes_retake_until_next_month_and_snapshot_edit_does_not_change_paper(self):
  e=self.exam.start('1');row=self.exam._row('1');paper=row['snapshot']
  with self.s.db:self.s.db.execute('UPDATE questions SET status="draft" WHERE id=?',(e['question']['id'],))
  self.assertEqual(self.exam._row('1')['snapshot'],paper);self.finish(7)
  self.assertEqual(self.monthly.catalog('1')['items'][0]['status'],'passed')
  with self.assertRaises(StudyError):self.exam.start('1')
  self.now=utc('2026-11-30T21:00:00');new=self.exam.start('1')
  self.assertNotEqual(new['assignment_id'],e['assignment_id']);self.assertEqual(new['attempt_no'],1)
 def test_moscow_month_boundary_and_year_and_leap_month(self):
  self.assertEqual(month_window(utc('2026-11-30T20:59:59'))[0],'2026-11')
  self.assertEqual(month_window(utc('2026-11-30T21:00:00'))[0],'2026-12')
  self.assertEqual(month_window(utc('2026-12-31T21:00:00'))[0],'2027-01')
  _,start,end=month_window(utc('2028-02-15T00:00:00'));self.assertEqual(end-start,29*86400)
 def test_timer_is_capped_by_month_end_and_expiration_costs_one_attempt(self):
  self.now=utc('2026-11-30T20:59:30');e=self.exam.start('1');self.assertEqual(e['deadline']-self.now,30)
  self.now=e['deadline'];self.assertEqual(self.exam.get('1',e['id'])['status'],'expired')
  new=self.exam.start('1');self.assertEqual(new['attempt_no'],1);self.assertNotEqual(new['assignment_id'],e['assignment_id'])
 def test_secondary_department_and_primary_change_do_not_reset_assignment(self):
  e=self.exam.start('1');self.finish(0)
  self.study.department('1','energy');self.assertEqual(self.study.summary('1')['primary_department'],'transport')
  retry=self.exam.start('1');self.assertEqual(retry['department'],'transport');self.assertEqual(retry['attempt_no'],2)
  self.exam.act('1',retry['id'],finish=True);self.study.department('1','mechanics',primary=True)
  same=self.monthly.catalog('1')['items'][0];self.assertEqual(same['department'],'transport');self.assertEqual(same['attempts_left'],1)
  self.now=utc('2026-12-01T06:00:00');self.assertEqual(self.exam.start('1')['department'],'mechanics')
 def test_concurrent_start_creates_one_attempt(self):
  gate=Barrier(2);path=self.path;now=self.now
  def work():
   s=Store(path)
   try:gate.wait();return Exam(s,lambda:now).start('1')['id']
   finally:s.close()
  with ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(lambda _:work(),range(2)))
  self.assertEqual(len(set(ids)),1);self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM exams').fetchone()[0],1)
 def test_v6_latest_paper_is_adopted_once_without_losing_older_attempts(self):
  from trainer.monthly import make_paper
  paper=make_paper(self.s,'transport')
  with self.s.db:
   for i in range(2):self.s.db.execute("INSERT INTO exams(id,uid,department,started,deadline,snapshot,status,finished,responses) VALUES(?,'1','transport',?,?,?,'finished',?,?)",('legacy'+str(i),self.now-20+i,self.now+800,paper,self.now-10+i,json.dumps({'0':0})))
  m=self.monthly.ensure('1');self.assertEqual(m['snapshot'],paper)
  retry=self.exam.start('1');self.assertEqual(retry['attempt_no'],2)
  self.assertEqual(self.exam._row('1',retry['id'])['snapshot'],paper)
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM exams').fetchone()[0],3)
  self.assertEqual(len(self.monthly.catalog('1')['items']),2)
 def test_new_month_paper_avoids_previous_month_questions(self):
  first=self.exam.start('1');ids={q['id'] for q in json.loads(self.exam._row('1')['snapshot'])}
  self.finish(0);self.now=utc('2026-12-01T06:00:00');self.exam.start('1')
  new_ids={q['id'] for q in json.loads(self.exam._row('1')['snapshot'])}
  self.assertFalse(ids & new_ids)
 def test_migration_keeps_active_paper_even_if_learning_department_changed(self):
  from trainer.monthly import make_paper
  paper=make_paper(self.s,'energy')
  with self.s.db:self.s.db.execute("INSERT INTO exams(id,uid,department,started,deadline,snapshot) VALUES('old-active','1','energy',?,?,?)",(self.now-60,self.now+840,paper))
  state=self.exam.start('1');self.assertEqual(state['id'],'old-active')
  self.assertEqual(self.monthly.catalog('1')['items'][0]['department'],'energy')
 def test_stale_assignment_and_other_user_ids_cannot_create_new_attempt(self):
  old=self.exam.start('1');self.finish(0);self.now=utc('2026-12-01T00:00:00')
  with self.assertRaises(StudyError):self.exam.start('1',old['assignment_id'])
  self.study.department('2','transport');other=Exam(self.s,lambda:self.now).start('2')
  with self.assertRaises(StudyError):self.exam.start('1',other['assignment_id'])

class PhoneAndDirectionsTests(DatabaseCase):
 def test_seconds_and_milliseconds_signature_and_stale_tamper_rejection(self):
  uid='1';phone='+79000000000';now=utc('2026-11-30T10:00:00')
  for stamp in [str(int(now)),str(int(now*1000))]:
   raw=f'authDate={stamp}\nphone={phone[1:]}\nuserId={uid}'
   body={'phone':phone,'authDate':stamp,'hash':hmac.new(b'test',raw.encode(),hashlib.sha256).hexdigest()}
   with patch('trainer.identity.time.time',return_value=now):self.assertTrue(save_phone(self.s,uid,body,'test','max')['ok'])
   for changes in [{'phone':'+79000000001'},{'authDate':str(int(now-3600))},{'authDate':str(int((now+300)*1000))}]:
    with patch('trainer.identity.time.time',return_value=now),self.assertRaises(StudyError):save_phone(self.s,uid,{**body,**changes},'test','max')
 def test_direction_filter_restricts_questions_and_does_not_change_primary(self):
  summary=self.study.summary('1');self.assertEqual(len(summary['directions']),7)
  self.study.direction('1','tanks');self.assertEqual(self.study.summary('1')['total'],30);lesson=self.study.start('1');ids=json.loads(self.study.session('1')['qids'])
  self.assertTrue(all(self.s.question(q)['topic']=='transport-06' for q in ids))
  self.assertEqual(self.study.summary('1')['primary_department'],'transport')
  self.study.direction('1','pikts')
  with self.assertRaises(StudyError):self.study.start('1')
  self.study.department('1','energy');self.assertIsNone(self.study.summary('1')['direction'])
 def test_first_chat_action_is_primary_department_then_profile(self):
  from trainer.learning import Learning
  app=Learning(self.s,FakeAPI());app.handle('22','/start')
  self.assertIn('основной отдел',app.api.out[-1][1]);self.assertIn('primary:transport',str(app.api.out[-1][2]))
  app.handle('22','primary:transport');self.assertIn('ФИО',app.api.out[-1][1])
  app.handle('22','Иванов Иван');app.handle('22','Инженер');self.assertIn('Открыть портал',app.api.out[-1][1])

class NoticeAndNewsTests(DatabaseCase):
 def test_notifications_once_and_native_button_opens_assigned_exam(self):
  class API(FakeAPI):
   def application_button(self,uid):return {'type':'open_app','web_app':'training_bot'}
  api=API();worker=ExamScheduler(self.path,api);worker.tick();worker.tick()
  self.assertEqual(len(api.out),1);self.assertEqual(api.out[0][0],'1')
  button=api.out[0][2][0][0][1];self.assertEqual(button['type'],'open_app');self.assertTrue(button['payload'].startswith('exam_'))
  eid=self.s.db.execute('SELECT id FROM monthly_exams').fetchone()[0];self.assertEqual(button['payload'],'exam_'+eid)
 def test_news_cached_shared_deduplicated_and_no_queries_when_reading(self):
  class Search:
   enabled=True
   def __init__(self):self.calls=[];self.fail=False
   def search(self,uid,query,news=False,**kwargs):
    self.calls.append((uid,news))
    if self.fail:raise ValueError()
    return {'results':[{'url':f'https://neftegaz.ru/news/{12345+i}-test/?utm_source=a','title':'Новость','snippet':'Краткий фрагмент','modified':'20261130'} for i in range(10)]}
  search=Search();clock=[utc('2026-11-30T12:00:00')];news=News(self.path,search,lambda:clock[0]);news.refresh()
  self.assertEqual(len(search.calls),7);self.assertEqual(news.feed()['total'],10)
  for _ in range(5):news.feed('industry')
  news.refresh();self.assertEqual(len(search.calls),7)
  clock[0]+=21601;search.fail=True;news.refresh();self.assertEqual(news.feed()['total'],10)
  for url in ['http://neftegaz.ru/news/x','https://neftegaz.ru.evil.test/news/a','https://127.0.0.1/secret']:
   self.assertIsNone(canonical(url,'industry'))
 def test_company_and_tv_cards_only_contain_editorial_publications(self):
  self.assertIsNone(canonical('https://www.transneft.ru/personnel-management/working-in-company/engineer/','company'))
  self.assertTrue(canonical('https://www.transneft.ru/media-center/newspress/news/publication/','company'))
  self.assertTrue(canonical('https://www.transneft.ru/media-center/corporate-media/tv/report/','tv'))
  self.assertIsNone(canonical('https://neftegaz.ru/tags/oil/','industry'))
 def test_yandex_no_results_is_empty_feed_not_network_failure(self):
  from trainer.web_search import parse_results
  self.assertEqual(parse_results(b'<yandexsearch><response><error code="15">Nothing found</error></response></yandexsearch>'),[])
 def test_yandex_news_period_sort_and_count_are_sent_without_profile(self):
  from test_v4 import XML
  calls=[]
  def opener(req,**kwargs):calls.append(json.loads(req.data));return io.BytesIO(json.dumps({'rawData':base64.b64encode(XML).decode()}).encode())
  search=WebSearch(self.path,key='test-key',folder='test-folder',opener=opener)
  search.search('_news','новости нефть',news=True)
  self.assertEqual(calls[0]['period'],'PERIOD_2_WEEKS');self.assertEqual(calls[0]['sortSpec']['sortMode'],'SORT_MODE_BY_TIME');self.assertEqual(calls[0]['groupSpec']['groupsOnPage'],'50')
  self.assertNotIn('uid',calls[0])

class MonthlyHTTPTests(unittest.TestCase):
 setUp=test_miniapp.MiniAppTests.setUp
 tearDown=test_miniapp.MiniAppTests.tearDown
 request=test_miniapp.MiniAppTests.request
 login=test_miniapp.MiniAppTests.login
 def test_monthly_history_retake_same_assignment_no_review_and_limits_over_http(self):
  self.login();self.request('/api/primary-department',{'department':'transport'})
  assignment=self.request('/api/exams')[1]['current_id']
  for i in range(1,4):
   status,e,_=self.request('/api/exam/start',{'assignment_id':assignment});self.assertEqual(status,200);self.assertEqual(e['attempt_no'],i)
   result=self.request('/api/exam/finish',{'id':e['id']})[1];self.assertEqual(result['review'],[])
   catalog=self.request('/api/exams')[1];self.assertEqual(len(catalog['items']),1);self.assertEqual(catalog['items'][0]['attempts_left'],3-i)
  self.assertEqual(self.request('/api/exam/start',{})[0],409)
  self.assertEqual(catalog['items'][0]['status'],'failed')
 def test_notification_signed_link_and_native_payload_entry_roundtrip(self):
  from urllib.parse import urlsplit,parse_qs
  launch=parse_qs(urlsplit(self.app.launch_url('5',entry='exam_abc')).fragment)['launch'][0]
  code,data,_=self.request('/api/auth',{'launch':launch});self.assertEqual(code,200);self.assertEqual(data['entry'],'exam_abc')
