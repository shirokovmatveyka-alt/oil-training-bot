"""Messenger identity comes only from authenticated events/initData, never profile forms."""
import hashlib
import hmac
import re
import time
from .study import Study, StudyError

def save_identity(store, uid, user, platform):
    if str(user.get('id',user.get('user_id',''))) != uid:
        return
    Study(store).ensure(uid)
    def field(name):
        value=user.get(name)
        return value[:140] if isinstance(value,str) else ''
    with store.db:
        store.db.execute('''INSERT INTO messenger_profiles(uid,platform,username,first_name,last_name,updated) VALUES(?,?,?,?,?,?)
            ON CONFLICT(uid) DO UPDATE SET platform=excluded.platform,username=excluded.username,first_name=excluded.first_name,last_name=excluded.last_name,updated=excluded.updated''',
            (uid,platform,field('username'),field('first_name') or field('name'),field('last_name'),time.time()))

def event_identity(store, uid, event, platform):
    if platform=='telegram':
        user=(event.get('callback_query') or event.get('message') or {}).get('from',{})
    else:
        user=event.get('user') or event.get('callback',{}).get('user') or event.get('message',{}).get('sender',{})
    save_identity(store,uid,user,platform)

def save_phone(store, uid, data, token, platform):
    if platform!='max':
        raise StudyError('Поделитесь номером через мини-приложение в MAX')
    phone=data.get('phone');stamp=data.get('authDate');given=data.get('hash')
    if not isinstance(phone,str) or not re.fullmatch(r'\+?\d{7,15}',phone) or not isinstance(given,str) or len(given)!=64:
        raise StudyError('MAX не подтвердил номер телефона')
    try:
        if isinstance(stamp,bool) or not str(stamp).isdigit():raise ValueError()
        numeric=int(stamp)
        seconds=numeric/1000 if numeric>=1000000000000 else numeric
        age=time.time()-seconds
    except (ValueError,TypeError): raise StudyError('Не удалось проверить время подтверждения') from None
    if not -30<=age<=300:
        raise StudyError('Подтверждение устарело. Поделитесь номером ещё раз')
    check=f'authDate={stamp}\nphone={phone.lstrip(chr(43))}\nuserId={uid}'
    expected=hmac.new(token.encode(),check.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,given):
        raise StudyError('Подпись номера телефона не прошла проверку MAX')
    with store.db:
        store.db.execute('''INSERT INTO messenger_profiles(uid,platform,phone,phone_consent,updated) VALUES(?,?,?,?,?)
            ON CONFLICT(uid) DO UPDATE SET phone=excluded.phone,phone_consent=excluded.phone_consent,updated=excluded.updated''',
            (uid,platform,phone,time.time(),time.time()))
    return {'ok':True,'phone':phone}
