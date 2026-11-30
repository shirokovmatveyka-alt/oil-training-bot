#!/usr/bin/env python3
import argparse
import logging
import os
import signal
import sys
import threading
import time
from trainer.adapters import APIError,normalize
from trainer.catalog import ROOT,load_seed
from trainer.learning import Learning
from trainer.media import MediaAPI
from trainer.paths import data_dir
from trainer.repository import Store
from trainer.library import Library
from trainer.miniapp import MiniApp
from trainer.runtime import ConfigError,resolve

def load_env():
    p=ROOT/'.env'
    if p.exists():
        for line in p.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k,v=line.split('=',1)
                os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))

def dispatch(app,api,event,platform,event_id=None):
    item=normalize(platform,event)
    if not item: return
    uid,text,cid=item
    from trainer.identity import event_identity
    from trainer.user_locks import users
    with users(uid):
        if event_id is not None and not app.s.db.execute('SELECT 1 FROM webhook_events WHERE id=?',(event_id,)).fetchone():return
        event_identity(app.s,uid,event,platform)
        api.ack(cid);app.handle(uid,text)

def main():
    os.umask(0o077);load_env()
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    bank=load_seed()
    if args.check:
        from trainer.catalog import validate,fingerprint
        fps=set()
        for q in bank['questions']:
            validate(q,bank['departments'],bank['topics'])
            if q['image'] and not (ROOT/q['image']).is_file(): raise ValueError('Нет иллюстрации: '+q['id'])
            if fingerprint(q['text']) in fps: raise ValueError('Повтор вопроса')
            fps.add(fingerprint(q['text']))
        print(f'Отделов: {len(bank["departments"])}; тем: {len(bank["topics"])}; вопросов: {len(fps)}')
        return
    try:
        config=resolve()
    except ConfigError as exc:
        sys.exit(str(exc))
    platform,mode,token,admins=config.platform,config.mode,config.token,config.admins
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    for notice in config.notices:
        logging.info('%s',notice)
    folder=data_dir();folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    import fcntl
    lock=open(folder/f'{platform}.lock','w')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: sys.exit('Этот бот уже запущен с тем же DATA_DIR.')
    path=folder/f'{platform}-v2.sqlite3';store=Store(path);store.seed(bank)
    library=Library(folder/'library')
    from trainer.web_search import WebSearch
    web_search=WebSearch(path)
    api=MediaAPI(platform,token,os.getenv('CA_FILE',''));app=Learning(store,api,admins=admins,clock=None,library=library,web_search=web_search)
    app.async_exports=True
    stop=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT): signal.signal(sig,lambda *_:stop.set())
    server=inbox=None;heartbeat=[time.monotonic()]
    if mode=='webhook' or os.getenv('DOMAIN') or os.getenv('APP_URL'):
        from trainer.webhook import Inbox,persistent_secret,start_server,webhook_url
        secret=persistent_secret(folder,os.getenv('WEBHOOK_SECRET',''))
        url=os.getenv('WEBHOOK_URL','').strip()
        domain=os.getenv('DOMAIN','').strip()
        if not url and domain:
            url=(domain if domain.startswith('https://') else 'https://'+domain).rstrip('/')+'/webhook'
        if url: webhook_url(url)
        base=os.getenv('APP_URL','').rstrip('/')
        if not base and url:base=url.removesuffix('/webhook')
        miniapp=MiniApp(path,library,token,secret,base,platform=platform,web_search=web_search,admins=admins)
        if base:api.launch_url=miniapp.launch_url
        inbox=Inbox(path,secret)
        server=start_server(inbox,secret,int(os.getenv('PORT','3000')),heartbeat=lambda:heartbeat[0],miniapp=miniapp)
        logging.info('Webhook HTTP запущен на порту %s; TLS обслуживает хостинг',server.server_address[1])
        if not url: logging.warning('Укажите WEBHOOK_URL с HTTPS-адресом /webhook в панели и перезапустите бота. Пока подписка MAX не зарегистрирована.')
        if mode=='webhook' and url and os.getenv('AUTO_REGISTER_WEBHOOK','1')=='1':
            def subscribe():
                from trainer.webhook import register
                client=MediaAPI(platform,token,os.getenv('CA_FILE',''))
                while not stop.is_set():
                    stage='проверка токена GET /me'
                    try:
                        profile=client.call('GET','me')
                        if isinstance(profile.get('username'),str):
                            api.max_app_username=profile['username'].strip().lstrip('@')
                        stage='подписка Webhook'
                        register(client,url,secret)
                        logging.info('Подписка MAX Webhook зарегистрирована и подтверждена')
                        try:
                            from trainer.menu import configure_menu
                            configure_menu(client)
                            logging.info('Меню команд MAX обновлено: /start — приветствие и меню')
                        except APIError as exc:
                            logging.warning('Меню команд MAX пока не обновлено (%s); /start работает вручную',exc)
                        return
                    except Exception as exc:
                        logging.warning('Регистрация MAX Webhook не завершена: %s (%s); повтор через 60 секунд',stage,str(exc) if isinstance(exc,APIError) else type(exc).__name__)
                    stop.wait(60)
            threading.Thread(target=subscribe,name='max-subscribe',daemon=True).start()
    if os.getenv('LIBRARY_SYNC','1')=='1':
        threading.Thread(target=library.sync,name='library-index',daemon=True).start()
    from trainer.news import News
    if os.getenv('NEWS_SYNC','1')=='1':threading.Thread(target=News(path,web_search,max_api=api if platform=='max' else None).run,args=(stop,),name='news-cache',daemon=True).start()
    from trainer.monthly import ExamScheduler
    if os.getenv('EXAM_NOTIFICATIONS','1')=='1':threading.Thread(target=ExamScheduler(path,api).run,args=(stop,),name='monthly-exams',daemon=True).start()
    logging.info('ТН Обучение 8.0.1: профиль, экзамен 10 вопросов / 15 минут, повторение тем и поиск')
    try:
        while not stop.is_set():
            heartbeat[0]=time.monotonic()
            try:
                if mode=='webhook':
                    inbox.changed.clear()
                    pending=inbox.take()
                    if not pending:
                        inbox.changed.wait(0.1);continue
                    event_id,event=pending
                    try:
                        dispatch(app,api,event,platform,event_id=event_id)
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
        store.close()

if __name__=='__main__':
    main()
