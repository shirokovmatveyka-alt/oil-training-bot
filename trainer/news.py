"""Shared news cards from bounded Yandex queries; no per-reader API calls or scraping."""
import logging
import re
import time
from datetime import datetime
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
from .monthly import MSK
from .repository import Store
from .web_search import WebSearch,SearchError

QUERIES={
 'company':'site:transneft.ru/media-center/newspress/news/',
 'tv':'site:transneft.ru/media-center/corporate-media/tv/',
 'industry':'(site:neftegaz.ru/news/ | site:angi.ru/news/ | site:oilcapital.ru/news/ | site:energyland.info/news-show-) нефть газ'
}
HOSTS={'company':['transneft.ru'],'tv':['media.transneft.ru','transneft.ru'],'industry':['neftegaz.ru','angi.ru','oilcapital.ru','energyland.info']}

def canonical(url,category):
    p=urlsplit(url)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443):return None
    if category=='company' and '/media-center/newspress/news/' not in p.path:return None
    if category=='tv' and p.hostname!='media.transneft.ru' and '/media-center/corporate-media/tv/' not in p.path:return None
    if not any(p.hostname==h or p.hostname.endswith('.'+h) for h in HOSTS[category]):return None
    if category=='industry':
        host=p.hostname.removeprefix('www.')
        patterns={'neftegaz.ru':r'^/news/(?:[^/]+/)?\d{4,}-','angi.ru':r'^/news/\d{4,}-','oilcapital.ru':r'^/news/\d{4}-\d{2}-\d{2}/','energyland.info':r'^/news-show-'}
        if not re.search(patterns.get(host,r'(?!)'),p.path):return None
    if category=='tv' and p.path.rstrip('/').endswith('/corporate-media/tv'):return None
    if category=='company' and p.path.rstrip('/').endswith('/newspress/news'):return None
    if len(p.path.strip('/'))<4 or p.path.lower().endswith(('.pdf','.doc','.zip')):return None
    query=urlencode([(k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith(('utm_','yclid','ysclid','gclid'))])
    return urlunsplit(('https',p.netloc,p.path,query,''))

def modified_date(raw):
    # Yandex's modtime is an update date, never presented as a publication date.
    if not raw:return None
    try:
        if len(raw)==8 and raw.isdigit():return datetime.strptime(raw,'%Y%m%d').replace(tzinfo=MSK).timestamp()
        value=datetime.fromisoformat(raw.replace('Z','+00:00'))
        if value.tzinfo is None:value=value.replace(tzinfo=MSK)
        return value.timestamp()
    except (ValueError,TypeError):return None

class News:
    def __init__(self,path,search=None,clock=None,max_api=None):
        self.path=path;self.search=search or WebSearch(path);self.clock=clock or time.time;self.max_api=max_api
    def channels(self):
        import os,json
        try:config=json.loads(os.getenv('MAX_NEWS_CHANNELS','{}'))
        except ValueError:raise ValueError('MAX_NEWS_CHANNELS должен содержать JSON') from None
        if not isinstance(config,dict) or set(config)-set(QUERIES):raise ValueError('Неизвестная категория MAX_NEWS_CHANNELS')
        return config
    def request_refresh(self,scheduled=False):
        """Start one shared background job. Readers never wait for a provider request."""
        import secrets,threading
        from .study import StudyError
        if not self.search.enabled and not (self.max_api and self.channels()):raise StudyError('Источники новостей ещё не подключены')
        store=Store(self.path);now=self.clock();token=secrets.token_hex(16)
        try:
            with store.db:
                store.db.execute('BEGIN IMMEDIATE')
                old=store.db.execute('SELECT * FROM news_refresh WHERE id=1').fetchone()
                if old and old['state']=='running' and old['requested']>now-300:return self.status(store)
                if old and old['requested']>now-60:return self.status(store)
                store.db.execute("INSERT OR REPLACE INTO news_refresh(id,token,state,requested,finished) VALUES(1,?,'running',?,NULL)",(token,now))
        finally:store.close()
        threading.Thread(target=self._job,args=(token,not scheduled),name='news-refresh',daemon=True).start()
        return {'state':'running','requested':now,'retry_after':60}
    def _job(self,token,force=True):
        errors={}
        try:errors=self.refresh(force=force)
        except Exception as exc:
            logging.getLogger('training').warning('news_refresh_failed: %s',type(exc).__name__)
            errors={'all':'Не удалось связаться с источниками. Сохранена предыдущая лента'}
        finally:
            store=Store(self.path)
            try:
                with store.db:store.db.execute("UPDATE news_refresh SET state=?,finished=?,errors=? WHERE id=1 AND token=?",('partial' if errors else 'done',self.clock(),__import__('json').dumps(errors,ensure_ascii=False),token))
            finally:store.close()
    def status(self,store):
        import json
        row=store.db.execute('SELECT * FROM news_refresh WHERE id=1').fetchone()
        if not row:return {'state':'idle','requested':0,'retry_after':0,'errors':{}}
        state=row['state']
        if state=='running' and row['requested']<self.clock()-300:state='partial'
        return {'state':state,'requested':row['requested'],'finished':row['finished'],'errors':json.loads(row['errors'] or '{}'),'retry_after':max(0,int(row['requested']+60-self.clock()))}
    def _write(self,store,category,items,provider='yandex'):
        now=self.clock()
        with store.db:
            for item in items:
                url=canonical(item.get('url',''),category) if provider=='yandex' else max_post_url(item.get('url',''))
                if not url or not item.get('title'):continue
                published=modified_date(item.get('modified')) if provider=='yandex' else item.get('published')
                store.db.execute('''INSERT INTO news_items(url,category,title,snippet,source,published,fetched,provider) VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(url) DO UPDATE SET title=excluded.title,snippet=excluded.snippet,published=COALESCE(excluded.published,news_items.published),fetched=excluded.fetched,provider=excluded.provider''',
                    (url,category,item['title'][:220],item.get('snippet','')[:350],item.get('source') or urlsplit(url).hostname,published,now,provider))
                store.db.execute('INSERT OR IGNORE INTO news_categories VALUES(?,?)',(url,category))
            self._dedupe_mirrors(store,category)
    def _dedupe_mirrors(self,store,category):
        # Subsidiary sites mirror the same corporate TV post under identical paths.
        if category not in ('company','tv'):return
        seen=set()
        rows=store.db.execute('SELECT n.url FROM news_items n JOIN news_categories c ON c.url=n.url WHERE c.category=? ORDER BY LENGTH(n.url),n.url',(category,)).fetchall()
        for row in rows:
            parsed=urlsplit(row[0])
            if not (parsed.hostname=='transneft.ru' or parsed.hostname.endswith('.transneft.ru')):continue
            key=parsed.path.rstrip('/').lower()
            if key in seen:store.db.execute('DELETE FROM news_categories WHERE url=? AND category=?',(row[0],category))
            else:seen.add(key)
        store.db.execute('DELETE FROM news_items WHERE url NOT IN (SELECT url FROM news_categories)')
    def _count(self,store,category):
        return store.db.execute('SELECT COUNT(*) FROM news_items n JOIN news_categories c ON c.url=n.url WHERE c.category=? AND n.fetched>?',(category,self.clock()-30*86400)).fetchone()[0]
    def _channel(self,category,config):
        from .study import StudyError
        result=[]
        if not isinstance(config,list):raise StudyError('Список каналов MAX настроен неверно')
        for source in config:
            if not isinstance(source,dict) or source.get('public') is not True:raise StudyError('Для канала нужно подтверждение публичной публикации')
            cid=str(source.get('chat_id',''))
            if not re.fullmatch(r'-?\d{1,20}',cid):raise StudyError('Неверный ID канала MAX')
            chat=self.max_api.call('GET','chats/'+cid)
            if chat.get('type')!='channel':raise StudyError('Источник MAX должен быть каналом')
            member=self.max_api.call('GET','chats/'+cid+'/members/me')
            if not member.get('is_admin') or 'read_all_messages' not in member.get('permissions',[]):raise StudyError('Боту нужны права администратора канала и чтения постов')
            messages=self.max_api.call('GET','messages',{'chat_id':cid,'count':100}).get('messages',[])
            for message in messages:
                body=message.get('body') or {};text=body.get('text') or '';url=max_post_url(message.get('url',''))
                if not url or not text.strip():continue
                lines=text.strip().splitlines();stamp=message.get('timestamp',0)
                if type(stamp) not in (int,float):continue
                stamp=stamp/1000 if stamp>=1000000000000 else stamp
                result.append({'url':url,'title':lines[0][:220],'snippet':' '.join(lines[1:])[:350] if len(lines)>1 else text[:350],
                    'published':stamp,'source':chat.get('title') or 'Канал MAX'})
        return result
    def refresh(self,force=False):
        if not self.search.enabled and not (self.max_api and self.channels()):return {}
        store=Store(self.path);errors={};channels=self.channels()
        try:
            for category,query in QUERIES.items():
                now=self.clock();key='news_attempt:'+category
                with store.db:
                    store.db.execute('BEGIN IMMEDIATE')
                    if not force and store.get(key,0)>now-21600:continue
                    store.set(key,now)
                seen_error=None;channel_success=False
                if self.max_api and channels.get(category):
                    try:
                        posts=self._channel(category,channels[category]);self._write(store,category,posts,provider='max');channel_success=len(posts)>=10
                    except Exception as exc:seen_error=str(exc) if isinstance(exc,SearchError) else 'Канал MAX недоступен. Проверьте права бота'
                if self.search.enabled and not channel_success:
                    for period,page in [('PERIOD_MONTH',0),('PERIOD_ALL_TIME',0),('PERIOD_ALL_TIME',1)]:
                        try:
                            data=self.search.search('_news',query,news=True,period=period,page=page,limit=100,fresh=force)
                            self._write(store,category,data['results'])
                        except Exception as exc:
                            seen_error=str(exc) if isinstance(exc,SearchError) else 'Источник не ответил. Сохранена предыдущая лента'
                            break
                        if self._count(store,category)>=10:break
                count=self._count(store,category)
                if count<10:errors[category]=seen_error or f'Источник вернул {count} публикаций; продолжаем показывать все доступные'
                elif seen_error:errors[category]=seen_error
                with store.db:
                    store.set('news_success:'+category,now)
                    store.db.execute('DELETE FROM news_items WHERE fetched<?',(now-30*86400,))
                    store.db.execute('DELETE FROM news_categories WHERE url NOT IN (SELECT url FROM news_items)')
            return errors
        finally:store.close()
    def feed(self,category='all',offset=0):
        from .study import StudyError
        if category not in ('all',*QUERIES) or type(offset) is not int or not 0<=offset<=100000:raise StudyError('Неизвестный раздел новостей')
        store=Store(self.path)
        try:
            params=[self.clock()-30*86400]
            where='n.fetched>?'
            if category!='all':where+=' AND EXISTS(SELECT 1 FROM news_categories c WHERE c.url=n.url AND c.category=?)';params.append(category)
            total=store.db.execute('SELECT COUNT(*) FROM news_items n WHERE '+where,params).fetchone()[0]
            rows=store.db.execute('SELECT n.* FROM news_items n WHERE '+where+' ORDER BY COALESCE(published,fetched) DESC,url LIMIT 20 OFFSET ?',(*params,offset)).fetchall()
            counts={c:self._count(store,c) for c in QUERIES}
            return {'items':[dict(r) for r in rows],'total':total,'offset':offset,'configured':bool(self.search.enabled or (self.max_api and self.channels())),
                'updated':max(store.get('news_success:'+c,0) for c in QUERIES),'refresh':self.status(store),'counts':counts,'timezone':'Europe/Moscow'}
        finally:store.close()
    def run(self,stop):
        while not stop.is_set():
            try:
                store=Store(self.path)
                active=self.status(store)['state']=='running'
                due=any(store.get('news_attempt:'+c,0)<self.clock()-21600 for c in QUERIES);store.close()
                if not active and due and (self.search.enabled or (self.max_api and self.channels())):self.request_refresh(scheduled=True)
            except Exception:logging.getLogger('training').exception('news_worker_failed')
            stop.wait(1800)

def max_post_url(value):
    try:
        p=urlsplit(value)
        if p.scheme=='https' and p.hostname in ('max.ru','www.max.ru') and not p.username and not p.password and p.port in (None,443) and len(p.path)>1 and not p.path.startswith(('/join/','/invite/')):return value
    except (ValueError,TypeError):pass
    return None
