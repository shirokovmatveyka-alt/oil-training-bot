import json
import os
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from trainer.catalog import ROOT,fingerprint,load_seed,validate
from trainer.repository import Store,password_hash
from trainer.learning import Learning,TZ
from trainer.media import MediaAPI
from trainer.adapters import normalize,APIError
from trainer.replenish import import_questions,run_once

BANK=load_seed()
class FakeAPI:
    def __init__(self): self.out=[];self.photos=[]
    def send(self,uid,text,rows=None): self.out.append((uid,text,rows))
    def photo(self,uid,path,caption):
        assert Path(path).is_file()
        self.photos.append((uid,path,caption))

class SystemTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite3'
        self.envpatch=patch.dict(os.environ,{'DATA_DIR':self.tmp.name+'/data'});self.envpatch.start()
        self.s=Store(self.path);self.s.seed(BANK);self.api=FakeAPI()
        self.now=datetime(2026,11,29,7,15,tzinfo=TZ)
        self.app=Learning(self.s,self.api,{'1'},lambda:self.now)
        self.app.handle('1','/start');self.app.handle('1','dept:transport')
    def tearDown(self): self.s.close();self.envpatch.stop();self.tmp.cleanup()
    def login(self): self.app.handle('1','adm:home');self.app.handle('1','0000')
    def answer(self,good=True,uid='1',variant=1):
        s=self.app.session(uid);qids=json.loads(s['qids']);q=self.s.question(qids[s['idx']]);order=json.loads(s['orders'])[s['idx']]
        answer=q['correct'] if good else next(i for i in range(4) if i!=q['correct'] and i==[j for j in range(4) if j!=q['correct']][variant-1])
        self.app.handle(uid,f'answer:{s["token"]}:{s["idx"]}:{order.index(answer)}')
    def test_bank_exact_count_and_global_stem_uniqueness(self):
        self.assertEqual(len(BANK['questions']),400)
        self.assertEqual(len({fingerprint(q['text']) for q in BANK['questions']}),400)
        for code in BANK['departments']:
            self.assertEqual(sum(q['department']==code for q in BANK['questions']),40)
        for q in BANK['questions']: validate(q,BANK['departments'],BANK['topics'])
    def test_all_images_are_readable_and_distinct(self):
        from PIL import Image
        hashes=set()
        import hashlib
        for q in BANK['questions']:
            p=ROOT/q['image'];hashes.add(hashlib.sha256(p.read_bytes()).hexdigest())
            with Image.open(p) as im:
                self.assertEqual(im.size,(1200,840));im.verify()
        self.assertEqual(len(hashes),400)
    def test_no_repetition_across_days_and_restart(self):
        for day in range(8):
            self.now=datetime(2026,11,29,7,15,tzinfo=TZ)+timedelta(days=day)
            self.app.handle('1','lesson')
            for i in range(5): self.answer()
            self.assertEqual(self.app.session('1')['status'],'done')
        self.assertEqual(self.s.db.execute("SELECT COUNT(*) FROM answers WHERE uid='1'").fetchone()[0],40)
        self.s.close();self.s=Store(self.path);self.s.seed(BANK)
        self.app=Learning(self.s,self.api,{'1'},lambda:self.now)
        self.now+=timedelta(days=1);self.app.handle('1','lesson')
        self.assertIsNone(self.app.session('1'))
        self.assertIn('Все опубликованные',self.api.out[-1][1])
    def test_hints_second_attempt_and_duplicate_buttons(self):
        self.app.handle('1','lesson');self.answer(False)
        self.assertEqual(self.app.session('1')['attempt'],1)
        self.answer(False)
        self.assertEqual(self.app.session('1')['idx'],0)
        self.answer(True)
        self.assertEqual(self.s.db.execute("SELECT score FROM answers WHERE uid='1'").fetchone()[0],1)
        self.answer(False,variant=1);self.answer(False,variant=2)
        self.assertEqual(self.s.db.execute("SELECT score FROM answers WHERE uid='1' ORDER BY qid DESC").fetchone()[0],0)
    def test_boundary_and_missed_unanswered_resume(self):
        self.now=self.now.replace(hour=6,minute=59);self.app.handle('1','lesson');self.assertIsNone(self.app.session('1'))
        self.now=self.now.replace(hour=7,minute=0);self.app.handle('1','lesson');self.answer()
        self.now=self.now.replace(hour=8,minute=0);self.answer();self.app.tick()
        self.assertEqual(self.app.session('1')['status'],'missed')
        self.now+=timedelta(days=1);self.now=self.now.replace(hour=7)
        self.app.handle('1','lesson');self.assertNotIn('transport-01-01',json.loads(self.app.session('1')['qids']))
    def test_access_and_password_do_not_grant_admin(self):
        self.app.handle('2','/start');self.app.handle('2','dept:energy');self.app.handle('2','lesson')
        self.assertIsNone(self.app.session('2'))
        self.app.handle('2','adm:home');self.app.handle('2','0000')
        self.assertFalse(self.app.admin.authenticated('2'))
        self.assertEqual(self.s.user('2')['status'],'pending')
        self.login();self.app.handle('1','adm:approve:2');self.app.handle('2','lesson')
        self.assertIsNotNone(self.app.session('2'))
    def test_lockout_persists_and_expires(self):
        self.app.handle('1','adm:home')
        for _ in range(5): self.app.handle('1','1111')
        self.app.handle('1','0000');self.assertFalse(self.app.admin.authenticated('1'))
        self.s.close();self.s=Store(self.path);self.app=Learning(self.s,self.api,{'1'},lambda:self.now)
        self.app.handle('1','0000');self.assertFalse(self.app.admin.authenticated('1'))
        self.now+=timedelta(minutes=16);self.app.handle('1','0000')
        self.assertTrue(self.app.admin.authenticated('1'))
    def test_password_change_requires_confirmation_invalidates_sessions(self):
        self.login();self.app.handle('1','adm:password');self.app.handle('1','6789')
        self.assertNotIn('6789',self.s.get('password'))
        self.app.handle('1','mistake');self.assertTrue(self.app.admin.authenticated('1'))
        self.app.handle('1','6789');self.assertFalse(self.app.admin.authenticated('1'))
        self.assertFalse(any('6789' in str(tuple(r)) for r in self.s.db.execute('SELECT * FROM audit')))
        self.app.handle('1','adm:home');self.app.handle('1','0000');self.assertFalse(self.app.admin.authenticated('1'))
        self.app.handle('1','6789');self.assertTrue(self.app.admin.authenticated('1'))
    def test_admin_settings_persist_and_existing_session_unchanged(self):
        self.app.handle('1','lesson');self.login();self.app.handle('1','adm:count');self.app.handle('1','3')
        self.assertEqual(self.s.get('daily_count'),3)
        self.assertEqual(len(json.loads(self.app.session('1')['qids'])),5)
        self.app.handle('1','adm:schedule');self.app.handle('1','24:00 08:00');self.assertEqual(self.s.get('start'),'07:00')
        self.app.handle('1','09:00 10:00');self.assertEqual(self.s.get('start'),'09:00')
        self.app.handle('1','adm:toggle:notifications');self.assertFalse(self.s.get('notifications'))
    def test_department_disable_rename_and_access_edit(self):
        self.login();self.app.handle('1','adm:dep:energy');self.assertNotIn('energy',self.s.departments(True))
        self.app.handle('1','adm:rename');self.app.handle('1','energy|Служба энергетики')
        self.assertEqual(self.s.departments()['energy']['name'],'Служба энергетики')
        self.app.handle('1','adm:user_edit');self.app.handle('1','+99');self.assertEqual(self.s.user('99')['status'],'approved')
        self.app.handle('1','adm:user_edit');self.app.handle('1','-99');self.assertEqual(self.s.user('99')['status'],'rejected')
    def test_all_departments_learning_and_report(self):
        self.s.set('open_join',True)
        for idx,code in enumerate(BANK['departments'],10):
            uid=str(idx);self.app.handle(uid,'/start');self.app.handle(uid,'dept:'+code);self.app.handle(uid,'lesson')
            for _ in range(5): self.answer(uid=uid)
            self.assertEqual(self.app.session(uid)['status'],'done')
        self.login();self.app.handle('1','adm:report')
        self.assertIn('СВОДКА',self.api.out[-1][1]);self.assertIn('Сметный',self.api.out[-1][1])
    def test_stale_forged_and_cross_user_callbacks(self):
        self.app.handle('1','lesson');s=self.app.session('1');q=self.s.question(json.loads(s['qids'])[0]);pos=json.loads(s['orders'])[0].index(q['correct'])
        old=f'answer:{s["token"]}:0:{pos}'
        self.app.handle('1','answer:bad:0:0');self.assertEqual(self.app.session('1')['idx'],0)
        self.app.handle('1',old);self.app.handle('1',old);self.assertEqual(self.app.session('1')['idx'],1)
    def test_notifications_not_repeated(self):
        self.app.tick();self.api.out.clear();self.app.tick();self.assertFalse(self.api.out)
        self.now+=timedelta(days=1);self.s.set('notifications',False);self.app.tick();self.assertFalse(self.api.out)
    def test_draft_review_dedup_and_invalid_path(self):
        q=dict(BANK['questions'][0]);q['id']='test-import-unique'
        self.assertEqual(import_questions(self.s,[q])['duplicates'],1)
        q['text']='Как связать результаты нескольких обследований с изменением конкретного сегмента трассы на карте?'
        q['hint']='Обратите внимание на идентификацию сегмента.'
        q['explanation']='Пространственные идентификаторы позволяют сопоставлять обследования одного сегмента.'
        path=ROOT/'assets/test-import-unique.png'
        try:
            self.assertEqual(import_questions(self.s,[q])['added'],1)
            self.assertEqual(self.s.db.execute('SELECT status FROM questions WHERE id=?',(q['id'],)).fetchone()[0],'draft')
            self.login();self.app.handle('1','adm:draft');self.app.handle('1','adm:publish:'+q['id'])
            self.assertEqual(self.s.db.execute('SELECT status FROM questions WHERE id=?',(q['id'],)).fetchone()[0],'published')
            q['id']='../../escape';self.assertEqual(import_questions(self.s,[q])['rejected'],1)
        finally:
            path.unlink(missing_ok=True)
    def test_missing_sources_report_honestly(self):
        with patch.dict('os.environ',{'QUESTION_FEED_URL':'','CONTENT_API_KEY':'','CONTENT_MODEL':''}):
            run_once(self.path)
        self.assertIn('Источники не подключены',self.s.get('last_sync')['summary'])
    def test_feed_auto_publish(self):
        self.s.set('auto_publish',True)
        q=dict(BANK['questions'][0]);q.update(id='test-feed-new',text='Какой подход связывает координаты сегмента и историю всех его обследований в едином реестре?')
        path=ROOT/'assets/test-feed-new.png'
        try:
            with patch.dict('os.environ',{'QUESTION_FEED_URL':'https://example.org/questions.json','CONTENT_API_KEY':'','CONTENT_MODEL':''}):
                run_once(self.path,lambda url:{'questions':[q]})
            self.assertEqual(self.s.get('last_sync')['added'],1)
            self.assertEqual(self.s.db.execute('SELECT status FROM questions WHERE id=?',(q['id'],)).fetchone()[0],'published')
        finally:
            path.unlink(missing_ok=True)


    def test_generator_creates_reviewable_draft(self):
        q=dict(BANK['questions'][0]);q.update(id='test-ai-001',text='Почему расчёт режима участка нужно пересматривать после документированного изменения его конфигурации?')
        path=ROOT/'assets/test-ai-001.png'
        def requester(url,payload=None,key=None):
            self.assertEqual(key,'unit-test-key')
            self.assertIn('author_material',payload['messages'][1]['content'])
            return {'choices':[{'message':{'content':json.dumps({'questions':[q]})}}]}
        try:
            with patch.dict('os.environ',{'QUESTION_FEED_URL':'','CONTENT_API_KEY':'unit-test-key','CONTENT_MODEL':'test-model'}):
                run_once(self.path,requester)
            self.assertEqual(self.s.get('last_sync')['added'],1)
            imported=self.s.question('test-ai-001')
            self.assertIn('требуется содержательная проверка',imported['source'])
            self.assertNotIn('unit-test-key',str(self.s.get('last_sync')))
        finally: path.unlink(missing_ok=True)
    def test_session_expiry_protects_setting_change(self):
        self.login();self.now+=timedelta(minutes=21)
        self.app.handle('1','adm:toggle:open_join')
        self.assertFalse(self.s.get('open_join'))
        self.assertFalse(self.app.admin.authenticated('1'))
    def test_normalized_duplicate_and_bad_topic(self):
        q=dict(BANK['questions'][0]);q['id']='test-duplicate';q['text']=q['text'].upper()+' !!!'
        self.assertEqual(import_questions(self.s,[q])['duplicates'],1)
        q.update(id='test-wrong-topic',text='Как проверить структуру входной карточки перед её добавлением в учебный банк?',topic='nonexistent')
        self.assertEqual(import_questions(self.s,[q])['rejected'],1)
    def test_source_rejects_non_https_and_private_destination(self):
        from trainer.replenish import request_json
        with self.assertRaises(ValueError): request_json('http://example.org/questions.json')
        with patch('trainer.replenish.socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError): request_json('https://example.org/questions.json')

class AdapterTests(unittest.TestCase):
    def test_private_only_and_callback(self):
        self.assertIsNone(normalize('telegram',{'message':{'chat':{'type':'group'}}}))
        e={'callback_query':{'id':'c','from':{'id':1},'message':{'chat':{'type':'private'}},'data':'home'}}
        self.assertEqual(normalize('telegram',e),('1','home','c'))
        self.assertIsNone(normalize('max',{'update_type':'message_created','message':{'recipient':{'chat_type':'chat'}}}))
    def test_telegram_photo_upload(self):
        api=MediaAPI('telegram','test-only');calls=[]
        api.multipart=lambda *args,**kwargs:calls.append((args,kwargs)) or {'ok':True}
        api.photo('1',ROOT/'assets/energy-01-01.png','caption')
        self.assertEqual(calls[0][0][1]['chat_id'],'1');self.assertEqual(calls[0][0][2],'photo')
    def test_max_upload_shape(self):
        api=MediaAPI('max','test-only');calls=[]
        def call(method,endpoint,params=None,payload=None):
            calls.append((method,endpoint,params,payload))
            return {'url':'https://upload.max.ru/photo'} if endpoint=='uploads' else {}
        api.call=call;api.multipart=lambda *a,**k:{'photos':{'x':{'token':'test-image'}}}
        with patch('trainer.media.time.sleep'):
            api.photo('1',ROOT/'assets/quality-01-01.png','caption')
        self.assertEqual(calls[0][2],{'type':'image'})
        self.assertIn('photos',calls[-1][3]['attachments'][0]['payload'])

if __name__=='__main__': unittest.main()
