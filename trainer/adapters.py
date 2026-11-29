"""Telegram and MAX HTTPS API, with private-dialog event normalization."""
import json
import logging
import socket
import ssl
import time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError,URLError
LOG=logging.getLogger('training')

class APIError(Exception):
    pass


def connection_error(exc):
    """Classify failures without logging URLs, credentials or remote response bodies."""
    if isinstance(exc, HTTPError):
        hints = {401: 'токен не принят API', 403: 'API запретил доступ',
                 429: 'превышен лимит запросов', 503: 'API временно недоступен'}
        return f'HTTP {exc.code}' + (': ' + hints[exc.code] if exc.code in hints else '')
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return 'TLS: не удалось проверить сертификат сервера API'
    if isinstance(reason, ssl.SSLError):
        return 'TLS: ошибка защищённого соединения с API'
    if isinstance(reason, socket.gaierror):
        return 'DNS: хостинг не смог определить адрес сервера API'
    if isinstance(reason, TimeoutError):
        return 'Тайм-аут: сервер API не ответил за отведённое время'
    if isinstance(reason, ConnectionRefusedError):
        return 'Сеть: сервер отклонил подключение к API'
    if isinstance(reason, (ValueError, UnicodeError)):
        return 'Ответ API не является корректным JSON'
    return 'Сеть: соединение с API прервано или недоступно'


class API:
    def __init__(self, platform, token, ca=''):
        self.platform, self.token = platform, token
        self.context = ssl.create_default_context()
        if platform == 'max':
            # Required by MAX for platform-api2.max.ru. Scope the extra root to
            # this client; retain normal root, hostname and expiry validation.
            root = Path(__file__).resolve().parent.parent / 'assets/certs/russian_trusted_root_ca.pem'
            self.context.load_verify_locations(cafile=str(root))
            LOG.info('MAX TLS: сертификат Минцифры загружен; проверка HTTPS включена (2.1.2)')
        if ca:
            self.context.load_verify_locations(cafile=ca)
        self.last_send = {}
        self.max_app_username = ''

    def application_button(self,uid):
        if self.platform=='telegram':
            return {'url':self.launch_url(uid)}
        if not self.max_app_username:
            profile=self.call('GET','me')
            username=profile.get('username')
            if not isinstance(username,str) or not username.strip():
                raise APIError('MAX не вернул публичное имя бота для открытия мини-приложения')
            self.max_app_username=username.strip().lstrip('@')
        # web_app is the bot's public username, NOT the HTTPS hosting URL.
        # MAX supplies signed initData when opening the registered mini app.
        return {'type':'open_app','web_app':self.max_app_username}

    def call(self, method, endpoint, params=None, payload=None):
        base = ('https://api.telegram.org/bot' + self.token if self.platform == 'telegram'
                else 'https://platform-api2.max.ru')
        url = base + '/' + endpoint
        if params:
            url += '?' + urlencode(params)
        req = Request(url, method=method, headers={'Content-Type': 'application/json',
                       **({'Authorization': self.token} if self.platform == 'max' else {})},
                      data=json.dumps(payload).encode() if payload is not None else None)
        try:
            timeout=3 if endpoint in ('answers','answerCallbackQuery') else 30 if endpoint in ('updates','getUpdates') else 15
            with urlopen(req, timeout=timeout, context=self.context) as response:
                result = json.load(response)
        except (HTTPError, URLError, OSError, ValueError) as exc:
            raise APIError(connection_error(exc)) from None
        if not isinstance(result, dict):
            raise APIError('Ответ API не является JSON-объектом')
        if result.get('ok') is False or result.get('success') is False:
            raise APIError('API отклонил запрос')
        return result.get('result') if self.platform == 'telegram' else result

    def send(self, uid, text, rows=None):
        wait = 0.04 - (time.monotonic() - self.last_send.get(uid, 0))
        if wait > 0:
            time.sleep(wait)
        if self.platform == 'telegram':
            payload = {'chat_id': uid, 'text': text}
            if rows:
                payload['reply_markup'] = {'inline_keyboard': [[{'text':t,**({'web_app':{'url':p['url']}} if isinstance(p,dict) else {'callback_data':p})} for t,p in row] for row in rows]}
            result = self.call('POST', 'sendMessage', payload=payload)
        else:
            payload = {'text': text}
            if rows:
                def button(text,value):
                    if isinstance(value,dict):
                        if value.get('type')=='open_app':
                            return {'type':'open_app','text':text,'web_app':value['web_app'],**({'payload':value['payload']} if value.get('payload') else {})}
                        return {'type':'link','text':text,'url':value['url']}
                    return {'type':'callback','text':text,'payload':value}
                payload['attachments'] = [{'type': 'inline_keyboard', 'payload': {'buttons': [[button(t,p) for t,p in row] for row in rows]}}]
            result = self.call('POST', 'messages', {'user_id': uid}, payload)
        self.last_send[uid] = time.monotonic()
        return result

    def ack(self, cid):
        if not cid:
            return
        try:
            if self.platform == 'telegram':
                self.call('POST', 'answerCallbackQuery', payload={'callback_query_id': cid})
            else:
                self.call('POST', 'answers', {'callback_id': cid}, {})
        except APIError:
            LOG.warning('Не удалось подтвердить кнопку')

    def updates(self, marker):
        if self.platform == 'telegram':
            params = {'timeout': 20, 'allowed_updates': json.dumps(['message', 'callback_query'])}
            if marker is not None:
                params['offset'] = marker
            events = self.call('GET', 'getUpdates', params)
            return events, max((e['update_id'] + 1 for e in events), default=marker)
        params = {'timeout': 20, 'types': 'bot_started,message_created,message_callback'}
        if marker is not None:
            params['marker'] = marker
        result = self.call('GET', 'updates', params)
        return result.get('updates', []), result.get('marker', marker)


def normalize(platform, event):
    if platform == 'telegram':
        cb = event.get('callback_query')
        msg = (cb.get('message', {}) if cb else event.get('message', {}))
        if msg.get('chat', {}).get('type') != 'private':
            return None
        user = (cb or msg).get('from', {})
        text = cb.get('data', '') if cb else msg.get('text', '')
        return str(user.get('id', '')), text, cb.get('id') if cb else None
    kind = event.get('update_type')
    if kind == 'bot_started':
        return str(event['user']['user_id']), '/start', None
    msg = event.get('message', {})
    if msg.get('recipient', {}).get('chat_type') != 'dialog':
        return None
    if kind == 'message_callback':
        cb = event.get('callback', {})
        return str(cb.get('user', {}).get('user_id', '')), cb.get('payload', ''), cb.get('callback_id')
    if kind == 'message_created' and not msg.get('sender', {}).get('is_bot'):
        return str(msg.get('sender', {}).get('user_id', '')), (msg.get('body', {}).get('text') or ''), None
    return None
