import json,unittest
import test_miniapp
from trainer.identity import save_identity
from trainer.profile import Profile
from trainer.study import Study

class LiveLeaderboardTests(unittest.TestCase):
 setUp=test_miniapp.MiniAppTests.setUp
 tearDown=test_miniapp.MiniAppTests.tearDown
 request=test_miniapp.MiniAppTests.request
 login=test_miniapp.MiniAppTests.login
 def board(self,viewer):
  code,data,_=self.request('/api/leaderboard',{}, {'Cookie':viewer});self.assertEqual(code,200);return data
 def test_existing_viewer_sees_new_registration_then_completed_profile_and_points(self):
  self.login('5');viewer=self.cookie
  initial=self.board(viewer);self.assertEqual(initial['total'],1)
  self.login('6')
  save_identity(self.store,'6',{'id':6,'first_name':'Новый','last_name':'Участник','username':'private_nick'},'max')
  joined=self.board(viewer);self.assertEqual(joined['total'],2);self.assertEqual(joined['refresh_after'],10)
  newcomer=next(r for r in joined['items'] if r['full_name']=='Новый Участник')
  self.assertFalse(newcomer['profile_complete']);self.assertEqual(newcomer['points'],0)
  slug=newcomer['slug'];self.assertGreaterEqual(joined['updated_at'],initial['updated_at'])
  self.assertEqual(self.request('/api/primary-department',{'department':'energy'})[0],200)
  self.assertEqual(self.request('/api/profile',{'full_name':'Новый Участник Тестович','position':'Инженер'})[0],200)
  qid=self.store.db.execute("SELECT id FROM questions WHERE department='energy' LIMIT 1").fetchone()[0]
  with self.store.db:self.store.db.execute('INSERT INTO rating_scores VALUES(?,?,10)',('6',qid))
  updated=self.board(viewer);person=next(r for r in updated['items'] if r['slug']==slug)
  self.assertTrue(person['profile_complete']);self.assertEqual(person['full_name'],'Новый Участник Тестович')
  self.assertEqual(person['department'],'energy');self.assertEqual(person['points'],10);self.assertEqual(person['rank'],1)
  self.assertNotIn('private_nick',json.dumps(updated))
  code,profile,_=self.request('/api/leaderboard/profile',{'slug':slug},{'Cookie':viewer});self.assertEqual(code,200);self.assertEqual(profile['points'],10)
 def test_names_fallback_without_public_contacts_and_pagination_lists_every_registered_person(self):
  self.login('5');viewer=self.cookie
  for i in range(30):Study(self.store).ensure(str(100+i))
  with self.store.db:self.store.db.execute("INSERT INTO messenger_profiles(uid,platform,first_name,phone) VALUES('100','max','Тестовый','+79000000000')")
  first=self.board(viewer);self.assertEqual(first['total'],31);self.assertEqual(len(first['items']),20)
  code,last,_=self.request('/api/leaderboard',{'offset':20},{'Cookie':viewer});self.assertEqual(code,200)
  self.assertEqual(len({p['slug'] for p in first['items']+last['items']}),31)
  self.assertTrue(all(not p['profile_complete'] for p in first['items']+last['items']))
  self.assertNotIn('+79000000000',json.dumps([first,last]));self.assertTrue(all('uid' not in p for p in first['items']+last['items']))
