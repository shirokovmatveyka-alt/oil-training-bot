import json
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from trainer.catalog import ROOT,load_seed,validate,fingerprint
from trainer.repository import Store
from trainer.study import Study,StudyError,TZ
from trainer.profile import Profile
from trainer.learning import Learning
from trainer.adapters import normalize,API
from unittest.mock import patch

BANK=load_seed()
class FakeAPI:
    def __init__(self):self.out=[];self.photos=[]
    def send(self,uid,text,rows=None):self.out.append((uid,text,rows))
    def photo(self,uid,path,caption):self.photos.append((uid,path,caption))

class SystemTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite3'
        self.s=Store(self.path);self.s.seed(BANK);self.api=FakeAPI()
        self.now=datetime(2026,11,29,23,59,tzinfo=TZ)
        self.app=Learning(self.s,self.api,clock=lambda:self.now)
        Profile(self.s).save('1','Иванов Иван Иванович','Инженер')
        self.app.handle('1','/start');self.app.handle('1','dept:transport')
    def tearDown(self):self.s.close();self.tmp.cleanup()
    def answer(self,good=True,uid='1'):
        s=self.app.session(uid);q=self.s.question(json.loads(s['qids'])[s['idx']]);order=json.loads(s['orders'])[s['idx']]
        valid=[i for i in range(4) if i not in json.loads(s['rejected'])]
        pos=next(i for i in valid if (order[i]==q['correct'])==good)
        self.app.handle(uid,f'answer:{s["token"]}:{s["idx"]}:{pos}')
    def test_bank_unique_valid_and_provenance_is_explicit(self):
        self.assertGreaterEqual(len(BANK['questions']),400)
        self.assertEqual(len({fingerprint(q['text']) for q in BANK['questions']}),len(BANK['questions']))
        for q in BANK['questions']:
            validate(q,BANK['departments'],BANK['topics'])
            self.assertTrue(q.get('source_refs'))
            if q['provenance']=='source_based':self.assertTrue(q['source_refs'][0].get('page'))
            if q['image']:self.assertTrue((ROOT/q['image']).is_file());self.assertTrue(q.get('image_source'))
        self.assertLess(sum(bool(q['image']) for q in BANK['questions']),10)
    def test_new_user_gets_single_welcome_without_photo_or_admin_gate(self):
        self.api.out.clear();self.app.handle('99','/start')
        self.assertEqual(len(self.api.out),1);self.assertIn('Добро пожаловать',self.api.out[0][1])
        self.assertFalse(self.api.photos);self.assertEqual(self.s.user('99')['status'],'approved')
        self.assertNotIn('администратор',self.api.out[0][1].lower())
    def test_welcome_includes_personal_app_launch_button(self):
        self.api.launch_url=lambda uid:'https://example.org/app/#launch=test-'+uid
        self.app.handle('99','/start');self.app.handle('99','primary:transport')
        self.assertEqual(self.api.out[-1][2][0][0],('Открыть портал обучения',{'url':'https://example.org/app/#launch=test-99'}))
    def test_missing_max_identity_does_not_fall_back_to_browser_link(self):
        from trainer.adapters import APIError
        self.api.launch_url=lambda uid:'https://example.org/app/#launch=private'
        def unavailable(uid):raise APIError('Временный сбой API')
        self.api.application_button=unavailable
        self.app.handle('99','/start');self.app.handle('99','primary:transport')
        self.assertEqual(self.api.out[-1][2][0][0],('Открыть портал обучения','open-app'))
        self.assertIn('Добро пожаловать',self.api.out[-1][1])
    def test_all_departments_open_at_any_hour_without_approval(self):
        for hour in (0,6,8,23):
            self.now=self.now.replace(hour=hour)
            for n,dep in enumerate(BANK['departments'],20):
                uid=str(n);Profile(self.s).save(uid,'Петров Пётр Петрович','Инженер');self.app.handle(uid,'/start');self.app.handle(uid,'dept:'+dep);self.app.handle(uid,'lesson')
                self.assertEqual(self.app.session(uid)['status'],'active')
    def test_continuous_batches_no_daily_limit_and_persistence(self):
        for _ in range(2):
            self.app.handle('1','lesson')
            for _ in range(5):self.answer()
        self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM answers').fetchone()[0],10)
        self.s.close();self.s=Store(self.path);self.s.seed(BANK)
        self.app=Learning(self.s,self.api);self.app.handle('1','lesson')
        qids=json.loads(self.app.session('1')['qids'])
        done={r[0] for r in self.s.db.execute('SELECT qid FROM answers')}
        self.assertFalse(done.intersection(qids))
    def test_wrong_answer_hint_duplicate_and_retry_score(self):
        self.app.handle('1','lesson');self.answer(False)
        self.assertEqual(self.app.session('1')['attempt'],1)
        self.assertIn('Подсказка',self.api.out[-1][1]);self.answer(True)
        self.assertEqual(self.s.db.execute('SELECT score FROM answers').fetchone()[0],1)
    def test_duplicate_callback_and_cross_user_cannot_change_score(self):
        self.app.handle('1','lesson');s=self.app.session('1');q=self.s.question(json.loads(s['qids'])[0]);pos=json.loads(s['orders'])[0].index(q['correct'])
        callback=f'answer:{s["token"]}:0:{pos}'
        self.app.handle('2',callback);self.app.handle('1',callback);self.app.handle('1',callback)
        self.assertEqual(self.app.session('1')['idx'],1)
        self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM answers').fetchone()[0],1)
    def test_topic_cannot_cross_departments_and_plan_matches_progress(self):
        with self.assertRaises(StudyError):self.app.study.start('1','energy-01')
        l=self.app.study.start('1','transport-02')
        for qid in json.loads(self.app.session('1')['qids']):self.assertEqual(self.s.question(qid)['topic'],'transport-02')
        self.answer();p=self.app.study.summary('1');self.assertEqual(p['done'],1)
    def test_old_schedule_and_pending_setting_are_ignored(self):
        self.s.set('start','07:00');self.s.set('end','08:00');self.s.set('open_join',False)
        Profile(self.s).save('82','Сидоров Иван','Механик');self.app.handle('82','/start');self.app.handle('82','dept:quality');self.app.handle('82','lesson')
        self.assertIsNotNone(self.app.session('82'));self.assertFalse(self.api.photos)
    def test_no_notifications_or_admin_menu(self):
        self.api.out.clear();self.app.tick();self.assertFalse(self.api.out)
        self.app.handle('1','/admin');self.assertIn('только назначенному администратору',self.api.out[-1][1])
    def test_source_diagram_is_sent_only_for_the_question_that_uses_it(self):
        self.app.study.start('1','transport-02')
        s=self.app.session('1');ids=json.loads(s['qids'])
        index=ids.index('source-2026-12')
        with self.s.db:self.s.db.execute('UPDATE practice_sessions SET idx=?,cursor=? WHERE uid=?',(index,index,'1'))
        self.app.handle('1','lesson')
        self.assertEqual(len(self.api.photos),1)
        self.assertTrue(Path(self.api.photos[0][1]).is_file())
    def test_seed_updates_legacy_data_without_losing_answers(self):
        self.app.handle('1','lesson');self.answer();before=self.s.db.execute('SELECT * FROM answers').fetchall()
        self.s.seed(BANK);self.assertEqual([tuple(r) for r in before],[tuple(r) for r in self.s.db.execute('SELECT * FROM answers')])
        self.assertTrue(all(not self.s.question(q['id'])['image'] for q in BANK['questions'] if not q['image']))

