import json
import mimetypes
import secrets
import time
from pathlib import Path
from urllib.request import Request,urlopen,build_opener,HTTPSHandler,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from urllib.parse import urlparse
from .adapters import API,APIError,connection_error

def max_upload_url(url):
    parsed=urlparse(url)
    return (parsed.scheme=='https' and not parsed.username and not parsed.password
            and parsed.port in (None,443) and bool(parsed.hostname)
            and any(parsed.hostname.endswith('.'+d) for d in ('oneme.ru','max.ru','okcdn.ru','mycdn.me')))

class UploadRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not max_upload_url(newurl):raise APIError('MAX перенаправил загрузку на неподтверждённый адрес')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

class MediaAPI(API):
    def multipart(self,url,fields,file_field,path,auth=False):
        boundary='----Training'+secrets.token_hex(12)
        body=bytearray()
        for key,value in fields.items():
            body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        filename=Path(path).name
        mime=mimetypes.guess_type(filename)[0] or 'application/octet-stream'
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode())
        body.extend(Path(path).read_bytes());body.extend(f'\r\n--{boundary}--\r\n'.encode())
        headers={'Content-Type':'multipart/form-data; boundary='+boundary}
        if auth:
            headers['Authorization']=self.token
        try:
            request=Request(url,data=bytes(body),headers=headers,method='POST')
            if self.platform=='max':
                if not max_upload_url(url):raise APIError('Неожиданный домен загрузки MAX')
                response=build_opener(HTTPSHandler(context=self.context),UploadRedirect()).open(request,timeout=40)
            else:response=urlopen(request,context=self.context,timeout=40)
            with response as r:
                result=json.load(r)
        except (HTTPError,URLError,OSError,ValueError) as exc:
            raise APIError('Загрузка файла: '+connection_error(exc)) from None
        if not isinstance(result,dict):
            raise APIError('Загрузка файла: API вернул не JSON-объект')
        if result.get('ok') is False:
            raise APIError('API отклонил загрузку')
        return result
    def photo(self,uid,path,caption):
        wait=1.1-(time.monotonic()-self.last_send.get(uid,0))
        if wait>0:
            time.sleep(wait)
        if self.platform=='telegram':
            result=self.multipart('https://api.telegram.org/bot'+self.token+'/sendPhoto',{'chat_id':uid,'caption':caption[:900]},'photo',path)
        else:
            info=self.call('POST','uploads',{'type':'image'})
            parsed=urlparse(info['url'])
            if not max_upload_url(info['url']):
                raise APIError('Неожиданный домен загрузки MAX; проверьте документацию')
            uploaded=self.multipart(info['url'],{},'data',path)
            if uploaded.get('photos'):
                payload={'photos':uploaded['photos']}
            elif uploaded.get('token') or info.get('token'):
                payload={'token':uploaded.get('token') or info['token']}
            else:
                raise APIError('MAX не вернул токен изображения')
            result=None
            for pause in (1,2,4):
                time.sleep(pause)
                try:
                    result=self.call('POST','messages',{'user_id':uid},{'text':caption[:900],'attachments':[{'type':'image','payload':payload}]})
                    break
                except APIError:
                    if pause==4:
                        raise
        self.last_send[uid]=time.monotonic()
        return result
    def document(self,uid,path,caption):
        if self.platform=='telegram':
            return self.multipart('https://api.telegram.org/bot'+self.token+'/sendDocument',{'chat_id':uid,'caption':caption[:900]},'document',path)
        info=self.call('POST','uploads',{'type':'file'})
        parsed=urlparse(info['url'])
        if not max_upload_url(info['url']):
            raise APIError('Неожиданный домен загрузки MAX')
        uploaded=self.multipart(info['url'],{},'data',path)
        token=uploaded.get('token') or info.get('token')
        if not token:raise APIError('MAX не вернул токен файла')
        for pause in (1,2,4):
            time.sleep(pause)
            try:return self.call('POST','messages',{'user_id':uid},{'text':caption[:900],'attachments':[{'type':'file','payload':{'token':token}}]})
            except APIError:
                if pause==4:raise
    def remove_secret_message(self,event):
        try:
            if self.platform=='telegram':
                msg=event.get('message',{})
                if msg.get('message_id') and msg.get('chat',{}).get('type')=='private':
                    self.call('POST','deleteMessage',payload={'chat_id':msg['chat']['id'],'message_id':msg['message_id']})
            else:
                mid=event.get('message',{}).get('body',{}).get('mid')
                if mid:
                    self.call('DELETE','messages',{'message_id':mid})
        except APIError:
            pass
