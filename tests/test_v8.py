import hashlib,io,json,os,secrets,sqlite3,tempfile,time,unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
import test_miniapp
from test_v4 import DatabaseCase
from trainer.repository import Store,password_hash
from trainer.profile import Profile
from trainer.study import Study,StudyError
from trainer.exam import Exam
from trainer.monthly import Monthly,make_paper
from trainer.leaderboard import Leaderboard
from trainer.news import News,QUERIES,canonical
from trainer.web_search import WebSearch
from trainer.webhook import Inbox

class StatusAndRankingTests(DatabaseCase):
 def test_corporate_mirrors_do_not_inflate_tv_count(self):
  news=News(self.path)
  news._write(self.s,'tv',[{'url':'https://www.transneft.ru/media-center/corporate-media/tv/real-post/','title':'One'}, {'url':'https://tt.transneft.ru/media-center/corporate-media/tv/real-post/','title':'One mirrored'}, {'url':'https://www.transneft.ru/media-center/corporate-media/tv/another-post/','title':'Two'}])
  self.assertEqual(news.feed('tv')['total'],2)
  self.assertEqual(news.feed()['total'],2)
 def test_unattempted_assignment_never_shows_failure_even_after_due_date(self):
  monthly=Monthly(self.s);row=monthly.ensure('1')
  self.assertEqual(monthly.describe(row)['status'],'pending')
  self.assertEqual(Monthly(self.s,lambda:row['due']+1).describe(row)['status'],'unstarted')
  self.assertEqual(monthly.describe(row)['attempts'],[])
 def test_migration_detaches_v6_empty_adopted_records_but_keeps_native_attempts(self):
  now=time.time();monthly=Monthly(self.s);assignment=monthly.ensure('1');paper=assignment['snapshot']
  with self.s.db:
   self.s.db.execute("INSERT INTO exams(id,uid,department,started,deadline,snapshot,status,finished,assignment_id,attempt_no) VALUES('old-empty','1','transport',?,?,?,'expired',?,?,1)",(now-3600,now-2700,paper,now-2700,assignment['id']))
   self.s.db.execute('ALTER TABLE exams DROP COLUMN origin')
  self.s.close();self.s=Store(self.path)
  result=Monthly(self.s).catalog('1')['items'][0]
  self.assertEqual(result['attempts_left'],3);self.assertEqual(result['status'],'pending')
  self.assertEqual(self.s.db.execute("SELECT origin FROM exams WHERE id='old-empty'").fetchone()[0],'legacy_unattempted')
  e=Exam(self.s).start('1');Exam(self.s).act('1',e['id'],finish=True)
  self.assertEqual(Monthly(self.s).catalog('1')['items'][0]['attempts_left'],2)
 def test_public_ranking_ties_achievements_and_no_contact_or_max_identity_leak(self):
  for uid,name in [('1','Иванов Иван Иванович'),('2','Петров Пётр Иванович'),('3','Тестов Алексей Сергеевич')]:
   self.study.department(uid,'transport');Profile(self.s).save(uid,name,'Инженер')
  qids=[r[0] for r in self.s.db.execute("SELECT id FROM questions WHERE department='transport' LIMIT 2")]
  with self.s.db:
   for uid in ['1','2']:
    for qid in qids:self.s.db.execute('INSERT INTO rating_scores VALUES(?,?,10)',(uid,qid));self.s.db.execute('INSERT INTO answers VALUES(?,?,?,2)',(uid,qid,'2026-11-30'))
   self.s.db.execute("INSERT INTO messenger_profiles(uid,platform,phone,username) VALUES('2','max','+79000000000','private_username')")
  board=Leaderboard(self.s).standings('1');self.assertEqual([r['rank'] for r in board['items']],[1,1,3])
  self.assertEqual(board['me']['points'],20);self.assertTrue(board['me']['achievements'])
  for r in board['items']:
   self.assertNotIn('uid',r);self.assertNotIn('phone',r);self.assertNotIn('username',r)
  self.assertNotIn('private_username',json.dumps(board));self.assertNotIn('+79000000000',json.dumps(board))
  other=next(r for r in board['items'] if not r['is_me']);profile=Leaderboard(self.s).profile('1',other['slug']);self.assertEqual(profile['full_name'],other['full_name'])

