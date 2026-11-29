import hashlib
import hmac
import http.client
import io
import json
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
import zipfile
import test_miniapp
from test_v4 import DatabaseCase
from test_system import FakeAPI
from trainer.administration import Administration,AdminError,digest
from trainer.repository import password_hash,Store
from trainer.identity import save_identity,save_phone,event_identity
from trainer.study import Study,StudyError
from trainer.learning import Learning
from trainer.media import MediaAPI,max_upload_url

class NavigationTests(DatabaseCase):
 def correct_at(self,index):
  l=self.study.navigate('1',index=index);row=self.study.session('1');q=self.s.question(l['question']['id'])
  return self.study.answer('1',row['token'],index,json.loads(row['orders'])[index].index(q['correct']))
 def test_jump_forward_preserves_unanswered_and_completes_out_of_order(self):
  l=self.study.start('1');token=l['token']
  jumped=self.study.navigate('1',index=4)
  self.assertFalse(jumped['reviewed']);self.assertNotIn('correct_text',jumped['question'])
  self.assertEqual(self.study.summary('1')['done'],0)
  self.correct_at(4);self.assertEqual(self.study.session('1')['idx'],0)
  self.assertEqual(self.study.current('1')['done'],1)
  for i in [2,0,3,1]:last=self.correct_at(i)
  self.assertTrue(last['lesson']['complete']);self.assertEqual(self.study.summary('1')['done'],5)
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM practice_attempts').fetchone()[0],5)
  self.study.navigate('1',index=4)
  with self.assertRaises(StudyError):self.study.answer('1',token,4,0)
 def test_retry_on_two_questions_survives_reopen_and_keeps_scores(self):
  self.study.start('1')
  for i in [0,3]:
   self.study.navigate('1',index=i);row=self.study.session('1');q=self.s.question(json.loads(row['qids'])[i]);order=json.loads(row['orders'])[i]
   self.study.answer('1',row['token'],i,next(j for j in range(4) if order[j]!=q['correct']))
  self.s.close();self.s=Store(self.path);self.study=Study(self.s)
  for i in [0,3]:
   l=self.study.navigate('1',index=i);self.assertTrue(l['question']['hint']);self.assertEqual(len(l['question']['rejected']),1)
   self.assertEqual(self.correct_at(i)['score'],1)
 def test_passed_exam_clears_administrator_debt_counts(self):
  from trainer.exam import Exam
  with self.s.db:self.s.db.execute('UPDATE exam_assignments SET due=? WHERE uid=?',(time.time()-1,'1'))
  exam=Exam(self.s);state=exam.start('1');qs=json.loads(exam._row('1')['snapshot'])
  for i,q in enumerate(qs):exam.act('1',state['id'],i,q['correct'])
  exam.act('1',state['id'],finish=True)
  people=Administration(self.s,{'9'}).people(debts=True)
  self.assertEqual(people['overview']['overdue'],0);self.assertEqual(people['total'],0)
 def test_bounds_and_full_topic_list(self):
  l=self.study.start('1','transport-01');self.assertGreaterEqual(l['count'],30)
  self.assertEqual(len(l['questions']),l['count'])
  for i in [-1,l['count'],True,'1']:
   with self.assertRaises(StudyError):self.study.navigate('1',index=i)

