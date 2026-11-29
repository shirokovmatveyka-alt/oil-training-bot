#!/usr/bin/env python3
import getpass
import os
import secrets
import time
from trainer.adapters import APIError,normalize
from trainer.catalog import ROOT
from trainer.media import MediaAPI

def main():
    os.umask(0o077)
    if (ROOT/'.env').exists(): raise SystemExit('.env уже существует. Настройка его не перезаписывает.')
    platform=input('Платформа telegram или max [telegram]: ').strip() or 'telegram'
    if platform not in ('telegram','max'): raise SystemExit('Неизвестная платформа')
    token=getpass.getpass('Новый токен бота (ввод скрыт): ').strip()
    if not token or any(c.isspace() for c in token): raise SystemExit('Некорректный токен')
    ca=input('Путь доверенного CA-файла для MAX [Enter — системный]: ').strip() if platform=='max' else ''
    if any(c in ca for c in '\n\r'): raise SystemExit('Некорректный путь')
    api=MediaAPI(platform,token,ca)
    api.call('GET','getMe' if platform=='telegram' else 'me')
    uid=input('Ваш ID [Enter — получить через бота]: ').strip()
    if not uid:
        command='/setup '+secrets.token_hex(6)
        print('Отправьте своему боту в личном диалоге: '+command)
        marker=None;end=time.monotonic()+300
        while time.monotonic()<end and not uid:
            events,marker=api.updates(marker)
            for event in events:
                item=normalize(platform,event)
                if item and item[1]==command:
                    uid=item[0];break
    if not uid.isdigit(): raise SystemExit('ID не получен; конфигурация не сохранена')
    with (ROOT/'.env').open('x') as f:
        os.chmod(ROOT/'.env',0o600)
        f.write(f'PLATFORM={platform}\nBOT_TOKEN={token}\nADMIN_IDS={uid}\nCA_FILE={ca}\nQUESTION_FEED_URL=\nCONTENT_API_KEY=\nCONTENT_MODEL=\n')
    print('Готово. Запуск: python3 app.py. В боте: /start, меню администратора, пароль 0000.')

if __name__=='__main__':
    try: main()
    except APIError as e: raise SystemExit(str(e)) from None