class NewsRefreshTests(DatabaseCase):
 class Search:
  enabled=True
  def __init__(self):self.calls=[];self.started=Event();self.release=Event();self.release.set()
  def search(self,uid,query,**kwargs):
   self.calls.append(kwargs);self.started.set();self.release.wait(3)
   category=next(k for k,v in QUERIES.items() if v==query)
   count=3 if kwargs['period']=='PERIOD_MONTH' else 15
   def url(i):return {'company':f'https://www.transneft.ru/media-center/newspress/news/story-{i}/','tv':f'https://www.transneft.ru/media-center/corporate-media/tv/video-{i}/','industry':f'https://neftegaz.ru/news/1234{i}-story/'}[category]
   return {'results':[{'url':url(i),'title':f'Реальная публикация {i}','snippet':'Фрагмент','modified':'20261130'} for i in range(count)]}
 def wait_done(self,news):
  until=time.monotonic()+5
  while time.monotonic()<until:
   status=news.feed()['refresh']
   if status['state']!='running':return status
   time.sleep(.02)
  self.fail('Refresh did not finish')
 def test_minimum_ten_each_section_dedup_and_period_expansion(self):
  search=self.Search();news=News(self.path,search=search);self.assertEqual(news.refresh(),{})
  self.assertEqual(news.feed()['counts'],{'company':15,'tv':15,'industry':15});self.assertEqual(len(search.calls),6)
  self.assertEqual(news.feed('tv')['total'],15)
 def test_manual_button_starts_background_fresh_request_and_coalesces_repeated_taps(self):
  search=self.Search();search.release.clear();news=News(self.path,search=search)
  start=time.monotonic();self.assertEqual(news.request_refresh()['state'],'running');self.assertLess(time.monotonic()-start,1)
  self.assertTrue(search.started.wait(2));self.assertEqual(news.request_refresh()['state'],'running');self.assertEqual(len(search.calls),1)
  search.release.set();self.assertEqual(self.wait_done(news)['state'],'done')
  before=len(search.calls);recent=news.request_refresh();self.assertGreater(recent['retry_after'],0);self.assertEqual(len(search.calls),before)
  self.assertTrue(all(c['fresh'] for c in search.calls));self.assertGreaterEqual(news.feed('company')['total'],10)
 def test_max_channels_need_admin_read_permission_and_use_real_post_links(self):
  class Disabled:enabled=False
  class API:
   def __init__(self):self.calls=[];self.allowed=True
   def call(self,method,endpoint,params=None):
    self.calls.append((method,endpoint))
    if endpoint=='chats/-123':return {'type':'channel','title':'Публичный канал ТН'}
    if endpoint.endswith('/members/me'):return {'is_admin':self.allowed,'permissions':['read_all_messages'] if self.allowed else []}
    return {'messages':[{'url':f'https://max.ru/channel/post{i}','timestamp':int(time.time()*1000),'body':{'text':f'Новость {i}\nПодробности'}} for i in range(12)]}
  api=API();news=News(self.path,search=Disabled(),max_api=api)
  with patch.dict(os.environ,{'MAX_NEWS_CHANNELS':json.dumps({'company':[{'chat_id':'-123','public':True}]})}):
   news.refresh();feed=news.feed('company');self.assertEqual(feed['total'],12);self.assertEqual(feed['items'][0]['provider'],'max')
   self.assertTrue(all(method=='GET' for method,_ in api.calls))
   api.allowed=False;self.assertIn('company',news.refresh(force=True))
 def test_fresh_search_bypasses_cached_provider_reply(self):
  from test_v4 import XML
  calls=[]
  def opener(req,**kwargs):calls.append(json.loads(req.data));return io.BytesIO(json.dumps({'rawData':__import__('base64').b64encode(XML).decode()}).encode())
  search=WebSearch(self.path,key='test',folder='test-folder',opener=opener)
  search.search('_news','новости',news=True);search.search('_news','новости',news=True);self.assertEqual(len(calls),1)
  search.search('_news','новости',news=True,fresh=True);self.assertEqual(len(calls),2)