class AdminHTTPTests(unittest.TestCase):
 setUp=test_miniapp.MiniAppTests.setUp
 tearDown=test_miniapp.MiniAppTests.tearDown
 request=test_miniapp.MiniAppTests.request
 login=test_miniapp.MiniAppTests.login
 signed=test_miniapp.MiniAppTests.signed
 def unlock(self,uid='5'):
  self.app.admins={'5'};self.store.set('portal_admin_password',password_hash('test-only-password'))
  self.login(uid)
  code,data,_=self.request('/api/admin/login',{'password':'test-only-password'})
  self.assertEqual(code,200);return {'X-Admin-Session':data['admin_session']}
 def test_allowlist_password_session_binding_and_logout(self):
  headers=self.unlock()
  self.assertEqual(self.request('/api/admin/people',{},headers)[0],200)
  self.assertEqual(self.request('/api/admin/people',{})[0],403)
  old=self.cookie;self.login('5')
  self.assertEqual(self.request('/api/admin/people',{},headers)[0],403)
  self.cookie=old
  self.assertEqual(self.request('/api/admin/logout',{},headers)[0],200)
  self.assertEqual(self.request('/api/admin/people',{},headers)[0],403)
  self.login('6');self.assertEqual(self.request('/api/admin/login',{'password':'test-only-password'})[0],403)
 def test_real_http_download_head_xlsx_opens_and_is_one_use(self):
  headers=self.unlock();Study(self.store).ensure('6')
  save_identity(self.store,'6',{'id':6,'first_name':'Пётр','last_name':'Иванов','username':'petr'},'max')
  code,data,_=self.request('/api/admin/export',{'format':'xlsx'},headers);self.assertEqual(code,200)
  def raw(method):
   c=http.client.HTTPConnection('127.0.0.1',self.server.server_address[1],timeout=10)
   c.request(method,data['url']);r=c.getresponse();result=(r.status,dict(r.getheaders()),r.read());c.close();return result
  self.assertEqual(raw('HEAD')[0],200)
  code,meta,content=raw('GET');self.assertEqual(code,200)
  self.assertIn('attachment',meta['Content-Disposition']);self.assertTrue(content.startswith(b'PK'))
  from openpyxl import load_workbook
  wb=load_workbook(io.BytesIO(content));self.assertEqual(len(wb.sheetnames),6)
  values=list(wb['Участники'].values);self.assertEqual(len(values),3);self.assertIn('petr',values[2]);self.assertIn('Имя MAX',values[0])
  self.assertEqual(raw('GET')[0],403)
 def test_password_change_revokes_sessions_and_download_tickets_persistently(self):
  headers=self.unlock();ticket=self.request('/api/admin/export',{'format':'csv'},headers)[1]
  self.assertEqual(self.request('/api/admin/password',{'current':'wrong','new':'replacement-password'},headers)[0],403)
  self.assertEqual(self.request('/api/admin/password',{'current':'test-only-password','new':'replacement-password'},headers)[0],200)
  self.assertEqual(self.request('/api/admin/people',{},headers)[0],403)
  self.assertEqual(self.request(ticket['url'])[0],403)
  self.assertEqual(self.request('/api/admin/login',{'password':'test-only-password'})[0],403)
  self.assertEqual(self.request('/api/admin/login',{'password':'replacement-password'})[0],200)
  self.assertNotIn('replacement-password',self.store.get('portal_admin_password'))
 def test_lockout_expiration_and_expired_ticket(self):
  headers=self.unlock()
  for _ in range(5):self.assertEqual(self.request('/api/admin/login',{'password':'wrong'})[0],403)
  self.assertEqual(self.request('/api/admin/login',{'password':'test-only-password'})[0],403)
  with self.store.db:self.store.db.execute('UPDATE admin_failures SET blocked=?',(time.time()-1,))
  self.assertEqual(self.request('/api/admin/login',{'password':'test-only-password'})[0],200)
  ticket=self.request('/api/admin/export',{'format':'xlsx'},headers)[1]
  with self.store.db:self.store.db.execute('UPDATE report_tickets SET expires=0')
  self.assertEqual(self.request(ticket['url'])[0],403)
  with self.store.db:self.store.db.execute('UPDATE admin_sessions SET expires=0')
  self.assertEqual(self.request('/api/admin/people',{},headers)[0],403)
 def test_signed_identity_and_verified_phone_are_in_search_details_export(self):
  self.unlock();self.request('/api/auth',{'init_data':self.signed(user=json.dumps({'id':5,'username':'ivan','first_name':'Иван','last_name':'Иванов'}))})
  # Existing cookie is still valid; signed identity writes authenticated messenger fields.
  stamp=str(int(time.time()));phone='+79000000000'
  check=f'authDate={stamp}\nphone={phone[1:]}\nuserId=5'
  body={'phone':phone,'authDate':stamp,'hash':hmac.new(b'test-bot-token',check.encode(),hashlib.sha256).hexdigest()}
  self.assertEqual(self.request('/api/contact',body)[0],200)
  self.assertEqual(self.request('/api/me')[1]['phone'],phone)
  self.assertEqual(self.request('/api/contact',{**body,'phone':'+79111111111'})[0],409)
  self.login('6');self.assertEqual(self.request('/api/contact',body)[0],409)
  admin=Administration(self.store,{'5'})
  people=admin.people('ivan')['items'];self.assertEqual(people[0]['phone'],phone)
  detail=admin.person('5');self.assertEqual(detail['messenger']['last_name'],'Иванов')
 def test_csv_filters_unfinished_visitors_and_other_user_activity_not_modified(self):
  headers=self.unlock();Study(self.store).ensure('77')
  save_identity(self.store,'77',{'user_id':77,'first_name':'Новый','username':'new_visitor'},'max')
  before=self.store.db.execute('SELECT last_seen FROM user_activity WHERE uid="77"').fetchone()[0]
  result=self.request('/api/admin/people',{'query':'new_visitor'},headers)[1]
  self.assertEqual(result['total'],1);self.assertEqual(result['items'][0]['uid'],'77')
  self.assertEqual(self.request('/api/admin/person',{'uid':'77'},headers)[0],200)
  self.assertEqual(self.store.db.execute('SELECT last_seen FROM user_activity WHERE uid="77"').fetchone()[0],before)
  ticket=self.request('/api/admin/export',{'format':'csv','query':'new_visitor'},headers)[1]
  content=self.request(ticket['url'])[1];z=zipfile.ZipFile(io.BytesIO(content));text=z.read('Участники.csv').decode('utf-8-sig')
  self.assertIn('new_visitor',text);self.assertEqual(len(text.splitlines()),2)

