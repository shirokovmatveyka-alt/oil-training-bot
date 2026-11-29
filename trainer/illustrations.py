"""Original educational schematics; no third-party photos or company branding."""
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from .catalog import ROOT

FONT=ROOT/'assets/fonts/DejaVuSans.ttf'
COLORS={'flow':'#13a68b','power':'#e0a52e','dispatch':'#5089ea','mechanics':'#8665ce','signal':'#1e9fb5','estimate':'#cc824c','economics':'#569648','construction':'#c46e5b','safety':'#d56274','quality':'#647ed2'}

def font(n):
    return ImageFont.truetype(str(FONT),n)

def wrap(draw,text,width,size):
    lines=[];line=''
    for word in text.split():
        test=(line+' '+word).strip()
        if draw.textlength(test,font=font(size))>width and line:
            lines.append(line);line=word
        else:
            line=test
    return lines+[line] if line else lines

def render(q,topic,department,target=None):
    target=Path(target or ROOT/q['image'])
    target.parent.mkdir(parents=True,exist_ok=True)
    img=Image.new('RGB',(1200,840),'#f1f5fa');d=ImageDraw.Draw(img)
    color=COLORS.get(topic['kind'],'#13a68b')
    d.rounded_rectangle((30,25,1170,815),radius=28,fill='white')
    d.rounded_rectangle((30,25,1170,130),radius=28,fill='#102c46')
    title=re.sub(r'^[^А-ЯA-Z]+','',department['name'])
    d.text((65,48),'ПРАКТИКА · НЕФТЬ И НЕФТЕПРОДУКТЫ',font=font(17),fill='#8ed6ce')
    d.text((65,78),title[:60],font=font(26),fill='white')
    d.text((65,155),topic['title'],font=font(29),fill='#102c46')
    # A schematic appropriate to each discipline, with explicitly qualitative axes.
    kind=topic['kind']
    if kind in ('flow','mechanics'):
        d.line((120,320,1080,320),fill=color,width=14)
        for x,label in [(190,'ВХОД'),(590,'АГРЕГАТ'),(980,'ВЫХОД')]:
            d.ellipse((x-42,278,x+42,362),fill='white',outline=color,width=6)
            if x==590:
                d.polygon([(x-18,295),(x+24,320),(x-18,345)],fill=color)
            d.text((x-65,385),label,font=font(18),fill='#385168')
        for x in (350,800):
            d.polygon([(x,311),(x+22,320),(x,329)],fill='#102c46')
        d.text((130,225),'СИСТЕМА',font=font(17),fill='#6b7e90')
        d.text((755,225),'ПАРАМЕТРЫ → СОСТОЯНИЕ',font=font(17),fill='#6b7e90')
    elif kind in ('power','signal','dispatch','economics'):
        d.line((125,410,1090,410),fill='#9fb0bf',width=2)
        d.line((125,220,125,410),fill='#9fb0bf',width=2)
        if kind=='economics':
            for i,h in enumerate([80,125,100,160,135,175]):
                x=200+i*135
                d.rounded_rectangle((x,410-h,x+72,410),radius=5,fill=color)
        else:
            values=[(145,360),(270,348),(395,280),(520,275),(645,310),(770,262),(895,255),(1060,235)]
            d.line(values,fill=color,width=6)
            for x,y in values:
                d.ellipse((x-5,y-5,x+5,y+5),fill=color)
        d.text((150,222),'КАЧЕСТВЕННЫЙ ПРИМЕР',font=font(17),fill='#6b7e90')
        d.text((860,425),'ПЕРИОД / РЕЖИМ',font=font(17),fill='#6b7e90')
    elif kind=='construction':
        for i in range(4):
            y=230+i*45;x=140+i*170
            d.rounded_rectangle((x,y,x+300,y+25),radius=6,fill=color)
        d.text((770,430),'СВЯЗИ · РЕСУРСЫ · СРОКИ',font=font(17),fill='#6b7e90')
    else:
        labels=['ИСХОДНЫЕ ДАННЫЕ','ПРОЦЕСС','ПРОВЕРКА','РЕЗУЛЬТАТ'] if kind in ('quality','estimate') else ['ПРИЧИНА','СОБЫТИЕ','БАРЬЕР','ПОСЛЕДСТВИЯ']
        for i,label in enumerate(labels):
            x=80+i*275
            d.rounded_rectangle((x,275,x+225,370),radius=14,fill='#f1f5fa',outline=color,width=3)
            for j,line in enumerate(wrap(d,label,205,16)):
                d.text((x+12,307+j*22),line,font=font(16),fill='#102c46')
            if i<3:
                d.line((x+230,322,x+267,322),fill=color,width=3)
                d.polygon([(x+257,316),(x+267,322),(x+257,328)],fill=color)
    d.line((65,477,1135,477),fill='#dce5ee',width=2)
    d.text((65,500),'РАЗБЕРИТЕ СИТУАЦИЮ',font=font(16),fill=color)
    lines=wrap(d,q['text'],1060,25)
    if len(lines)>5:
        lines=wrap(d,q['text'],1060,21);sz=21
    else:
        sz=25
    for i,line in enumerate(lines[:7]):
        d.text((65,537+i*(sz+10)),line,font=font(sz),fill='#102c46')
    d.text((65,760),'Учебная иллюстрация · условная схема, без масштаба',font=font(15),fill='#6b7e90')
    d.text((960,760),q['id'],font=font(14),fill='#6b7e90')
    img.save(target,optimize=True)
    return target