class AdapterTests(unittest.TestCase):
    def test_max_app_launch_is_native_and_username_is_cached(self):
        api=API('max','test');calls=[]
        def request(method,endpoint,params=None,payload=None):
            calls.append((method,endpoint,payload))
            return {'username':'training_bot','is_bot':True} if endpoint=='me' else {}
        api.call=request
        api.send('5','Welcome',[[('Открыть обучение',api.application_button('5'))]])
        button=calls[-1][2]['attachments'][0]['payload']['buttons'][0][0]
        self.assertEqual(button,{'type':'open_app','text':'Открыть обучение','web_app':'training_bot'})
        self.assertNotIn('url',button)
        self.assertEqual(api.application_button('6'),{'type':'open_app','web_app':'training_bot'})
        self.assertEqual(sum(endpoint=='me' for _,endpoint,_ in calls),1)
    def test_telegram_app_keeps_webapp_url(self):
        api=API('telegram','test');api.launch_url=lambda uid:'https://example.org/app/#launch='+uid
        self.assertEqual(api.application_button('5'),{'url':'https://example.org/app/#launch=5'})
    def test_native_command_menu_has_start_and_only_learning_actions(self):
        from trainer.menu import configure_menu
        for platform,endpoint,field in [('max','me/commands','name'),('telegram','setMyCommands','command')]:
            api=API(platform,'test');calls=[]
            api.call=lambda *a,**k:calls.append((a,k)) or {}
            configure_menu(api)
            self.assertEqual(calls[0][0][1],endpoint)
            commands=calls[0][1]['payload']['commands']
            self.assertEqual(commands[0][field],'start')
            self.assertIn('admin',[c[field] for c in commands])
    def test_private_only_and_callback(self):
        self.assertIsNone(normalize('telegram',{'message':{'chat':{'type':'group'}}}))
        e={'callback_query':{'id':'c','from':{'id':1},'message':{'chat':{'type':'private'}},'data':'home'}}
        self.assertEqual(normalize('telegram',e),('1','home','c'))
    def test_max_start_event_becomes_welcome_command(self):
        self.assertEqual(normalize('max',{'update_type':'bot_started','user':{'user_id':5}}),('5','/start',None))
    def test_platform_specific_app_buttons(self):
        for platform in ('max','telegram'):
            api=API(platform,'test');calls=[];api.call=lambda *a,**k:calls.append((a,k))
            api.send('5','Welcome',[[('Open',{'url':'https://example.org/app/'})]])
            payload=calls[0][1].get('payload') or calls[0][0][3]
            if platform=='max':self.assertEqual(payload['attachments'][0]['payload']['buttons'][0][0]['type'],'link')
            else:self.assertEqual(payload['reply_markup']['inline_keyboard'][0][0]['web_app']['url'],'https://example.org/app/')
