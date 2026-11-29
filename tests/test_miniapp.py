import hashlib,hmac,http.client,json,tempfile,time,unittest
from pathlib import Path
from urllib.parse import urlencode,urlsplit,parse_qs
from trainer.catalog import load_seed
from trainer.repository import Store
from trainer.library import Library,catalog
from trainer.miniapp import MiniApp,AuthError,validate_init
from trainer.webhook import Inbox,start_server

class MiniAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db.sqlite3'
        self.store=Store(self.path);self.store.seed(load_seed());self.lib=Library(Path(self.tmp.name)/'library')
        self.app=MiniApp(self.path,self.lib,'test-bot-token','secret'*8,'http://127.0.0.1',secure=False)
        self.server=start_server(Inbox(self.path,'secret'*8),'secret'*8,port=0,host='127.0.0.1',miniapp=self.app)
        self.app.base_url='http://127.0.0.1:'+str(self.server.server_address[1]);self.cookie=''
    def tearDown(self):self.server.shutdown();self.server.server_close();self.store.close();self.tmp.cleanup()
    def request(self,path,body=None,extra=None):
        headers={'Content-Type':'application/json','X-Study-Request':'1','Cookie':self.cookie};headers.update(extra or {})
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_address[1],timeout=5)
        c.request('POST' if body is not None else 'GET',path,body=json.dumps(body) if body is not None else None,headers=headers)
        r=c.getresponse();data=r.read();cookie=r.getheader('Set-Cookie');status=r.status;c.close()
        return status,json.loads(data) if data.startswith(b'{') else data,cookie
    def login(self,uid='5'):
        link=self.app.launch_url(uid);launch=parse_qs(urlsplit(link).fragment)['launch'][0]
        status,data,cookie=self.request('/api/auth',{'launch':launch});self.assertEqual(status,200)
        self.cookie=cookie.split(';')[0];return launch
    def signed(self,**changes):
        params={'auth_date':str(int(time.time())),'user':json.dumps({'id':5},separators=(',',':'))};params.update(changes)
        key=hmac.new(b'WebAppData',b'test-bot-token',hashlib.sha256).digest()
        check='\n'.join(k+'='+v for k,v in sorted(params.items()))
        params['hash']=hmac.new(key,check.encode(),hashlib.sha256).hexdigest();return urlencode(params)
    def test_native_signature_both_platforms_and_tampering(self):
        for p in ('max','telegram'):self.assertEqual(validate_init(self.signed(),'test-bot-token',p),'5')
        with self.assertRaises(AuthError):validate_init(self.signed()+'&user=%7B%22id%22%3A99%7D','test-bot-token','max')
        with self.assertRaises(AuthError):validate_init(self.signed().replace('auth_date=','auth_date=1'),'test-bot-token','max')
        with self.assertRaises(AuthError):validate_init(self.signed(auth_date='1'),'test-bot-token','max')
    def test_native_login_cookie_is_httponly(self):
        status,data,cookie=self.request('/api/auth',{'init_data':self.signed()})
        self.assertEqual(status,200);self.assertIn('HttpOnly',cookie);self.assertNotIn('token',data)
    def test_webview_auth_works_when_third_party_cookies_are_blocked(self):
        status,data,_=self.request('/api/auth',{'init_data':self.signed()})
        self.assertEqual(status,200)
        status,profile,_=self.request('/api/me',extra={'Cookie':'','Authorization':'Study '+data['session']})
        self.assertEqual(status,200);self.assertEqual(profile['uid'],'5')
    def test_signed_link_one_use_and_expired(self):
        launch=self.login();self.assertEqual(self.request('/api/auth',{'launch':launch})[0],401)
        raw=json.dumps({'uid':'5','exp':1,'nonce':'test'}).encode()
        import base64
        p=base64.urlsafe_b64encode(raw).decode().rstrip('=');s=hmac.new(self.app.secret,p.encode(),hashlib.sha256).hexdigest()
        self.assertEqual(self.request('/api/auth',{'launch':p+'.'+s})[0],401)
    def test_no_progress_access_without_login_and_no_forged_uid(self):
        self.assertEqual(self.request('/api/me')[0],401)
        self.assertEqual(self.request('/api/auth',{'uid':'5'})[0],401)
    def test_cross_origin_mutations_rejected(self):
        self.login()
        self.assertEqual(self.request('/api/department',{'department':'energy'},{'Origin':'https://other.test'})[0],401)
        self.assertEqual(self.request('/api/department',{'department':'energy'},{'X-Study-Request':''})[0],401)
    def test_full_lesson_over_http_and_progress_shared_with_chat(self):
        self.login();self.assertEqual(self.request('/api/department',{'department':'transport'})[0],200)
        status,l,_=self.request('/api/lesson',{});self.assertEqual(status,200)
        for _ in range(5):
            q=self.store.question(l['question']['id']);s=self.store.db.execute('SELECT * FROM practice_sessions WHERE uid=?',('5',)).fetchone()
            order=json.loads(s['orders'])[l['index']]
            payload={'token':l['token'],'index':l['index'],'position':order.index(q['correct'])}
            status,result,_=self.request('/api/answer',payload);self.assertEqual(status,200)
            self.assertEqual(self.request('/api/answer',payload)[0],409);l=result['lesson']
        self.assertTrue(l['complete']);p=self.request('/api/me')[1];self.assertEqual(p['answered'],5)
        self.assertEqual(self.request('/api/lesson',{})[0],200)
    def test_users_cannot_use_other_users_session(self):
        self.login('5');self.request('/api/department',{'department':'energy'});l=self.request('/api/lesson',{})[1]
        self.login('6')
        self.assertEqual(self.request('/api/answer',{'token':l['token'],'index':0,'position':0})[0],409)
        self.assertEqual(self.request('/api/me')[1]['answered'],0)
    def test_static_ui_and_path_traversal_protection(self):
        status,html,_=self.request('/app/');self.assertEqual(status,200);self.assertIn('ТН · Обучение'.encode(),html)
        self.assertEqual(self.request('/app/../app.py')[0],404)
        self.assertEqual(self.request('/app/assets/transneft.png')[0],200)
    def test_catalog_does_not_leak_local_paths_or_secret(self):
        status,c,_=self.request('/api/catalog');self.assertEqual(status,200);self.assertEqual(len(c['departments']),10)
        self.assertNotIn('local_pdf',json.dumps(c));self.assertNotIn('test-bot-token',json.dumps(c))
    def test_search_returns_real_page_and_university_link(self):
        book=catalog()[0]
        with self.lib.connect() as db:
            db.execute('INSERT INTO pages VALUES(?,?,?)',(book['id'],28,'Режим движения жидкости оценивают по критерию Рейнольдса. Ламинарный поток.'))
        self.login();status,result,_=self.request('/api/search',{'query':'ламинарного'})
        self.assertEqual(status,200);self.assertEqual(result['results'][0]['page'],28)
        self.assertIn('#page=28',result['results'][0]['url'])
        self.assertEqual(self.request('/api/search',{'query':'" OR * ; DROP TABLE pages; --'})[0],200)
        self.assertEqual(self.request('/api/search',{'query':'НеСуществующийТермин'})[1]['results'],[])
    def test_lesson_does_not_send_correct_answer_before_submission(self):
        self.login();self.request('/api/department',{'department':'transport'});l=self.request('/api/lesson',{})[1]
        self.assertNotIn('correct',l['question']);self.assertNotIn('explanation',l['question'])
    def test_private_pdf_index_is_not_served(self):
        (Path(self.tmp.name)/'library/private.pdf').write_bytes(b'private')
        self.assertEqual(self.request('/library/private.pdf')[0],404)
    def test_profile_preferences_and_exam_routes_persist_and_are_user_scoped(self):
        self.login()
        status,p,_=self.request('/api/profile',{'full_name':'Иванов Иван Иванович','position':'Начальник отдела'})
        self.assertEqual(status,200);self.assertEqual(p['profile']['position'],'Начальник отдела')
        status,p,_=self.request('/api/preferences',{'preferences':{'mode':'dark','palette':'custom','custom_color':'#aa33bb','text_size':'large'}})
        self.assertEqual(status,200);self.assertEqual(self.request('/api/me')[1]['profile']['preferences']['custom_color'],'#aa33bb')
        self.assertEqual(self.request('/api/preferences',{'preferences':{'custom_color':'bad'}})[0],409)
        self.request('/api/department',{'department':'energy'})
        status,e,_=self.request('/api/exam/start',{});self.assertEqual(status,200);self.assertEqual(e['count'],10)
        selected=self.request('/api/exam/answer',{'id':e['id'],'index':0,'position':1})[1]
        self.assertEqual(selected['answered'],1);self.assertNotIn('correct',selected['question'])
        self.assertEqual(self.request('/api/exam')[1]['deadline'],e['deadline'])
        self.login('6');self.assertEqual(self.request('/api/exam/finish',{'id':e['id']})[0],409)
        self.assertFalse(self.request('/api/me')[1]['profile']['complete'])
    def test_exam_expiry_and_previous_question_over_http(self):
        self.login();self.request('/api/department',{'department':'transport'})
        e=self.request('/api/exam/start',{})[1]
        with self.store.db:self.store.db.execute('UPDATE exams SET deadline=? WHERE id=?',(time.time()-1,e['id']))
        result=self.request('/api/exam/answer',{'id':e['id'],'index':0,'position':0})[1]
        self.assertEqual(result['status'],'expired');self.assertEqual(result['answered'],0)
        lesson=self.request('/api/lesson',{'topic':'transport-01','replay':True})[1]
        s=self.store.db.execute('SELECT * FROM practice_sessions WHERE uid=?',('5',)).fetchone()
        q=self.store.question(lesson['question']['id']);pos=json.loads(s['orders'])[0].index(q['correct'])
        self.request('/api/answer',{'token':lesson['token'],'index':0,'position':pos})
        review=self.request('/api/lesson/view',{'token':lesson['token'],'delta':-1})[1]
        self.assertTrue(review['reviewed']);self.assertIn('correct_text',review['feedback'])
        self.assertEqual(self.request('/api/lesson/view',{'token':'old','delta':1})[0],409)
    def test_web_search_route_does_not_forward_profile(self):
        self.login();calls=[]
        class Search:
            enabled=True
            def search(self,uid,query):calls.append((uid,query));return {'results':[{'title':'Found','url':'https://example.org','snippet':'Text','kind':'web'}]}
        self.app.web_search=Search()
        self.request('/api/profile',{'full_name':'Иванов Иван','position':'Инженер'})
        status,result,_=self.request('/api/search',{'mode':'web','query':'кавитация'})
        self.assertEqual(status,200);self.assertEqual(result['results'][0]['kind'],'web');self.assertEqual(calls,[('5','кавитация')])
    def test_history_and_confirmed_reset_are_private_over_http(self):
        self.login();self.request('/api/department',{'department':'transport'})
        lesson=self.request('/api/lesson',{'topic':'transport-01'})[1]
        row=self.store.db.execute('SELECT * FROM practice_sessions WHERE uid=?',('5',)).fetchone()
        q=self.store.question(lesson['question']['id']);pos=json.loads(row['orders'])[0].index(q['correct'])
        self.request('/api/answer',{'token':lesson['token'],'index':0,'position':pos})
        status,h,_=self.request('/api/history',{'filter':'all'});self.assertEqual(status,200);self.assertEqual(h['total'],1)
        qid=h['items'][0]['qid'];self.assertEqual(self.request('/api/history/question',{'qid':qid})[0],200)
        self.assertEqual(self.request('/api/topic/reset',{'topic':'transport-01','confirmed':False})[0],409)
        self.assertEqual(self.request('/api/me')[1]['done'],1)
        reset=self.request('/api/topic/reset',{'topic':'transport-01','confirmed':True})[1];self.assertTrue(reset['replay'])
        me=self.request('/api/me')[1];self.assertEqual(me['done'],0);self.assertEqual(me['rating']['practice'],10)
        self.assertEqual(self.request('/api/history',{'filter':'archive'})[1]['total'],1)
        self.login('6');self.assertEqual(self.request('/api/history/question',{'qid':qid})[0],409)
        self.assertEqual(self.request('/api/history',{'filter':'archive'})[1]['total'],0)
    def test_exam_history_and_assignment_routes_are_owner_scoped(self):
        self.login();self.request('/api/department',{'department':'energy'})
        assignments=self.request('/api/assignments')[1]['items'];self.assertEqual(assignments[0]['status'],'pending')
        exam=self.request('/api/exam/start',{})[1];self.request('/api/exam/finish',{'id':exam['id']})
        history=self.request('/api/history',{'filter':'exams'})[1];self.assertEqual(history['total'],1)
        self.assertEqual(self.request('/api/history/exam',{'id':exam['id']})[1]['score'],0)
        self.login('6');self.assertFalse(self.request('/api/history/exam',{'id':exam['id']})[1]['exists'])
        self.assertEqual(self.request('/api/assignments')[1]['items'],[])
