"""Resolve hosting variables without requiring a preconfigured human owner ID."""
import os
import re
from dataclasses import dataclass,field

class ConfigError(ValueError):
    pass

def clean(value):
    value=str(value or '').strip()
    if len(value)>=2 and value[0]==value[-1] and value[0] in ('"',"'"):
        value=value[1:-1].strip()
    return value

@dataclass(frozen=True)
class Runtime:
    platform:str
    mode:str
    token:str=field(repr=False)
    token_variable:str
    admins:frozenset
    notices:tuple

def resolve(environ=None):
    env=os.environ if environ is None else environ
    names={'max':'max','макс':'max','мах':'max','telegram':'telegram','tg':'telegram','телеграм':'telegram'}
    explicit=clean(env.get('PLATFORM')).lower()
    template=clean(env.get('TEMPLATE')).lower()
    notices=[]
    if explicit:
        if explicit not in names:
            raise ConfigError('В PLATFORM укажите max или telegram.')
        platform=names[explicit]
    else:
        parts=re.split(r'[-_: ]+',template)
        if any(p in ('telegram','tg') for p in parts): platform='telegram'
        elif any(p=='max' for p in parts): platform='max'
        elif clean(env.get('MAX_BOT_TOKEN')) or clean(env.get('MAX_TOKEN')): platform='max'
        elif clean(env.get('TELEGRAM_BOT_TOKEN')): platform='telegram'
        elif ':' in clean(env.get('BOT_TOKEN')): platform='telegram'
        else: platform='max'
    aliases=('BOT_TOKEN','MAX_BOT_TOKEN','MAX_TOKEN','TOKEN') if platform=='max' else ('BOT_TOKEN','TELEGRAM_BOT_TOKEN','TELEGRAM_TOKEN','TOKEN')
    available=[(name,clean(env.get(name))) for name in aliases if clean(env.get(name))]
    if not available:
        raise ConfigError('Не найден токен бота. В Bothost заполните поле Bot Token (или переменную BOT_TOKEN) и пересоберите/перезапустите проект.')
    token_variable,token=available[0]
    if len({value for _,value in available})>1:
        notices.append('Обнаружено несколько разных токенов; используется переменная '+token_variable+'.')
    mode=clean(env.get('MODE')).lower() or ('webhook' if platform=='max' else 'polling')
    if mode not in ('webhook','polling') or (platform!='max' and mode=='webhook'):
        raise ConfigError('Для MAX используйте MODE=webhook; MODE=polling доступен для тестирования и Telegram.')
    raw=clean(env.get('ADMIN_IDS')) or clean(env.get('MAX_ADMIN_IDS') if platform=='max' else env.get('TELEGRAM_ADMIN_IDS')) or clean(env.get('ADMIN_ID'))
    admins=set();invalid=False
    for value in re.split(r'[,;\s]+',raw):
        if not value or value=='0': continue
        if re.fullmatch(r'[1-9][0-9]{0,19}',value): admins.add(value)
        else: invalid=True
    if invalid:
        notices.append('Некорректные элементы ADMIN_IDS пропущены; нужны числовые ID пользователей мессенджера.')
    if not admins:
        notices.append('Бот запускается без назначенного администратора. Команда /id доступна; полученный ID можно указать в ADMIN_IDS позже.')
    return Runtime(platform,mode,token,token_variable,frozenset(admins),tuple(notices))