class ChatAndUploadTests(DatabaseCase):
 def test_welcome_only_three_actions_and_old_admin_callbacks_require_portal_password(self):
  api=FakeAPI();api.launch_url=lambda uid:'https://example.org/app/'
  app=Learning(self.s,api,admins={'1'});app.handle('1','/start')
  labels=[t for row in api.out[-1][2] for t,_ in row]
  self.assertEqual(labels,['Открыть портал обучения','ФИО и должность','Администратор'])
  app.handle('1','super:export:xlsx:all')
  self.assertIn('пароль',api.out[-1][1]);self.assertNotIn('Участников:',api.out[-1][1])
 def test_official_file_upload_host_and_payload(self):
  from tempfile import TemporaryDirectory
  from pathlib import Path
  with TemporaryDirectory() as folder:
   path=Path(folder)/'report.xlsx';path.write_bytes(b'PK-demo')
   api=MediaAPI('max','test');calls=[]
   def call(method,endpoint,params=None,payload=None):
    calls.append((method,endpoint,params,payload))
    return {'url':'https://fu.oneme.ru/api/upload.do?sig=signed'} if endpoint=='uploads' else {}
   api.call=call
   with patch.object(api,'multipart',return_value={'fileId':123,'token':'upload-result'}) as upload,patch('trainer.media.time.sleep'):
    api.document('1',path,'Report')
   self.assertEqual(upload.call_args.args[2],'data');self.assertEqual(calls[-1][3]['attachments'][0],{'type':'file','payload':{'token':'upload-result'}})
  self.assertTrue(max_upload_url('https://iu.oneme.ru/uploadImage?sig=x'))
  for url in ['http://fu.oneme.ru/a','https://fu.oneme.ru.evil.test/a','https://fu.oneme.ru@evil.test/a','https://evil.test/a','https://fu.oneme.ru:444/a']:
   self.assertFalse(max_upload_url(url))

 def test_multipart_excel_keeps_filename_mime_and_rejects_upload_redirect(self):
  from pathlib import Path
  from tempfile import TemporaryDirectory
  from unittest.mock import Mock
  from urllib.request import Request
  from trainer.media import UploadRedirect
  from trainer.adapters import APIError
  response=Mock();response.__enter__=Mock(return_value=io.BytesIO(b'{"token":"result"}'));response.__exit__=Mock(return_value=False)
  opener=Mock();opener.open.return_value=response
  with TemporaryDirectory() as folder:
   p=Path(folder)/'training-report.xlsx';p.write_bytes(b'PK-test')
   with patch('trainer.media.build_opener',return_value=opener):MediaAPI('max','test').multipart('https://fu.oneme.ru/api/upload.do',{},'data',p)
  req=opener.open.call_args.args[0]
  self.assertIn(b'filename="training-report.xlsx"',req.data)
  self.assertIn(b'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',req.data)
  self.assertNotIn('Authorization',req.headers)
  with self.assertRaises(APIError):UploadRedirect().redirect_request(Request('https://fu.oneme.ru/a'),None,302,'',{},'https://other.test/file')
