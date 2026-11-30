import http.client
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from app import dispatch
from trainer.catalog import load_seed
from trainer.learning import Learning,TZ
from trainer.repository import Store
from trainer.profile import Profile
from trainer.webhook import Inbox,MAX_BODY,persistent_secret,register,start_server,webhook_url
from test_system import FakeAPI

class DemoAPI(FakeAPI):
    def ack(self,cid): pass
    def remove_secret_message(self,event): pass

def message(mid='m1',text='/start'):
    return {'update_type':'message_created','timestamp':1795900000,
            'message':{'sender':{'user_id':5},'recipient':{'chat_type':'dialog'},'body':{'mid':mid,'text':text}}}

def callback(cid,payload):
    return {'update_type':'message_callback','message':{'recipient':{'chat_type':'dialog'}},
            'callback':{'callback_id':cid,'user':{'user_id':5},'payload':payload}}

class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db.sqlite3'
        self.env=patch.dict(os.environ,{'DATA_DIR':self.tmp.name});self.env.start()
        self.store=Store(self.path);self.store.seed(load_seed());Profile(self.store).save('5','Иванов Иван','Инженер');self.api=DemoAPI()
        self.app=Learning(self.store,self.api,{'5'},lambda:datetime(2026,11,29,7,10,tzinfo=TZ))
        self.secret='s'*64;self.inbox=Inbox(self.path,self.secret)
        self.server=start_server(self.inbox,self.secret,port=0,host='127.0.0.1')
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.store.close();self.env.stop();self.tmp.cleanup()
    def request(self,method='POST',path='/webhook',event=None,secret=True,raw=None,extra=None):
        body=raw if raw is not None else json.dumps(event or message()).encode()
        headers={'Content-Type':'application/json'}
        if secret: headers['X-Max-Bot-Api-Secret']=self.secret
        headers.update(extra or {})
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_address[1],timeout=3)
        conn.request(method,path,body=body if method=='POST' else None,headers=headers)
        response=conn.getresponse();status=response.status;data=response.read();conn.close()
        return status,data
    def process(self):
        uid,event=self.inbox.take();dispatch(self.app,self.api,event,'max');self.inbox.finish(uid)
    def test_health_and_routes(self):
        self.assertEqual(self.request('GET','/health')[0],200)
        self.assertEqual(self.request('HEAD','/webhook')[0],200)
        self.assertEqual(self.request('GET','/not-a-route')[0],404)
        self.assertEqual(self.request(path='/bad')[0],404)
    def test_secret_checked_before_storage(self):
        self.assertEqual(self.request(secret=False)[0],403)
        self.assertEqual(self.request(extra={'X-Max-Bot-Api-Secret':'bad'})[0],403)
        self.assertIsNone(self.inbox.take())
    def test_bad_body_and_size(self):
        self.assertEqual(self.request(raw=b'not-json')[0],400)
        self.assertEqual(self.request(raw=b'[]')[0],400)
        self.assertEqual(self.request(raw=b'',extra={'Content-Length':str(MAX_BODY+1)})[0],413)
        self.assertEqual(self.request(extra={'Content-Type':'text/plain'})[0],415)
        self.assertEqual(self.request(extra={'Transfer-Encoding':'chunked'})[0],400)
    def test_ack_precedes_processing_and_deduplicates(self):
        self.assertEqual(self.request()[0],200)
        self.assertEqual(self.api.out,[])
        self.assertEqual(self.request()[0],200)
        self.process()
        self.assertIsNone(self.inbox.take())
        self.assertIsNotNone(self.store.user('5'))
    def test_queue_survives_restart(self):
        self.request(event=message('restart'))
        reopened=Inbox(self.path,self.secret)
        row,event=reopened.take()
        self.assertEqual(event['message']['body']['mid'],'restart')
        reopened.finish(row)
    def test_password_payload_encrypted_then_removed(self):
        password='private-password-6789'
        self.request(event=message('private',password))
        raw=self.store.db.execute('SELECT payload FROM webhook_events').fetchone()[0]
        self.assertNotIn(password.encode(),raw)
        row,event=self.inbox.take();self.assertEqual(event['message']['body']['text'],password)
        self.inbox.finish(row)
        self.assertIsNone(self.store.db.execute('SELECT payload FROM webhook_events').fetchone()[0])
    def test_running_event_quarantined_after_crash(self):
        self.request();self.inbox.take()
        restarted=Inbox(self.path,self.secret)
        self.assertIsNone(restarted.take())
        row=self.store.db.execute('SELECT status,payload FROM webhook_events').fetchone()
        self.assertEqual(row[0],'failed');self.assertIsNone(row[1])
    def test_normalized_fallback_deduplicates(self):
        event={'update_type':'bot_started','timestamp':123456,'user':{'user_id':5}}
        self.request(event=event);self.request(event=event)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM webhook_events').fetchone()[0],1)
    def test_unknown_event_ignored(self):
        self.assertEqual(self.request(event={'update_type':'not_subscribed'})[0],200)
        self.assertIsNone(self.inbox.take())
    def test_native_start_immediately_sends_one_welcome_and_menu(self):
        self.request(event={'update_type':'bot_started','timestamp':1795950000,'user':{'user_id':5}})
        self.process()
        self.assertEqual(len(self.api.out),1)
        self.assertIn('Добро пожаловать',self.api.out[0][1])
        self.assertIn('primary:transport',str(self.api.out[0][2]));self.assertNotIn("('Задания',",str(self.api.out[0][2]))
        self.assertFalse(self.api.photos)
    def test_complete_learning_over_real_http(self):
        self.request(event=message());self.process()
        self.request(event=callback('department','dept:transport'));self.process()
        self.request(event=callback('lesson','lesson'));self.process()
        for i in range(5):
            s=self.app.session('5');q=self.store.question(json.loads(s['qids'])[s['idx']])
            pos=json.loads(s['orders'])[s['idx']].index(q['correct'])
            payload=f'answer:{s["token"]}:{s["idx"]}:{pos}'
            self.request(event=callback('answer-'+str(i),payload));self.process()
        self.assertEqual(self.app.session('5')['status'],'done')
        self.assertEqual(self.store.db.execute('SELECT SUM(score) FROM answers').fetchone()[0],10)
    def test_generated_secret_is_stable_and_private(self):
        a=persistent_secret(self.tmp.name);b=persistent_secret(self.tmp.name)
        self.assertEqual(a,b);self.assertEqual(len(a),64)
        self.assertEqual((Path(self.tmp.name)/'max-webhook.key').stat().st_mode&0o777,0o600)
        with self.assertRaises(ValueError): persistent_secret(self.tmp.name,'short')
    def test_subscription_verified(self):
        calls=[]
        class API:
            def call(self,method,endpoint,params=None,payload=None):
                calls.append((method,endpoint,payload))
                return {'subscriptions':[{'url':'https://example.org/webhook'}]} if method=='GET' else {}
        register(API(),'https://example.org/webhook',self.secret)
        self.assertEqual(calls[0][2]['secret'],self.secret)
        self.assertIn('message_callback',calls[0][2]['update_types'])
        for url in ('http://example.org/webhook','https://example.org:8443/webhook','https://example.org/elsewhere','https://example.org/webhook?token=bad'):
            with self.assertRaises(ValueError): webhook_url(url)

if __name__=='__main__': unittest.main()
