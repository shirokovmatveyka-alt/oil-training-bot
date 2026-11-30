"""MAX/Telegram signed launch authentication and the learning HTTP API."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from contextlib import ExitStack
from .user_locks import users as user_locks
from http.cookies import SimpleCookie
from urllib.parse import parse_qsl,urlsplit
from .catalog import ROOT
from .repository import Store
from .study import Study,StudyError
from .profile import Profile
from .exam import Exam
from .web_search import WebSearch
from .administration import Administration, AdminError
from .identity import save_identity, save_phone

class AuthError(ValueError): pass

def validate_init(data,token,platform,now=None):
    pairs=parse_qsl(data,keep_blank_values=True,max_num_fields=30)
    if len({k for k,v in pairs})!=len(pairs):raise AuthError('Повторяющиеся параметры входа')
    values=dict(pairs);given=values.pop('hash','')
    key=hmac.new(b'WebAppData',token.encode(),hashlib.sha256).digest()
    check='\n'.join(k+'='+v for k,v in sorted(values.items()))
    expected=hmac.new(key,check.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,given):raise AuthError('Не удалось подтвердить вход')
    stamp=int(values.get('auth_date','0'));now=time.time() if now is None else now
    if stamp<now-3600 or stamp>now+30:raise AuthError('Откройте приложение заново через бота')
    user=json.loads(values.get('user','{}'));uid=str(user.get('id',''))
    if not uid.isascii() or not uid.isdigit() or len(uid)>20:raise AuthError('Неизвестный профиль')
    return uid

class MiniApp:
    def __init__(self,path,library,token,secret,base_url,platform='max',secure=True,web_search=None,admins=()):
        self.path=path;self.library=library;self.token=token;self.secret=secret.encode()
        self.base_url=base_url.rstrip('/');self.platform=platform;self.secure=secure
        self.web_search=web_search or WebSearch(path)
        self.admins=set(admins)
        from .news import News
        from .adapters import API
        self.news=News(path,search=self.web_search,max_api=API('max',token) if platform=='max' else None)
    def describe(self,result,uid,store):
        result['is_admin']=uid in self.admins
        row=store.db.execute('SELECT phone FROM messenger_profiles WHERE uid=?',(uid,)).fetchone()
        result['phone']=row[0] if row else ''
        return result
    def launch_url(self,uid,entry=None):
        raw=json.dumps({'uid':uid,'exp':int(time.time())+900,'nonce':secrets.token_hex(16),'entry':entry},separators=(',',':')).encode()
        payload=base64.urlsafe_b64encode(raw).decode().rstrip('=')
        sig=hmac.new(self.secret,payload.encode(),hashlib.sha256).hexdigest()
        return self.base_url+'/app/#launch='+payload+'.'+sig
    def authenticate(self,body,store,guards):
        db=store.db;entry=None
        if body.get('init_data'):
            uid=validate_init(body['init_data'],self.token,self.platform)
            guards.enter_context(user_locks(uid))
            user=json.loads(dict(parse_qsl(body['init_data']))['user'])
            save_identity(store,uid,user,self.platform)
            entry=dict(parse_qsl(body['init_data'])).get('start_param')
        else:
            launch=body.get('launch','');payload,sep,sig=launch.partition('.')
            expected=hmac.new(self.secret,payload.encode(),hashlib.sha256).hexdigest()
            if not sep or not hmac.compare_digest(sig,expected):raise AuthError('Откройте приложение кнопкой в боте')
            info=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
            if info['exp']<time.time():raise AuthError('Ссылка устарела. Нажмите «Открыть обучение» в боте')
            uid=info['uid'];entry=info.get('entry');guards.enter_context(user_locks(uid));digest=hashlib.sha256(launch.encode()).hexdigest()
            with db:
                db.execute('DELETE FROM used_launch WHERE expires<?',(time.time(),))
                if db.execute('SELECT 1 FROM used_launch WHERE digest=?',(digest,)).fetchone():raise AuthError('Откройте новую ссылку в боте')
                db.execute('INSERT INTO used_launch VALUES(?,?)',(digest,info['exp']))
        session=secrets.token_urlsafe(32)
        with db:
            db.execute('DELETE FROM web_sessions WHERE expires<?',(time.time(),))
            db.execute('INSERT INTO web_sessions VALUES(?,?,?)',(hashlib.sha256(session.encode()).hexdigest(),uid,time.time()+86400))
        cookie='tn_session='+session+'; Path=/; HttpOnly; SameSite=Lax; Max-Age=86400'+('; Secure' if self.secure else '')
        return uid,cookie,session,entry
    def handle(self,handler,path):
        if not path.startswith('/api/'):return False
        store=Store(self.path);guards=ExitStack()
        try:
            administration=Administration(store,self.admins)
            if path.startswith('/api/admin/download/') and handler.command in ('GET','HEAD'):
                parts=path.split('/')
                if len(parts)!=6:raise AdminError('Ссылка не найдена')
                content,mime,name=administration.download(parts[4],head=handler.command=='HEAD')
                handler.send_response(200)
                for key,value in {'Content-Type':mime,'Content-Disposition':'attachment; filename="'+name+'"','Content-Length':str(len(content)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}.items():handler.send_header(key,value)
                handler.end_headers()
                if handler.command!='HEAD':handler.wfile.write(content)
                return True
            if handler.command=='POST':
                if handler.headers.get('X-Study-Request')!='1':raise AuthError('Неизвестный запрос')
                origin=handler.headers.get('Origin')
                if origin and origin!=self.base_url:raise AuthError('Неизвестный источник запроса')
                if handler.headers.get('Transfer-Encoding'):raise ValueError('Недопустимый запрос')
                n=int(handler.headers.get('Content-Length','0'))
                if not 0<n<=20000:raise ValueError('Слишком большой запрос')
                if handler.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError('Нужен JSON')
                body=json.loads(handler.rfile.read(n))
                if not isinstance(body,dict):raise ValueError('Нужен JSON-объект')
            else:body={}
            if path=='/api/auth' and handler.command=='POST':
                uid,cookie,session,entry=self.authenticate(body,store,guards)
                handler.reply(200,{**self.describe(Study(store).summary(uid),uid,store),'session':session,'entry':entry},{'Set-Cookie':cookie});return True
            if path=='/api/catalog' and handler.command=='GET':
                handler.reply(200,{'departments':store.departments(True),'books':self.library.books(),'web_search_available':self.web_search.enabled});return True
            cookies=SimpleCookie();cookies.load(handler.headers.get('Cookie',''))
            session=cookies.get('tn_session')
            bearer=handler.headers.get('Authorization','')
            credential=bearer[6:] if bearer.startswith('Study ') else (session.value if session else '')
            digest=hashlib.sha256(credential.encode()).hexdigest()
            r=store.db.execute('SELECT uid FROM web_sessions WHERE digest=? AND expires>?',(digest,time.time())).fetchone()
            if not r:raise AuthError('Откройте приложение через бота')
            uid=r[0]
            target=body.get('uid') if path in ('/api/admin/reset/prepare','/api/admin/reset/confirm','/api/admin/person','/api/admin/question','/api/admin/exam','/api/admin/exams') else None
            guards.enter_context(user_locks(uid,target))
            if not store.db.execute('SELECT 1 FROM web_sessions WHERE digest=? AND expires>?',(digest,time.time())).fetchone():raise AuthError('Сессия завершена. Откройте портал заново через бота')
            study=Study(store);study.ensure(uid)
            if path.startswith('/api/admin/'):
                if handler.command!='POST':handler.reply(405);return True
                if path=='/api/admin/login':result=administration.login(uid,digest,body.get('password'))
                else:
                    admin=administration.require(uid,digest,handler.headers.get('X-Admin-Session',''))
                    if path=='/api/admin/people':result=administration.people(body.get('query',''),body.get('debts',False),body.get('offset',0))
                    elif path=='/api/admin/person':result=administration.person(body.get('uid'),body.get('offset',0))
                    elif path=='/api/admin/question':
                        from .results import Results
                        result=Results(store).question(body.get('uid'),body.get('qid'))
                    elif path=='/api/admin/exam':result=Exam(store).get(body.get('uid'),body.get('id'),reveal=True)
                    elif path=='/api/admin/exams':
                        from .results import Results
                        offset=body.get('offset',0)
                        if type(offset) is not int or offset<0:raise StudyError('Неверная страница')
                        result=Results(store).exams(body.get('uid'),offset)
                    elif path=='/api/admin/export':result=administration.ticket(admin['digest'],body.get('format'),body.get('query',''),body.get('debts',False))
                    elif path in ('/api/admin/reset/prepare','/api/admin/reset/confirm'):
                        from .participant_reset import ParticipantReset
                        reset=ParticipantReset(administration,self.secret,self.platform)
                        result=reset.prepare(uid,admin['digest'],body.get('uid'),body.get('mode'),body.get('password')) if path.endswith('/prepare') else reset.confirm(uid,admin['digest'],body.get('confirmation'),body.get('uid'))
                    elif path=='/api/admin/password':result=administration.change_password(uid,body.get('current'),body.get('new'))
                    elif path=='/api/admin/logout':
                        with store.db:store.db.execute('DELETE FROM admin_sessions WHERE digest=?',(admin['digest'],))
                        result={'ok':True}
                    else:handler.reply(404);return True
            elif path=='/api/contact' and handler.command=='POST':result=save_phone(store,uid,body,self.token,self.platform)
            elif path=='/api/news/refresh' and handler.command=='POST':result=self.news.request_refresh()
            elif path=='/api/news' and handler.command=='POST':result=self.news.feed(body.get('category','all'),body.get('offset',0))
            elif path=='/api/leaderboard' and handler.command=='POST':
                from .leaderboard import Leaderboard
                result=Leaderboard(store).standings(uid,body.get('offset',0))
            elif path=='/api/leaderboard/profile' and handler.command=='POST':
                from .leaderboard import Leaderboard
                result=Leaderboard(store).profile(uid,body.get('slug'))
            elif path=='/api/me' and handler.command=='GET':result=study.summary(uid)
            elif path=='/api/profile' and handler.command=='POST':
                Profile(store).save(uid,body.get('full_name'),body.get('position'));result=study.summary(uid)
            elif path=='/api/preferences' and handler.command=='POST':
                Profile(store).preferences(uid,body.get('preferences'));result=study.summary(uid)
            elif path=='/api/department' and handler.command=='POST':result=study.department(uid,body.get('department'))
            elif path=='/api/primary-department' and handler.command=='POST':result=study.department(uid,body.get('department'),primary=True)
            elif path=='/api/direction' and handler.command=='POST':result=study.direction(uid,body.get('direction'))
            elif path=='/api/history' and handler.command=='POST':
                from .results import Results
                result=Results(store).history(uid,body.get('filter','all'),body.get('offset',0))
            elif path=='/api/history/question' and handler.command=='POST':
                from .results import Results
                result=Results(store).question(uid,body.get('qid'))
            elif path=='/api/history/exam' and handler.command=='POST':result=Exam(store).get(uid,body.get('id'))
            elif path=='/api/assignments' and handler.command=='GET':
                from .results import Results
                result={'items':Results(store).assignments(uid)}
            elif path=='/api/topic/reset' and handler.command=='POST':result=study.reset_topic(uid,body.get('topic'),body.get('confirmed'))
            elif path=='/api/lesson' and handler.command=='POST':result=study.start(uid,body.get('topic'),body.get('replay',False))
            elif path=='/api/lesson/view' and handler.command=='POST':
                s=study.session(uid)
                if not s or s['token']!=body.get('token'):raise StudyError('Занятие изменилось. Откройте его заново')
                result=study.navigate(uid,body.get('delta'),body.get('index'))
            elif path=='/api/answer' and handler.command=='POST':result=study.answer(uid,body.get('token'),body.get('index'),body.get('position'))
            elif path=='/api/exam' and handler.command=='GET':result=Exam(store).get(uid)
            elif path=='/api/exams' and handler.command=='GET':
                from .monthly import Monthly
                result=Monthly(store).catalog(uid)
            elif path=='/api/exam/start' and handler.command=='POST':result=Exam(store).start(uid,body.get('assignment_id'))
            elif path in ('/api/exam/answer','/api/exam/view','/api/exam/finish') and handler.command=='POST':
                result=Exam(store).act(uid,body.get('id'),body.get('index'),body.get('position') if path.endswith('/answer') else None,finish=path.endswith('/finish'))
            elif path=='/api/search' and handler.command=='POST':
                if not isinstance(body.get('query'),str) or len(body['query'])>180:raise ValueError('Запрос должен быть короче 180 символов')
                if body.get('mode','library')=='web':result=self.web_search.search(uid,body['query'])
                elif body.get('mode','library')=='library':result={'results':self.library.search(body['query'],body.get('department') or None)}
                else:raise ValueError('Неизвестный режим поиска')
            else:handler.reply(404);return True
            if isinstance(result,dict) and 'profile' in result:self.describe(result,uid,store)
            handler.reply(200,result)
        except AdminError as exc:handler.reply(403,{'error':str(exc)})
        except AuthError as exc:handler.reply(401,{'error':str(exc)})
        except StudyError as exc:handler.reply(409,{'error':str(exc)})
        except (ValueError,KeyError,TypeError):handler.reply(400,{'error':'Не удалось выполнить действие. Обновите экран и попробуйте ещё раз.'})
        except Exception:
            import logging
            logging.exception('Ошибка учебного HTTP API')
            handler.reply(500,{'error':'Не удалось выполнить действие. Попробуйте ещё раз.'})
        finally:guards.close();store.close()
        return True
