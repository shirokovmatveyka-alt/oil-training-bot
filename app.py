#!/usr/bin/env python3
import argparse
import logging
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from trainer.adapters import APIError,normalize
from trainer.catalog import ROOT,load_seed
from trainer.learning import Learning
from trainer.media import MediaAPI
from trainer.paths import data_dir
from trainer.repository import Store
from trainer.replenish import run_once

def load_env():
    p=ROOT/'.env'
    if p.exists():
        for line in p.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k,v=line.split('=',1)
                os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))

def dispatch(app,api,event,platform):
    item=normalize(platform,event)
    if not item: return
    uid,text,cid=item
    secret=app.s.input(uid)[0] in ('admin:login','admin:new_password','admin:confirm_password') and not cid
    try:
        api.ack(cid);app.handle(uid,text)
    finally:
        if secret: api.remove_secret_message(event)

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
    platform=os.getenv('PLATFORM','telegram');token=os.getenv('BOT_TOKEN','').strip()
    mode=os.getenv('MODE','webhook' if platform=='max' else 'polling').lower()
    admins={x.strip() for x in os.getenv('ADMIN_IDS','').split(',') if x.strip()}
    if platform not in ('telegram','max') or not token or not admins or not all(a.isdigit() for a in admins):
        sys.exit('Настройте PLATFORM, BOT_TOKEN, ADMIN_IDS в переменных хостинга. Для получения ID можно временно указать ADMIN_IDS=0 и отправить боту /id.')
    if mode not in ('polling','webhook') or (mode=='webhook' and platform!='max'):
        sys.exit('MODE=webhook поддерживается для MAX; MODE=polling — для обеих платформ.')
    folder=data_dir();folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    import fcntl
    lock=open(folder/f'{platform}.lock','w')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: sys.exit('Этот бот уже запущен с тем же DATA_DIR.')
    path=folder/f'{platform}-v2.sqlite3';store=Store(path);store.seed(bank)
    api=MediaAPI(platform,token,os.getenv('CA_FILE',''));app=Learning(store,api,admins)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    stop=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT): signal.signal(sig,lambda *_:stop.set())
    pool=ThreadPoolExecutor(max_workers=1);future=None;last_requested=0
    server=inbox=None;next_registration=0;registered=False;heartbeat=[time.monotonic()]
    if mode=='webhook':
        from trainer.webhook import Inbox,persistent_secret,start_server,webhook_url
        secret=persistent_secret(folder,os.getenv('WEBHOOK_SECRET',''))
        url=os.getenv('WEBHOOK_URL','').strip()
        domain=os.getenv('DOMAIN','').strip()
        if not url and domain:
            url=(domain if domain.startswith('https://') else 'https://'+domain).rstrip('/')+'/webhook'
        if url: webhook_url(url)
        inbox=Inbox(path,secret)
        server=start_server(inbox,secret,int(os.getenv('PORT','3000')),heartbeat=lambda:heartbeat[0])
        logging.info('Webhook HTTP запущен на порту %s; TLS обслуживает хостинг',server.server_address[1])
        if not url: logging.warning('Укажите WEBHOOK_URL с HTTPS-адресом /webhook в панели и перезапустите бота. Пока подписка MAX не зарегистрирована.')
    try:
        while not stop.is_set():
            heartbeat[0]=time.monotonic()
            try:
                app.tick()
                stamp=time.time();last=store.get('last_sync',{}).get('at',0);requested=store.get('sync_requested',0)
                if (future is None or future.done()) and (requested>last_requested or (store.get('replenish') and stamp-last>store.get('sync_hours',24)*3600)):
                    last_requested=requested;future=pool.submit(run_once,path)
                if mode=='webhook':
                    if url and not registered and stamp>=next_registration and os.getenv('AUTO_REGISTER_WEBHOOK','1')=='1':
                        from trainer.webhook import register
                        next_registration=stamp+60
                        try:
                            api.call('GET','me');register(api,url,secret);registered=True
                            logging.info('Подписка MAX Webhook зарегистрирована и подтверждена')
                        except Exception as exc:
                            logging.warning('Регистрация MAX Webhook не завершена (%s); повтор через 60 секунд',str(exc) if isinstance(exc,APIError) else type(exc).__name__)
                    pending=inbox.take()
                    if not pending:
                        stop.wait(0.5);continue
                    event_id,event=pending
                    try:
                        dispatch(app,api,event,platform)
                    except Exception as exc:
                        inbox.finish(event_id,'failed')
                        logging.warning('Ошибка обработки Webhook (%s). Событие не повторяется автоматически; участник может открыть /lesson.',type(exc).__name__)
                    else:
                        inbox.finish(event_id)
                else:
                    marker=store.get('marker:'+platform)
                    events,marker=api.updates(marker)
                    for event in events:
                        dispatch(app,api,event,platform)
                    store.set('marker:'+platform,marker)
            except APIError as exc:
                logging.warning('%s; повтор через 5 секунд',exc);stop.wait(5)
            except Exception as exc:
                logging.error('Ошибка %s; проверьте настройки',type(exc).__name__);stop.wait(5)
    finally:
        if server: server.shutdown();server.server_close()
        pool.shutdown(wait=True);store.close()

if __name__=='__main__':
    main()
