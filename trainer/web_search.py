"""Yandex Search API v2: server-only credentials, cached results and bounded use."""
import base64
import hashlib
import json
import os
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
from xml.etree import ElementTree as ET
from .catalog import ROOT
from .study import StudyError

class SearchError(StudyError):pass

def parse_results(raw,limit=5):
    if len(raw)>2_000_000 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise SearchError('Поиск вернул некорректный ответ')
    try:root=ET.fromstring(raw)
    except ET.ParseError:raise SearchError('Не удалось прочитать результаты поиска') from None
    error=root.find('.//error')
    if error is not None and error.get('code')=='15':return []
    if root.tag=='error' and root.get('code')=='15':return []
    if error is not None or root.tag=='error':raise SearchError('Поиск временно недоступен. Попробуйте позже')
    results=[];seen=set()
    for doc in root.findall('.//doc'):
        url=doc.findtext('url','');p=urlsplit(url)
        if p.scheme not in ('https','http') or not p.hostname or p.username or p.password or url in seen:continue
        seen.add(url)
        title=''.join(doc.find('title').itertext()) if doc.find('title') is not None else p.hostname
        snippets=[''.join(x.itertext()) for x in doc.findall('.//passage')]
        text=' '.join(snippets) or doc.findtext('headline','')
        results.append({'title':title[:220],'url':url,'snippet':text[:900],'domain':p.hostname,'kind':'web','modified':doc.findtext('modtime','')})
        if len(results)==limit:break
    return results

class WebSearch:
    def __init__(self,path,key=None,folder=None,opener=None,clock=None):
        self.path=path;self.key=key if key is not None else os.getenv('YANDEX_SEARCH_API_KEY','')
        self.folder=folder if folder is not None else os.getenv('YANDEX_FOLDER_ID','')
        self.opener=opener or urlopen;self.clock=clock or time.time
        self.context=ssl.create_default_context()
        self.context.load_verify_locations(cafile=str(ROOT/'assets/certs/russian_trusted_root_ca.pem'))
    @property
    def enabled(self):return bool(self.key and self.folder)
    def search(self,uid,query,news=False,period='PERIOD_2_WEEKS',page=0,limit=None,fresh=False):
        if not self.enabled:raise SearchError('Интернет-поиск ещё не подключён. Пока доступен поиск по литературе')
        if not isinstance(query,str) or not 2<=len(query.strip())<=180:raise SearchError('Введите запрос от 2 до 180 символов')
        count=(limit or 50) if news else 5
        if period not in ('PERIOD_2_WEEKS','PERIOD_MONTH','PERIOD_ALL_TIME') or type(page) is not int or not 0<=page<=2 or type(count) is not int or not 1<=count<=100:raise SearchError('Неизвестные параметры поиска')
        options=json.dumps([period,page,count]) if news else ''
        query=' '.join(query.split());digest=hashlib.sha256((self.folder+'\0'+('news:'+options if news else '')+query.casefold()).encode()).hexdigest();now=self.clock()
        from .repository import Store
        store=Store(self.path)
        try:
            with store.db:
                store.db.execute('BEGIN IMMEDIATE')
                old=store.db.execute('SELECT response FROM web_search_cache WHERE query_hash=? AND expires>?',(digest,now)).fetchone()
                if old and not fresh:return {**json.loads(old[0]),'cached':True}
                hourly=max(1,min(100,int(os.getenv('NEWS_SEARCH_HOURLY_LIMIT','20') if news else os.getenv('WEB_SEARCH_USER_HOURLY_LIMIT','10'))))
                daily=max(1,min(10000,int(os.getenv('WEB_SEARCH_DAILY_LIMIT','100'))))
                if store.db.execute('SELECT COUNT(*) FROM web_search_usage WHERE uid=? AND created>?',(uid,now-3600)).fetchone()[0]>=hourly:
                    raise SearchError('Лимит интернет-поиска на этот час исчерпан. Поиск по литературе доступен')
                if store.db.execute('SELECT COUNT(*) FROM web_search_usage WHERE created>?',(now-86400,)).fetchone()[0]>=daily:
                    raise SearchError('Дневной лимит интернет-поиска исчерпан. Поиск по литературе доступен')
                if news and store.db.execute('SELECT COUNT(*) FROM web_search_usage WHERE uid=? AND created>?',(uid,now-86400)).fetchone()[0]>=int(os.getenv('NEWS_SEARCH_DAILY_LIMIT','60')):raise SearchError('Дневной лимит обновлений новостей исчерпан')
                store.db.execute('INSERT INTO web_search_usage(uid,created) VALUES(?,?)',(uid,now))
                store.db.execute('DELETE FROM web_search_usage WHERE created<?',(now-2*86400,))
            payload={'query':{'searchType':'SEARCH_TYPE_RU','queryText':query},'folderId':self.folder,
                     'responseFormat':'FORMAT_XML','maxPassages':'2',
                     'groupSpec':{'groupMode':'GROUP_MODE_FLAT','groupsOnPage':'5','docsInGroup':'1'}}
            if news:
                payload.update(period=period,sortSpec={'sortMode':'SORT_MODE_BY_TIME','sortOrder':'SORT_ORDER_DESC'})
                payload['groupSpec']['groupsOnPage']=str(count)
                payload['query']['page']=str(page)
            request=Request('https://searchapi.api.cloud.yandex.net/v2/web/search',method='POST',
                headers={'Authorization':'Api-Key '+self.key,'Content-Type':'application/json'},data=json.dumps(payload).encode())
            try:
                with self.opener(request,timeout=15,context=self.context) as response:
                    data=json.loads(response.read(3_000_000))
                raw=base64.b64decode(data['rawData'],validate=True)
                results=parse_results(raw,limit=count)
            except HTTPError as exc:
                message={401:'Ключ интернет-поиска не принят Яндексом',403:'У ключа нет доступа к поиску или не подключён платёжный аккаунт',429:'Яндекс ограничил частоту запросов. Попробуйте позже'}.get(exc.code,'Интернет-поиск временно недоступен')
                raise SearchError(message) from None
            except (URLError,OSError,ValueError,KeyError,TypeError):raise SearchError('Интернет-поиск не ответил. Попробуйте позже') from None
            result={'results':results,'provider':'Yandex Search API','cached':False}
            with store.db:
                store.db.execute('INSERT OR REPLACE INTO web_search_cache VALUES(?,?,?)',(digest,json.dumps(result,ensure_ascii=False),now+21600))
                store.db.execute('DELETE FROM web_search_cache WHERE expires<?',(now,))
            return result
        finally:store.close()
