#!/usr/bin/env python3
"""Optional local setup; Bothost supplies these settings through its panel."""
import getpass,os
from trainer.catalog import ROOT

def main():
    os.umask(0o077)
    if (ROOT/'.env').exists():raise SystemExit('.env уже существует; файл не изменён.')
    platform=input('Платформа max или telegram [max]: ').strip() or 'max'
    if platform not in ('max','telegram'):raise SystemExit('Неизвестная платформа')
    token=getpass.getpass('Токен бота (ввод скрыт): ').strip()
    if not token or any(c.isspace() for c in token):raise SystemExit('Некорректный токен')
    domain=input('HTTPS-домен приложения без пути: ').strip().removeprefix('https://').rstrip('/')
    if not domain or any(c in domain for c in '\r\n /'):raise SystemExit('Укажите доменное имя без пути')
    with (ROOT/'.env').open('x') as f:
        os.chmod(ROOT/'.env',0o600)
        f.write(f'PLATFORM={platform}\nBOT_TOKEN={token}\nDOMAIN={domain}\nPORT=3000\nMODE={"webhook" if platform=="max" else "polling"}\n')
    print('Готово. Запуск: python3 app.py. Команда /start открывает приветствие и меню.')

if __name__=='__main__':main()
