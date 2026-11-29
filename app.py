#!/usr/bin/env python3
import argparse
import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from trainer.adapters import APIError,normalize
from trainer.catalog import ROOT,load_seed
from trainer.learning import Learning
from trainer.media import MediaAPI
from trainer.repository import Store
from trainer.replenish import run_once

def load_env():
    p=ROOT/'.env'
    if p.exists():
        for line in p.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k,v=line.split('=',1)
                os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))

def main():
    os.umask(0o077);load_env()
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    bank=load_seed()
    if args.check:
        from trainer.catalog import validate,fingerprint
        fps=set()
        for q in bank['questions']:
            validate(q,bank['departments'],bank['topics'])
            if not (ROOT/q['image']).is_file(): raise ValueError('Нет иллюстрации: '+q['id'])
            if fingerprint(q['text']) in fps: raise ValueError('Повтор вопроса')
            fps.add(fingerprint(q['text']))
        print(f'Отделов: {len(bank["departments"])}; тем: {len(bank["topics"])}; вопросов и изображений: {len(fps)}')
        return
    platform=os.getenv('PLATFORM','telegram');token=os.getenv('BOT_TOKEN','')
    admins={x.strip() for x in os.getenv('ADMIN_IDS','').split(',') if x.strip()}
    if platform not in ('telegram','max') or not token or not admins or not all(a.isdigit() for a in admins):
        sys.exit('Выполните python3 setup.py и настройте PLATFORM, BOT_TOKEN, ADMIN_IDS.')
    (ROOT/'data').mkdir(exist_ok=True,mode=0o700)
    import fcntl
    lock=open(ROOT/'data'/f'{platform}.lock','w')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: sys.exit('Этот бот уже запущен в данной папке.')
    path=ROOT/'data'/f'{platform}-v2.sqlite3';store=Store(path);store.seed(bank)
    api=MediaAPI(platform,token,os.getenv('CA_FILE',''));app=Learning(store,api,admins)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    pool=ThreadPoolExecutor(max_workers=1);future=None;last_requested=0
    try:
        while True:
            try:
                app.tick()
                stamp=time.time();last=store.get('last_sync',{}).get('at',0);requested=store.get('sync_requested',0)
                if (future is None or future.done()) and (requested>last_requested or (store.get('replenish') and stamp-last>store.get('sync_hours',24)*3600)):
                    last_requested=requested;future=pool.submit(run_once,path)
                marker=store.get('marker:'+platform)
                events,marker=api.updates(marker)
                for event in events:
                    item=normalize(platform,event)
                    if item:
                        uid,text,cid=item
                        secret=store.input(uid)[0] in ('admin:login','admin:new_password','admin:confirm_password') and not cid
                        api.ack(cid);app.handle(uid,text)
                        if secret: api.remove_secret_message(event)
                store.set('marker:'+platform,marker)
            except KeyboardInterrupt:
                break
            except APIError as exc:
                logging.warning('%s; повтор через 5 секунд',exc);time.sleep(5)
            except Exception as exc:
                logging.error('Ошибка %s; проверьте настройки',type(exc).__name__);time.sleep(5)
    finally:
        pool.shutdown(wait=True);store.close()

if __name__=='__main__':
    main()
