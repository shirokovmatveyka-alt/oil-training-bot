"""Local full-text search. Books stay in DATA_DIR, outside the public source repo."""
import hashlib
import json
import logging
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen
from .catalog import ROOT

def catalog():
    path=ROOT/'content/library.json'
    return json.loads(path.read_text()) if path.exists() else []

def stem(term):
    if not re.fullmatch('[а-яё]+',term) or len(term)<5:return term
    for ending in ('иями','ами','ями','ого','ему','ому','ыми','ими','иям','иях','ая','яя','ое','ее','ий','ый','ой','ую','юю','ых','их','ом','ем','ам','ям','ов','ев','ия','ие','ии','ию','а','я','ы','и','у','ю','е','о'):
        if term.endswith(ending) and len(term)-len(ending)>=4:return term[:-len(ending)]
    return term

class Library:
    def __init__(self,folder):
        self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True)
        self.path=self.folder/'library.sqlite3'
        with self.connect() as db:
            db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(book UNINDEXED,page UNINDEXED,text,tokenize="unicode61")')
            db.execute('CREATE TABLE IF NOT EXISTS books(id TEXT PRIMARY KEY,sha TEXT,pages INTEGER)')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=15)
        try:
            with db:yield db
        finally:db.close()
    def index_pdf(self,book,path):
        from pypdf import PdfReader
        digest=hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if book.get('sha256') and digest!=book['sha256']: raise ValueError('PDF изменился; требуется проверка источника')
        pages=[]
        for i,page in enumerate(PdfReader(str(path)).pages,1):
            text=page.extract_text() or ''
            text=re.sub(r'(\w)-\s*\n\s*(\w)',r'\1\2',text)
            text=re.sub(r'\s+',' ',text).strip()
            if text: pages.append((book['id'],i,text))
        if not pages: raise ValueError('PDF не содержит извлекаемого текста')
        with self.connect() as db:
            db.execute('DELETE FROM pages WHERE book=?',(book['id'],))
            db.executemany('INSERT INTO pages(book,page,text) VALUES(?,?,?)',pages)
            db.execute('INSERT OR REPLACE INTO books VALUES(?,?,?)',(book['id'],digest,len(pages)))
        return len(pages)
    def books(self):
        with self.connect() as db: indexed={r[0]:r[1] for r in db.execute('SELECT id,pages FROM books')}
        return [{k:v for k,v in {**b,'indexed_pages':indexed.get(b['id'],0)}.items()
                 if k not in ('sha256','local_pdf','local_text')} for b in catalog()]
    def search(self,query,department=None):
        terms=re.findall(r'[\w]+',str(query).lower(),re.UNICODE)[:8]
        if not terms: return []
        # Prefix matching covers Russian case endings without a language model.
        stems=[stem(t) for t in terms if t not in {'как','что','это','в','на','из','по','для','при','почему','такое'}]
        if not stems:return []
        match=' AND '.join('"'+t+'"*' for t in stems)
        refs={b['id']:b for b in catalog()}
        with self.connect() as db:
            rows=db.execute("SELECT book,page,snippet(pages,2,'','',' … ',35) FROM pages WHERE pages MATCH ? ORDER BY rank LIMIT 24",(match,)).fetchall()
        results=[]
        for bid,page,text in rows:
            b=refs.get(bid)
            if not b or (department and department not in b.get('departments',[])):continue
            results.append({'book_id':bid,'title':b['title'],'university':b['university'],'page':page,
                            'snippet':text,'url':b.get('download_url',b['url'])+'#page='+str(page),'kind':'text'})
            if len(results)==6:break
        for b in refs.values():
            if department and department not in b.get('departments',[]):continue
            hay=(b['title']+' '+b.get('description','')).lower()
            if all(t in hay for t in stems) and not any(r['book_id']==b['id'] for r in results):
                results.append({'book_id':b['id'],'title':b['title'],'university':b['university'],'page':None,
                                'snippet':b.get('description',''),'url':b['url'],'kind':'catalog'})
        return results[:8]
    def sync(self):
        for b in catalog():
            if not b.get('download_url'):continue
            try:
                with self.connect() as db:
                    old=db.execute('SELECT sha FROM books WHERE id=?',(b['id'],)).fetchone()
                if old and (not b.get('sha256') or old[0]==b['sha256']):continue
                # Only reviewed, fixed university URLs from the tracked catalog
                # are fetched; no visitor-supplied URLs enter this code path.
                path=self.folder/(b['id']+'.pdf')
                if not path.exists():
                    with urlopen(b['download_url'],timeout=30) as response:
                        raw=response.read(35*1024*1024+1)
                    if len(raw)>35*1024*1024 or not raw.startswith(b'%PDF'):raise ValueError('Некорректный PDF')
                    temp=path.with_suffix('.tmp');temp.write_bytes(raw);temp.replace(path)
                n=self.index_pdf(b,path)
                logging.info('Библиотека: проиндексировано %s, страниц %s',b['id'],n)
            except Exception as exc:
                logging.warning('Библиотека: источник %s пока недоступен (%s)',b['id'],type(exc).__name__)
