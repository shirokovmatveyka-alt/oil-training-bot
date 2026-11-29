import os
import json
import re
import selectors
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from datetime import datetime
from trainer.catalog import ROOT,load_seed
from trainer.learning import Learning,TZ
from trainer.repository import Store
from trainer.profile import Profile
from trainer.runtime import ConfigError,resolve
from test_system import FakeAPI

class RuntimeTests(unittest.TestCase):
    def test_max_without_platform_or_admins(self):
        c=resolve({'BOT_TOKEN':'example-max-token'})
        self.assertEqual((c.platform,c.mode),('max','webhook'))
        self.assertEqual(c.admins,frozenset())
        self.assertNotIn(c.token,repr(c))
    def test_max_token_aliases(self):
        for name in ('BOT_TOKEN','MAX_BOT_TOKEN','MAX_TOKEN','TOKEN'):
            c=resolve({name:'only-test-token','TEMPLATE':'max'})
            self.assertEqual(c.token_variable,name)
            self.assertEqual(c.token,'only-test-token')
    def test_owner_id_is_not_hosting_username(self):
        c=resolve({'MAX_TOKEN':'example-max-token','USER_ID':'hosting-owner','ADMIN_IDS':'bot_123,0,bad'})
        self.assertFalse(c.admins)
    def test_admin_list_and_quoted_settings(self):
        c=resolve({'PLATFORM':' "Max" ','BOT_TOKEN':" 'example-max-token' ",'ADMIN_IDS':' "123, 456;789" '})
        self.assertEqual(c.platform,'max');self.assertEqual(c.admins,frozenset({'123','456','789'}))
    def test_existing_telegram_is_preserved(self):
        for env in ({'PLATFORM':'Telegram','BOT_TOKEN':'123:test'},{'TEMPLATE':'telegram','TOKEN':'123:test'},{'BOT_TOKEN':'123:test'}):
            c=resolve(env);self.assertEqual((c.platform,c.mode),('telegram','polling'))
    def test_missing_token_has_specific_error_without_value(self):
        with self.assertRaisesRegex(ConfigError,'Не найден токен'):
            resolve({'PLATFORM':'max'})
    def test_conflict_uses_primary_without_logging_tokens(self):
        c=resolve({'TEMPLATE':'max','BOT_TOKEN':'primary-test-token','MAX_TOKEN':'different-test-token'})
        self.assertEqual(c.token,'primary-test-token')
        self.assertNotIn('primary-test-token',str(c.notices));self.assertNotIn('different-test-token',str(c.notices))
    def test_new_visitor_can_learn_without_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.sqlite3');store.seed(load_seed());api=FakeAPI()
            try:
                app=Learning(store,api,set())
                Profile(store).save('5','Иванов Иван','Инженер')
                app.handle('5','/start');app.handle('5','dept:energy');app.handle('5','lesson')
                self.assertEqual(store.user('5')['status'],'approved')
                self.assertIsNotNone(app.session('5'))
                self.assertFalse(api.photos)
            finally:store.close()
    def test_real_application_boots_with_only_host_max_token(self):
        # No external API requests: registration is disabled explicitly.
        with tempfile.TemporaryDirectory() as folder:
            env=os.environ.copy()
            for name in ('PLATFORM','TEMPLATE','BOT_TOKEN','MAX_BOT_TOKEN','MAX_TOKEN','TOKEN','ADMIN_IDS','ADMIN_ID','MAX_ADMIN_IDS','MODE','DOMAIN','WEBHOOK_SECRET','WEBHOOK_URL','CA_FILE','QUESTION_FEED_URL','CONTENT_API_KEY','CONTENT_MODEL'):
                env.pop(name,None)
            env.update(MAX_TOKEN='offline-test-token',DATA_DIR=folder,PORT='0',AUTO_REGISTER_WEBHOOK='0',LIBRARY_SYNC='0',PYTHONUNBUFFERED='1')
            process=subprocess.Popen([sys.executable,'app.py'],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            output=[];selector=selectors.DefaultSelector();selector.register(process.stdout,selectors.EVENT_READ)
            try:
                deadline=time.monotonic()+10;started=False
                while time.monotonic()<deadline:
                    if process.poll() is not None: break
                    if selector.select(timeout=0.25):
                        line=process.stdout.readline();output.append(line)
                        if 'Webhook HTTP запущен' in line:
                            started=True;break
                self.assertTrue(started,''.join(output))
                self.assertIsNone(process.poll())
                self.assertTrue((Path(folder)/'max-v2.sqlite3').is_file())
                self.assertTrue((Path(folder)/'max-webhook.key').is_file())
                self.assertNotIn('Настройте PLATFORM, BOT_TOKEN, ADMIN_IDS',''.join(output))
            finally:
                selector.close();process.terminate()
                try: tail=process.communicate(timeout=8)[0]
                except subprocess.TimeoutExpired:
                    process.kill();tail=process.communicate()[0]
                self.assertNotIn('offline-test-token',''.join(output)+tail)

if __name__=='__main__': unittest.main()
