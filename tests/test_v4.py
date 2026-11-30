import base64,io,json,os,sqlite3,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from trainer.catalog import load_seed
from trainer.repository import Store
from trainer.profile import Profile,DEFAULTS
from trainer.study import Study,StudyError
from trainer.exam import Exam
from trainer.web_search import WebSearch,SearchError,parse_results
from trainer.learning import Learning
from test_system import FakeAPI

class DatabaseCase(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite3'
  self.s=Store(self.path);self.s.seed(load_seed());self.study=Study(self.s)
  self.study.ensure('1');self.study.department('1','transport')
 def tearDown(self):self.s.close();self.tmp.cleanup()
 def correct(self):
  r=self.study.session('1');q=self.s.question(json.loads(r['qids'])[r['idx']]);order=json.loads(r['orders'])[r['idx']]
  return self.study.answer('1',r['token'],r['idx'],order.index(q['correct']))

class ProfileTests(DatabaseCase):
 def test_identity_saved_without_losing_appearance_or_progress(self):
  p=Profile(self.s);p.preferences('1',{'mode':'dark','palette':'teal'})
  p.save('1','Иванов Иван Иванович','Инженер по эксплуатации')
  self.study.start('1');self.correct();p.save('1','Петров Пётр','Ведущий инженер')
  s=self.study.summary('1');self.assertEqual(s['profile']['full_name'],'Петров Пётр')
  self.assertEqual(s['done'],1);self.assertEqual(s['profile']['preferences']['mode'],'dark')
  self.s.close();self.s=Store(self.path);self.assertEqual(Profile(self.s).get('1')['position'],'Ведущий инженер')
 def test_profile_is_isolated_per_user(self):
  Profile(self.s).save('1','Иванов Иван','Инженер')
  self.assertFalse(Profile(self.s).get('2')['complete'])
 def test_appearance_roundtrips_every_supported_setting(self):
  p=Profile(self.s)
  for mode in ('light','dark','system'):
   for palette in ('blue','teal','slate','burgundy','custom'):
    expected={'mode':mode,'palette':palette,'custom_color':'#ad1234','text_size':'large'}
    self.assertEqual(p.preferences('1',expected)['preferences'],expected)
  self.assertEqual(p.preferences('1',DEFAULTS)['preferences'],DEFAULTS)
 def test_invalid_profile_and_style_cannot_inject_content(self):
  p=Profile(self.s)
  for name,position in [('<script>x</script>','Инженер'),('А','Инженер'),('Иванов Иван','')]:
   with self.assertRaises(StudyError):p.save('1',name,position)
  for prefs in [{'mode':'script'},{'palette':'evil'},{'custom_color':'url(https://evil.test)'},{'text_size':'100'},{'arbitrary':'value'}]:
   with self.assertRaises(StudyError):p.preferences('1',prefs)
 def test_chat_onboarding_then_edit_and_app_sync(self):
  api=FakeAPI();app=Learning(self.s,api)
  app.handle('1','/start');self.assertIn('ФИО',api.out[-1][1])
  app.handle('1','Иванов Иван Иванович');self.assertIn('должность',api.out[-1][1])
  app.handle('1','Инженер');self.assertTrue(Profile(self.s).get('1')['complete'])
  app.handle('1','stats');self.assertIn('Иванов Иван Иванович',api.out[-1][1]);self.assertIn('Инженер',api.out[-1][1])
  app.handle('1','profile');app.handle('1','Сидоров Сергей');Profile(self.s).save('1','Петров Пётр','Начальник отдела')
  self.assertEqual(self.s.input('1')[0],'');app.handle('1','home');self.assertIn('Петров Пётр',api.out[-1][1])

class PracticeNavigationTests(DatabaseCase):
 def test_v3_migration_preserves_progress_and_review_cursor_on_reopen(self):
  self.study.start('1');self.correct()
  self.s.close()
  db=sqlite3.connect(self.path)
  db.executescript('''ALTER TABLE practice_sessions RENAME TO practice_sessions_v4;
   CREATE TABLE practice_sessions(uid TEXT PRIMARY KEY,day TEXT,token TEXT,qids TEXT,orders TEXT,
    idx INTEGER DEFAULT 0,attempt INTEGER DEFAULT 0,rejected TEXT DEFAULT '[]',status TEXT DEFAULT 'active',topic TEXT);
   INSERT INTO practice_sessions SELECT uid,day,token,qids,orders,idx,attempt,rejected,status,topic FROM practice_sessions_v4;
   DROP TABLE practice_sessions_v4;''')
  db.close();self.s=Store(self.path);self.study=Study(self.s)
  self.assertEqual(self.study.current('1')['index'],1)
  self.assertEqual(self.study.summary('1')['done'],1)
  self.study.navigate('1',-1);self.s.close();self.s=Store(self.path);self.study=Study(self.s)
  review=self.study.current('1');self.assertEqual(review['index'],0);self.assertTrue(review['reviewed'])
  self.assertIn('explanation',review['feedback']);self.assertEqual(self.study.summary('1')['done'],1)
 def test_review_and_skipping_do_not_regrade_completed_answers(self):
  first=self.study.start('1');self.assertEqual(self.study.navigate('1',1)['index'],1);self.study.navigate('1',-1)
  self.correct();previous=self.study.navigate('1',-1)
  self.assertTrue(previous['reviewed']);self.assertIn('explanation',previous['feedback'])
  with self.assertRaises(StudyError):self.study.answer('1',first['token'],0,0)
  self.assertEqual(self.study.navigate('1',1)['index'],1)
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM answers').fetchone()[0],1)
 def test_retry_state_survives_navigation_and_reopen(self):
  self.study.start('1');self.correct();r=self.study.session('1');q=self.s.question(json.loads(r['qids'])[r['idx']]);order=json.loads(r['orders'])[r['idx']]
  wrong=next(i for i in range(4) if order[i]!=q['correct']);self.study.answer('1',r['token'],r['idx'],wrong)
  self.study.navigate('1',-1);self.study.navigate('1',1)
  self.s.close();self.s=Store(self.path);self.study=Study(self.s)
  q=self.study.current('1')['question'];self.assertTrue(q['hint']);self.assertEqual(q['rejected'],[wrong])
 def test_repeat_entire_topic_keeps_unique_progress_and_old_score(self):
  lesson=self.study.start('1','transport-01',replay=True);n=lesson['count']
  for _ in range(n):self.correct()
  first=self.study.summary('1');self.assertEqual(first['done'],n)
  old_token=lesson['token'];lesson=self.study.start('1','transport-01',replay=True)
  self.assertNotEqual(lesson['token'],old_token);self.assertEqual(lesson['count'],n)
  for _ in range(n):self.correct()
  again=self.study.summary('1');self.assertEqual(again['done'],n);self.assertEqual(again['points'],first['points'])
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM practice_attempts').fetchone()[0],2*n)
 def test_finished_session_can_review_previous_question(self):
  l=self.study.start('1','transport-01',replay=True)
  for _ in range(l['count']):result=self.correct()
  self.assertTrue(result['lesson']['complete'])
  review=self.study.navigate('1',-1);self.assertTrue(review['reviewed'])
  self.assertTrue(self.study.navigate('1',1)['complete'])
 def test_repeat_requires_a_valid_topic_of_own_department(self):
  with self.assertRaises(StudyError):self.study.start('1',None,replay=True)
  with self.assertRaises(StudyError):self.study.start('1','energy-01',replay=True)

class ExamTests(DatabaseCase):
 def setUp(self):
  super().setUp();self.now=1800000000.;self.exam=Exam(self.s,lambda:self.now)
 def test_exactly_ten_distinct_questions_and_server_deadline(self):
  e=self.exam.start('1');self.assertEqual(e['count'],10);self.assertEqual(e['deadline']-e['started'],900)
  row=self.exam._row('1');self.assertEqual(len({q['id'] for q in json.loads(row['snapshot'])}),10)
  self.assertNotIn('correct',e['question']);self.assertNotIn('hint',e['question']);self.assertNotIn('explanation',e['question'])
 def test_resume_and_restart_cannot_reset_the_clock(self):
  first=self.exam.start('1');self.now+=70
  again=self.exam.start('1');self.assertEqual(again['id'],first['id']);self.assertEqual(again['deadline'],first['deadline'])
  self.s.close();self.s=Store(self.path);self.exam=Exam(self.s,lambda:self.now)
  self.assertEqual(self.exam.get('1')['remaining_seconds'],830)
 def test_edit_answers_and_previous_navigation_before_submission(self):
  e=self.exam.start('1');self.exam.act('1',e['id'],0,1);self.exam.act('1',e['id'],1,2)
  back=self.exam.act('1',e['id'],0);self.assertEqual(back['question']['selected'],1)
  changed=self.exam.act('1',e['id'],0,3);self.assertEqual(changed['answered'],2);self.assertEqual(changed['question']['selected'],3)
  self.assertNotIn('review',changed)
 def test_deadline_rejects_late_answers_even_without_client_timer(self):
  e=self.exam.start('1');self.exam.act('1',e['id'],0,0);self.now=e['deadline']
  result=self.exam.act('1',e['id'],1,1)
  self.assertEqual(result['status'],'expired');self.assertEqual(result['answered'],1)
  self.assertEqual(result['review'],[]);self.assertEqual(self.exam.get('1',e['id'],reveal=True)['review'][1]['selected'],None)
 def test_finish_grades_snapshot_and_keeps_practice_progress_separate(self):
  e=self.exam.start('1');questions=json.loads(self.exam._row('1')['snapshot'])
  for i,q in enumerate(questions):self.exam.act('1',e['id'],i,q['correct'])
  result=self.exam.act('1',e['id'],finish=True)
  self.assertEqual(result['score'],10);self.assertEqual(result['percent'],100)
  self.assertEqual(self.study.summary('1')['done'],0);self.assertEqual(self.study.summary('1')['exams_completed'],1)
  self.assertEqual(self.exam.act('1',e['id'],0,0)['score'],10)
 def test_early_finish_counts_unanswered_questions_and_is_idempotent(self):
  e=self.exam.start('1');result=self.exam.act('1',e['id'],finish=True)
  self.assertEqual(result['score'],0);self.assertEqual(result['answered'],0)
  self.assertEqual(self.exam.act('1',e['id'],finish=True)['status'],'finished')
 def test_other_user_cannot_read_or_modify_an_exam(self):
  e=self.exam.start('1');self.assertFalse(self.exam.get('2',e['id'])['exists'])
  with self.assertRaises(StudyError):self.exam.act('2',e['id'],0,0)
 def test_question_edit_after_start_does_not_change_the_exam(self):
  e=self.exam.start('1');q=e['question']
  original=self.s.question(q['id']);original['text']='Обновлённый текст вопроса'
  with self.s.db:self.s.db.execute('UPDATE questions SET data=? WHERE id=?',(json.dumps(original),q['id']))
  self.assertEqual(self.exam.get('1')['question']['text'],q['text'])
 def test_new_attempt_after_finish_has_new_id(self):
  a=self.exam.start('1');self.exam.act('1',a['id'],finish=True);b=self.exam.start('1');self.assertNotEqual(a['id'],b['id']);self.assertEqual(a['assignment_id'],b['assignment_id']);self.assertEqual(b['attempt_no'],2)

XML=b'''<yandexsearch><response><results><grouping><group><doc><url>https://university.example/lesson.pdf</url><title>Pump <hlword>cavitation</hlword></title><passages><passage>Pressure below saturated vapor pressure.</passage></passages></doc><doc><url>javascript:alert(1)</url><title>unsafe</title></doc></group></grouping></results></response></yandexsearch>'''
class SearchTests(DatabaseCase):
 def client(self,opener=None):
  self.calls=[]
  def fetch(req,**kwargs):
   self.calls.append(req)
   return io.BytesIO(json.dumps({'rawData':base64.b64encode(XML).decode()}).encode())
  return WebSearch(self.path,key='private-test-secret',folder='test-folder',opener=opener or fetch)
 def test_real_protocol_and_safe_result_parsing_without_key_disclosure(self):
  client=self.client();r=client.search('1','кавитация')
  self.assertEqual(len(r['results']),1);self.assertEqual(r['results'][0]['title'],'Pump cavitation')
  self.assertEqual(self.calls[0].full_url,'https://searchapi.api.cloud.yandex.net/v2/web/search')
  self.assertEqual(self.calls[0].get_header('Authorization'),'Api-Key private-test-secret')
  self.assertNotIn('private-test-secret',json.dumps(r))
  payload=json.loads(self.calls[0].data);self.assertEqual(payload['query']['queryText'],'кавитация');self.assertNotIn('profile',payload)
 def test_cache_does_not_charge_another_request(self):
  client=self.client();client.search('1','кавитация');r=client.search('2','КАВИТАЦИЯ')
  self.assertTrue(r['cached']);self.assertEqual(len(self.calls),1)
 def test_user_and_global_limits_bound_paid_requests(self):
  client=self.client()
  with patch.dict(os.environ,{'WEB_SEARCH_USER_HOURLY_LIMIT':'1','WEB_SEARCH_DAILY_LIMIT':'2'}):
   client.search('1','насос')
   with self.assertRaises(SearchError):client.search('1','арматура')
   client.search('2','арматура')
   with self.assertRaises(SearchError):client.search('3','нефть')
  self.assertEqual(len(self.calls),2)
 def test_disabled_client_and_remote_error_are_actionable_and_secret_free(self):
  with self.assertRaises(SearchError):WebSearch(self.path,key='',folder='').search('1','насос')
  def fail(*a,**k):raise HTTPError('https://upstream.test',401,'private-test-secret',{},None)
  with self.assertRaises(SearchError) as error:self.client(fail).search('1','насос')
  self.assertNotIn('private-test-secret',str(error.exception));self.assertIn('Ключ',str(error.exception))
 def test_xml_entities_and_upstream_errors_rejected(self):
  for raw in [b'<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a/>',b'<error>bad</error>',b'not xml']:
   with self.assertRaises(SearchError):parse_results(raw)
 def test_query_validation(self):
  client=self.client()
  for query in ['',None,'a'*181]:
   with self.assertRaises(SearchError):client.search('1',query)
