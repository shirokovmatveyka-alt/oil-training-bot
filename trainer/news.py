"""Shared news cards from bounded Yandex queries; no per-reader API calls or scraping."""
import logging
import re
import time
from datetime import datetime
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
from .monthly import MSK
from .repository import Store
from .web_search import WebSearch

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
    def __init__(self,path,search=None,clock=None):self.path=path;self.search=search or WebSearch(path);self.clock=clock or time.time
    def refresh(self):
        if not self.search.enabled:return
        store=Store(self.path)
        try:
            for category,query in QUERIES.items():
                now=self.clock();key='news_attempt:'+category
                with store.db:
                    store.db.execute('BEGIN IMMEDIATE')
                    if store.get(key,0)>now-21600:continue
                    store.set(key,now)
                try:data=self.search.search('_news',query,news=True)
                except Exception as exc:
                    logging.getLogger('training').warning('news_refresh_failed: %s %s',category,type(exc).__name__)
                    continue
                with store.db:
                    for item in data['results']:
                        url=canonical(item['url'],category)
                        if not url:continue
                        store.db.execute('''INSERT INTO news_items VALUES(?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET
                            title=excluded.title,snippet=excluded.snippet,published=COALESCE(excluded.published,news_items.published),fetched=excluded.fetched''',
                            (url,category,item['title'][:220],item.get('snippet','')[:350],urlsplit(url).hostname,modified_date(item.get('modified')),now))
                    store.set('news_success:'+category,now)
                    store.db.execute('DELETE FROM news_items WHERE fetched<?',(now-30*86400,))
        finally:store.close()
    def feed(self,category='all',offset=0):
        from .study import StudyError
        if category not in ('all',*QUERIES) or type(offset) is not int or offset<0:raise StudyError('Неизвестный раздел новостей')
        store=Store(self.path)
        try:
            now=self.clock();params=(now-30*86400,category,category)
            where="fetched>? AND (?='all' OR category=?)"
            total=store.db.execute('SELECT COUNT(*) FROM news_items WHERE '+where,params).fetchone()[0]
            rows=store.db.execute('SELECT * FROM news_items WHERE '+where+' ORDER BY COALESCE(published,fetched) DESC,url LIMIT 20 OFFSET ?',(*params,offset)).fetchall()
            return {'items':[dict(r) for r in rows],'total':total,'offset':offset,'configured':self.search.enabled,
                    'updated':max(store.get('news_success:'+c,0) for c in QUERIES),'timezone':'Europe/Moscow'}
        finally:store.close()
    def run(self,stop):
        while not stop.is_set():
            try:self.refresh()
            except Exception:logging.getLogger('training').exception('news_worker_failed')
            stop.wait(1800)
