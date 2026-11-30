"""Authenticated public standings: learning data only, no MAX IDs or contacts."""
import time
import secrets
from .monthly import grade
from .study import StudyError

class Leaderboard:
    def __init__(self,store):self.s=store
    def rows(self,viewer):
        users=self.s.db.execute("""SELECT u.uid,p.full_name,p.position,COALESCE(p.primary_department,u.department) AS department,m.first_name,m.last_name
            FROM users u LEFT JOIN user_profiles p ON p.uid=u.uid LEFT JOIN messenger_profiles m ON m.uid=u.uid""").fetchall()
        practice={r[0]:r[1] for r in self.s.db.execute('SELECT uid,SUM(points) FROM rating_scores GROUP BY uid')}
        answered={r[0]:(r[1],r[2]) for r in self.s.db.execute('SELECT uid,COUNT(*),SUM(score=2) FROM answers GROUP BY uid')}
        best={};passed={};perfect=set()
        for row in self.s.db.execute("SELECT * FROM exams WHERE status!='active' AND origin!='legacy_unattempted'"):
            score=grade(row);key=(row['uid'],row['department']);best[key]=max(best.get(key,0),score*5)
            if score>=7:passed.setdefault(row['uid'],set()).add(row['assignment_id'] or row['id'])
            if score==10:perfect.add(row['uid'])
        exam={}
        for (uid,dep),points in best.items():exam[uid]=exam.get(uid,0)+points
        profiles={r[0]:r[1] for r in self.s.db.execute('SELECT uid,slug FROM public_profiles')}
        items=[];deps=self.s.departments()
        with self.s.db:
            for user in users:
                uid=user['uid'];slug=profiles.get(uid)
                if not slug:
                    slug=secrets.token_hex(16)
                    self.s.db.execute('INSERT OR IGNORE INTO public_profiles SELECT ?,? WHERE EXISTS(SELECT 1 FROM users WHERE uid=?)',(uid,slug,uid))
                    saved=self.s.db.execute('SELECT slug FROM public_profiles WHERE uid=?',(uid,)).fetchone()
                    if not saved:continue
                    slug=saved[0]
                count,first=answered.get(uid,(0,0));achievements=[]
                for threshold,title in [(1,'Первый шаг'),(10,'10 заданий'),(50,'50 заданий'),(100,'100 заданий')]:
                    if count>=threshold:achievements.append({'id':'tasks-'+str(threshold),'title':title,'description':'Разобрано первое задание' if threshold==1 else f'Разобрано не менее {threshold} заданий'})
                if first>=10:achievements.append({'id':'first-10','title':'Точный ответ','description':'10 верных ответов с первого раза'})
                if passed.get(uid):achievements.append({'id':'exam-pass','title':'Экзамен сдан','description':'Получен хотя бы один зачёт'})
                if uid in perfect:achievements.append({'id':'exam-perfect','title':'10 из 10','description':'Отличный результат экзамена'})
                name=user['full_name'] or ' '.join(v for v in (user['first_name'],user['last_name']) if v) or 'Новый участник'
                items.append({'slug':slug,'full_name':name,'position':user['position'] or 'Должность не указана',
                    'profile_complete':bool(user['full_name'] and user['position']),
                    'department':user['department'],'department_name':deps.get(user['department'],{}).get('name','Отдел не выбран'),
                    'practice_points':practice.get(uid,0),'exam_points':exam.get(uid,0),'points':practice.get(uid,0)+exam.get(uid,0),
                    'answered':count,'first_try':first,'exams_passed':len(passed.get(uid,set())),'achievements':achievements,'is_me':uid==viewer})
        items.sort(key=lambda u:(-u['points'],u['full_name'].casefold(),u['slug']))
        last=None;rank=0
        for index,item in enumerate(items,1):
            if item['points']!=last:rank=index;last=item['points']
            item['rank']=rank
        return items
    def standings(self,viewer,offset=0):
        if type(offset) is not int or offset<0:raise StudyError('Неверная страница рейтинга')
        items=self.rows(viewer)
        return {'items':items[offset:offset+20],'total':len(items),'offset':offset,'me':next((r for r in items if r['is_me']),None),
            'updated_at':time.time(),'refresh_after':10,
            'rules':'Лучшие баллы заданий и экзаменов. При одинаковых баллах участники делят место. В ТОП входят все зарегистрированные участники.'}
    def profile(self,viewer,slug):
        if not isinstance(slug,str) or len(slug)!=32:raise StudyError('Профиль не найден')
        item=next((r for r in self.rows(viewer) if r['slug']==slug),None)
        if not item:raise StudyError('Профиль не найден')
        return item