class ResetHTTPTests(unittest.TestCase):
 setUp=test_miniapp.MiniAppTests.setUp
 tearDown=test_miniapp.MiniAppTests.tearDown
 request=test_miniapp.MiniAppTests.request
 login=test_miniapp.MiniAppTests.login
 def setup_people(self):
  self.app.admins={'5'};self.store.set('portal_admin_password',password_hash('test-admin-password'))
  study=Study(self.store)
  for uid in ['5','6']:
   study.department(uid,'transport');Profile(self.store).save(uid,'Иванов Иван '+('Тестович' if uid=='5' else 'Примерович'),'Инженер')
  self.login('5');self.headers={'X-Admin-Session':self.request('/api/admin/login',{'password':'test-admin-password'})[1]['admin_session']}
  self.q=study.start('6');row=study.session('6');q=self.store.question(self.q['question']['id']);order=json.loads(row['orders'])[0];study.answer('6',row['token'],0,order.index(q['correct']))
  self.public=Leaderboard(self.store).standings('5')['items'];self.slug=next(r['slug'] for r in self.public if r['full_name'].endswith('Примерович'))
  link=self.app.launch_url('6');launch=parse_qs(urlsplit(link).fragment)['launch'][0]
  self.target_session=self.request('/api/auth',{'launch':launch})[1]['session']
 def prepare(self,mode='factory',uid='6'):
  code,data,_=self.request('/api/admin/reset/prepare',{'uid':uid,'mode':mode,'password':'test-admin-password'},self.headers);self.assertEqual(code,200);return data['confirmation']
 def test_progress_reset_preserves_profile_department_contact_and_clears_scores(self):
  self.setup_people()
  with self.store.db:self.store.db.execute("INSERT INTO messenger_profiles(uid,platform,phone) VALUES('6','max','+79000000000')")
  ticket=self.prepare('progress');code,data,_=self.request('/api/admin/reset/confirm',{'uid':'6','confirmation':ticket},self.headers)
  self.assertEqual(code,200);self.assertFalse(data['self_reset'])
  self.assertTrue(Profile(self.store).get('6')['complete']);self.assertEqual(Study(self.store).summary('6')['answered'],0)
  self.assertEqual(self.store.db.execute("SELECT phone FROM messenger_profiles WHERE uid='6'").fetchone()[0],'+79000000000')
  self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM rating_scores WHERE uid='6'").fetchone()[0],0)
  self.assertEqual(self.request('/api/me',extra={'Cookie':'','Authorization':'Study '+self.target_session})[0],401)
 def test_factory_reset_purges_identity_results_sessions_public_profile_and_encrypted_events(self):
  self.setup_people();inbox=self.server.inbox if hasattr(self.server,'inbox') else Inbox(self.path,'secret'*8)
  event={'update_type':'bot_started','timestamp':int(time.time()*1000),'user':{'user_id':6,'first_name':'Личные данные'}}
  inbox.enqueue(event);event_id=self.store.db.execute('SELECT id FROM webhook_events WHERE owner_uid="6"').fetchone()[0]
  ticket=self.prepare();self.assertEqual(self.request('/api/admin/reset/confirm',{'uid':'6','confirmation':ticket},self.headers)[0],200)
  for table in ['users','user_profiles','user_activity','answers','exams','monthly_exams','public_profiles','web_sessions','audit']:
   self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM '+table+' WHERE uid=?',('6',)).fetchone()[0],0,table)
  self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM webhook_events WHERE owner_uid="6"').fetchone()[0],0)
  self.assertFalse(inbox.enqueue(event))
  self.assertEqual(self.request('/api/leaderboard/profile',{'slug':self.slug})[0],409)
  self.assertEqual(self.request('/api/me',extra={'Cookie':'','Authorization':'Study '+self.target_session})[0],401)
  from app import dispatch
  from trainer.learning import Learning
  from test_system import FakeAPI
  api=FakeAPI();api.ack=lambda _:None;dispatch(Learning(self.store,api),api,event,'max',event_id=event_id)
  self.assertIsNone(self.store.user('6'))
  dispatch(Learning(self.store,api),api,{**event,'timestamp':int(time.time()*1000)+1000},'max')
  self.assertIsNotNone(self.store.user('6'));self.assertFalse(Profile(self.store).get('6')['complete'])
 def test_reset_requires_allowlist_admin_session_password_target_binding_and_one_use_ticket(self):
  self.setup_people()
  body={'uid':'6','mode':'factory','password':'test-admin-password'}
  self.assertEqual(self.request('/api/admin/reset/prepare',body)[0],403)
  self.assertEqual(self.request('/api/admin/reset/prepare',{**body,'password':'wrong'},self.headers)[0],403)
  token=self.prepare();self.assertEqual(self.request('/api/admin/reset/confirm',{'uid':'5','confirmation':token},self.headers)[0],409)
  self.assertEqual(self.request('/api/admin/reset/confirm',{'uid':'6','confirmation':token},self.headers)[0],200)
  self.assertEqual(self.request('/api/admin/reset/confirm',{'uid':'6','confirmation':token},self.headers)[0],403)
 def test_expired_admin_session_recovers_with_password_without_manual_target_entry(self):
  self.setup_people()
  with self.store.db:self.store.db.execute('UPDATE admin_sessions SET expires=0')
  body={'uid':'6','mode':'factory','password':'test-admin-password'}
  self.assertEqual(self.request('/api/admin/reset/prepare',body,self.headers)[0],403)
  code,login,_=self.request('/api/admin/login',{'password':body['password']})
  self.assertEqual(code,200);self.headers={'X-Admin-Session':login['admin_session']}
  token=self.prepare();self.assertIsNotNone(self.store.user('6'))
  self.assertEqual(self.request('/api/admin/reset/confirm',{'uid':'6','confirmation':token},self.headers)[0],200)
  self.assertIsNone(self.store.user('6'))
 def test_expired_reset_confirmation_can_be_prepared_again_after_password_login(self):
  self.setup_people();old=self.prepare()
  with self.store.db:self.store.db.execute('UPDATE reset_requests SET expires=0')
  self.assertEqual(self.request('/api/admin/reset/confirm',{'uid':'6','confirmation':old},self.headers)[0],403)
  code,login,_=self.request('/api/admin/login',{'password':'test-admin-password'})
  self.assertEqual(code,200);self.headers={'X-Admin-Session':login['admin_session']}
  new=self.prepare();self.assertNotEqual(old,new)
  self.assertEqual(self.request('/api/admin/reset/confirm',{'uid':'6','confirmation':new},self.headers)[0],200)
 def test_own_reset_revokes_admin_and_study_session_and_returns_logout_signal(self):
  self.setup_people();token=self.prepare('factory',uid='5')
  code,result,_=self.request('/api/admin/reset/confirm',{'uid':'5','confirmation':token},self.headers)
  self.assertEqual(code,200);self.assertTrue(result['self_reset']);self.assertEqual(self.request('/api/me')[0],401)
  self.assertIsNone(self.store.user('5'));self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM audit WHERE uid='5'").fetchone()[0],0)
 def test_public_top_requires_bot_login(self):
  self.assertEqual(self.request('/api/leaderboard',{})[0],401)
