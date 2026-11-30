'use strict';
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safeUrl=s=>{try{const u=new URL(s);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:'#'}catch{return '#'}};
const paths={home:'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z',tasks:'M9 4h6v3H9z M7 5H5v16h14V5h-2 M8 12h8 M8 16h5',book:'M12 5c-3-2-7-2-9 0v15c2-2 6-2 9 0 3-2 7-2 9 0V5c-2-2-6-2-9 0Z M12 5v15',progress:'M4 20V10 M10 20V4 M16 20v-7 M22 20V7',department:'M4 21V5h10v16 M14 10h6v11 M7 9h4 M7 13h4 M7 17h4',search:'M20 20l-5-5 M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0',check:'m5 12 4 4L19 6',plan:'M4 5h16 M4 12h10 M4 19h16 M18 10l3 2-3 2',exam:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M12 7v5l3 2',settings:'M9 3h6l1 3 3 1 2 5-2 5-3 1-1 3H9l-1-3-3-1-2-5 2-5 3-1Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',person:'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21v-3a8 8 0 0 1 16 0v3'};
const icon=n=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[n]||paths.book}"></path></svg>`;
const palette={blue:'#005aa9',teal:'#007f7a',slate:'#455e86',burgundy:'#9b2948'};
const defaults={mode:'light',palette:'blue',custom_color:'#005aa9',text_size:'normal'};
const state={page:'home',catalog:{departments:{},books:[]},me:null,lesson:null,feedback:null,topic:null,filter:'all',query:'',searchMode:'library',results:null,searchBusy:false,assignments:[],history:null,historyFilter:'all',resetTopic:null,exam:null,examList:null,pendingEntry:null,primarySelection:false,news:null,newsCategory:'all',examAnchor:null};
let busy=false,examBusy=false,sessionToken='',prefsQueue=Promise.resolve(),expiryRetry=0;
try{sessionToken=sessionStorage.getItem('tn-study-session')||''}catch{}
function toast(text){$('#toast').textContent=text;$('#toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').hidden=true,4500)}
async function api(path,body){
 const r=await fetch('/api/'+path,{method:body?'POST':'GET',credentials:'same-origin',headers:{...(body?{'Content-Type':'application/json','X-Study-Request':'1'}:{}),...(sessionToken?{'Authorization':'Study '+sessionToken}:{}),...(adminSession?{'X-Admin-Session':adminSession}:{})},body:body?JSON.stringify(body):undefined});
 let data;try{data=await r.json()}catch{throw Error('Сервер не ответил. Попробуйте ещё раз.')}
 if(!r.ok){if(r.status===403&&path.startsWith('admin/')&&path!=='admin/login')adminSession='';throw Error(data.error||'Не удалось выполнить действие')}return data;
}
function profile(){return state.me?.profile||{full_name:'',position:'',complete:false,preferences:defaults}}
function needUser(){if(state.me)return true;toast('Откройте обучение кнопкой в своём боте, чтобы сохранять прогресс.');return false}
function needProfile(){if(!needUser())return false;if(!state.me.primary_department){showDepartments(true);return false}if(profile().complete)return true;showProfile();return false}
function deptName(){return state.catalog.departments[state.me?.department]?.name||'Отдел ещё не выбран'}
function applyTheme(){
 const p={...defaults,...profile().preferences},dark=p.mode==='dark'||(p.mode==='system'&&matchMedia('(prefers-color-scheme: dark)').matches);
 const color=p.palette==='custom'?p.custom_color:palette[p.palette]||palette.blue;
 const rgb=[1,3,5].map(i=>parseInt(color.slice(i,i+2),16));
 const luminance=rgb.map(v=>v/255).map(v=>v<=0.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
 const onAccent=luminance>.179?'#102a43':'#ffffff';
 document.documentElement.dataset.theme=dark?'dark':'light';
 document.documentElement.style.colorScheme=dark?'only dark':'only light';
 const lum=rgb=>rgb.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
 let ink=rgb.slice();const surface=dark?.014:1;
 for(let i=0;i<20;i++){const l=lum(ink);if((Math.max(l,surface)+.05)/(Math.min(l,surface)+.05)>=4.5)break;ink=ink.map(v=>Math.round(dark?v+(255-v)*.15:v*.85))}
 document.documentElement.style.setProperty('--blue','#'+ink.map(v=>v.toString(16).padStart(2,'0')).join(''));
 document.documentElement.style.setProperty('--accent',color);
 document.documentElement.style.setProperty('--on-accent',onAccent);
 document.documentElement.style.setProperty('--hero-soft',onAccent==='#ffffff'?'#ffffffd9':'#102a43d9');
 document.documentElement.style.setProperty('--text-scale',({small:.95,normal:1,large:1.12})[p.text_size]||1);
 document.querySelector('meta[name="theme-color"]').content=dark?'#101b29':color;
}
function directionControl(){
 if(!state.me?.directions?.length)return '';
 const selected=state.me.directions.find(d=>d.id===state.me.direction);
 return `<button class="department-control direction-control" data-action="directions"><span class="icon-box">${icon('plan')}</span><span><span class="small-label">Направление деятельности</span><strong>${esc(selected?.title||'Все направления отдела')}</strong><small>${selected?(selected.count?selected.count+' заданий':'Банк вопросов наполняется'):'Учебные темы вашего отдела'}</small></span><span class="change">Изменить</span></button>`;
}
function showDirections(){
 if(!needProfile())return;
 $('#direction-department').textContent=deptName();
 $('#direction-list').innerHTML=[{id:'',title:'Все направления отдела',count:null},...state.me.directions].map(d=>`<button class="dept-item direction-item ${state.me.direction===d.id||(!state.me.direction&&!d.id)?'selected':''}" data-direction-value="${esc(d.id)}" aria-pressed="${Boolean(state.me.direction===d.id||(!state.me.direction&&!d.id))}"><span class="icon-box">${icon(d.id?'plan':'department')}</span><span><strong>${esc(d.title)}</strong><small>${d.count===null?'Полный учебный план отдела':d.count?'Заданий: '+d.count:'Банк вопросов наполняется'}</small></span><span class="selection-dot" aria-hidden="true"></span></button>`).join('');
 $('#directions').showModal();
}
function deptControl(){return `<button class="department-control" data-action="departments"><span class="icon-box">${icon('department')}</span><span><span class="small-label">Мой отдел</span><strong>${esc(deptName())}</strong></span><span class="change">Изменить</span></button>`}
function topicList(){
 const topics=state.me?.topics||[];
 if(!topics.length&&state.me?.direction)return '<div class="empty">В направлении пока нет заданий. Выберите другое направление или все темы отдела.</div>';
 return topics.length?topics.map(t=>`<article class="topic-row"><button class="topic" data-topic="${esc(t.id)}"><span class="icon-box">${icon(t.done===t.total&&t.total?'check':'book')}</span><span class="topic-body"><h3>${esc(t.title)}</h3><small>${t.done===t.total&&t.total?'Тема разобрана':'Задания с разбором'}</small><span class="track"><span style="width:${t.total?t.done*100/t.total:0}%"></span></span></span><span class="count">${t.done} / ${t.total}</span></button>${t.done?`<button class="repeat-button" data-repeat="${esc(t.id)}">Пройти заново</button>`:''}</article>`).join(''):`<div class="empty"><p>Выберите отдел — здесь появятся темы и задания.</p><button class="primary" data-action="departments">Выбрать отдел</button></div>`;
}
function searchForm(){return `<form id="search-form" class="search-box"><input id="search-input" type="search" maxlength="180" aria-label="Поиск" placeholder="Например, кавитация или себестоимость" value="${esc(state.query)}"><button aria-label="Найти" ${state.searchBusy?'disabled':''}>${icon('search')}</button></form>`}
function searchModes(){return `<div class="segmented" aria-label="Где искать"><button data-search-mode="library" class="${state.searchMode==='library'?'active':''}">В литературе</button><button data-search-mode="web" class="${state.searchMode==='web'?'active':''}">В интернете</button></div>`}
function bookList(){return state.catalog.books.filter(b=>state.filter==='all'||b.departments.includes(state.me?.department)).map(b=>`<article class="card book"><div class="book-cover">${icon('book')}</div><div class="book-content"><span class="eyebrow">${esc(b.university)}</span><h3>${esc(b.title)}</h3><p>${esc(b.authors||'')} ${b.year?'· '+b.year:''}</p><p>${b.indexed_pages?'Поиск по тексту · '+b.indexed_pages+' стр.':b.download_url?'Подготавливается поиск по тексту':'Каталог вуза'}</p><a href="${esc(safeUrl(b.url))}" target="_blank" rel="noopener noreferrer">Открыть источник</a></div></article>`).join('')||'<div class="empty">Для отдела пока нет отдельного учебника. Выберите «Все книги».</div>'}
function personCard(){return `<div class="card person-card"><span class="icon-box">${icon('person')}</span><div><h3>${esc(profile().full_name||'Ваш профиль')}</h3><p>${esc(profile().position||'Заполните ФИО и должность')}</p></div><button class="text-button" data-action="edit-profile">Изменить</button></div>`}
let lastRenderedPage='';
function render(){
 const pageChanged=state.page!==lastRenderedPage;lastRenderedPage=state.page;
 applyTheme();const m=state.me;let html='';
 $('#header-profile').innerHTML=`<span><strong>${esc(profile().full_name||'Ваш профиль')}</strong><small>${esc(profile().position||'ФИО и должность')}</small></span>${icon('settings')}`;
 if(state.page==='home')html=`<section class="hero ${!m?'no-profile':''}"><div><span class="eyebrow">ТН · ОБУЧЕНИЕ</span><h1>Знания, которые работают</h1><p>Учитесь в своём темпе</p><button class="white-button" data-action="lesson">${m?.has_active?'Продолжить занятие':'Начать обучение'}</button></div>${m?`<div class="progress-ring" style="--progress:${m.percent}%"><div class="ring-inner"><strong>${m.percent}%</strong><span>мой прогресс</span></div></div>`:''}</section>${deptControl()}${directionControl()}<div class="section-heading"><h2>Ваше обучение</h2></div><div class="grid">${[['tasks','tasks','Практические задания','Новые вопросы и повторение тем'],['exam','exam','Экзамен','10 вопросов · 15 минут'],['book','library','Литература и поиск','Учебники и поиск в интернете'],['progress','progress','Мой прогресс','Результаты и освоенные темы'],['book','news','Новости и Транснефть ТВ','Компания, видео и нефтегазовая отрасль']].map(([i,page,title,sub])=>`<button class="card action-card" data-page="${page}"><span class="icon-box">${icon(i)}</span><span><h3>${title}</h3><p>${sub}</p></span></button>`).join('')}</div><div class="section-heading"><h2>Найти ответ</h2></div>${searchModes()}${searchForm()}<div class="chips">${['Кавитация','Потери напора','Затраты'].map(t=>`<button class="chip" data-search="${t}">${t}</button>`).join('')}</div>`;
 if(state.page==='tasks')html=`<span class="eyebrow">ПЛАН ОБУЧЕНИЯ</span><h1>Ваши задания</h1><p class="page-subtitle">Изучайте новое и возвращайтесь к разобранным темам.</p>${deptControl()}${directionControl()}${m?.department?`<button class="primary full" data-action="lesson">${m.has_active?'Продолжить занятие':'Начать 5 заданий'}</button>`:''}<div class="section-heading"><h2>Темы отдела</h2><span>${m?.done||0} / ${m?.total||0}</span></div>${topicList()}`;
 if(state.page==='library')html=`<span class="eyebrow">ИСТОЧНИКИ И ОТВЕТЫ</span><h1>Поиск</h1><p class="page-subtitle">Выберите литературу или интернет. У каждого результата есть ссылка на источник.</p>${searchModes()}${searchForm()}${state.searchMode==='library'?`<div class="chips"><button class="chip ${state.filter==='all'?'active':''}" data-filter="all">Все книги</button><button class="chip ${state.filter==='department'?'active':''}" data-filter="department">Мой отдел</button></div>`:''}${state.results!==null?`<div class="section-heading"><h2>Результаты</h2><button class="text-button" data-action="clear-search">Сбросить</button></div>${state.searchBusy?'<div class="loading">Ищем…</div>':state.results.length?state.results.map(r=>`<article class="card search-result"><span class="badge">${r.kind==='web'?esc(r.domain):r.page?'Страница '+r.page:'Карточка книги'}</span><h3>${esc(r.title)}</h3><p>${esc(r.snippet)}</p><a href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener noreferrer">Открыть источник</a></article>`).join(''):`<div class="empty">${esc(state.searchError||'Ничего не найдено. Попробуйте более короткий запрос.')}</div>`}`:state.searchMode==='library'?`<div class="section-heading"><h2>На вашей полке</h2><span>${state.catalog.books.length} источников</span></div>${bookList()}`:'<div class="empty">Введите вопрос или термин. Поиск Яндекса покажет найденные страницы и краткие фрагменты.</div>'}`;
 if(state.page==='progress')html=`<span class="eyebrow">ЛИЧНЫЙ РЕЗУЛЬТАТ</span><h1>Мой прогресс</h1><button class="card leaderboard-entry" data-community="leaderboard"><span class="icon-box">${icon('progress')}</span><span><strong>ТОП участников</strong><small>Места, баллы и достижения</small></span><span>→</span></button>${personCard()}${deptControl()}<div class="stats"><button class="card stat" data-history="all"><strong>${m?.answered||0}</strong><span>заданий разобрано</span><small>Посмотреть →</small></button><button class="card stat" data-history="first"><strong>${m?.accuracy||0}%</strong><span>с первого раза</span><small>Ответы и ошибки →</small></button><button class="card stat" data-history="exams"><strong>${m?.exams_completed||0}</strong><span>экзаменов завершено</span><small>Результаты →</small></button></div><div class="card points-card"><span class="eyebrow">РЕЙТИНГОВЫЕ БАЛЛЫ</span><h2>${m?.rating?.total||0}</h2><p>Задания: ${m?.rating?.practice||0} · Экзамены: ${m?.rating?.exam||0}</p><details><summary>Как начисляются баллы</summary><p>${esc(m?.rating?.rules||'')}</p></details></div><div class="card"><h3>${esc(deptName())}</h3><p class="page-subtitle">${m?.done||0} из ${m?.total||0} заданий · ${m?.percent||0}%</p><div class="track"><span style="width:${m?.percent||0}%"></span></div><p class="notice">Повтор темы сбрасывает её текущий прогресс после подтверждения. История попыток и лучшие рейтинговые баллы сохраняются.</p></div><div class="section-heading"><h2>По темам</h2></div>${topicList()}`;
 if(state.page==='history')html=historyView();
 if(state.page==='leaderboard')html=leaderboardView();
 if(state.page==='public-profile')html=publicProfileView();
 if(state.page==='settings')html=settingsView();
 if(state.page==='admin')html=administratorView();
 if(state.page==='news')html=newsView();
 if(state.page==='exam')html=examView();
 if(!m)html+='<div class="empty">Откройте это приложение кнопкой «Открыть обучение» в чате с ботом, чтобы начать задания и сохранять результаты.</div>';
 $('#main').innerHTML=html;
 if(pageChanged&&!matchMedia('(prefers-reduced-motion: reduce)').matches){const main=$('#main');main.getAnimations?.().forEach(a=>a.cancel());main.animate?.([{opacity:0,transform:'translateY(10px)'},{opacity:1,transform:'translateY(0)'}],{duration:280,easing:'cubic-bezier(.2,.75,.25,1)'});}
 $('#nav').innerHTML=[['home','Главная'],['tasks','Задания'],['exam','Экзамен'],['library','Поиск'],['news','Новости'],['progress','Прогресс']].map(([page,title])=>`<button class="${state.page===page||(['history','leaderboard','public-profile'].includes(state.page)&&page==='progress')?'active':''}" data-page="${page}" ${state.page===page||(['history','leaderboard','public-profile'].includes(state.page)&&page==='progress')?'aria-current="page"':''}>${icon(page==='library'?'search':page)}<span>${title}</span></button>`).join('');
 tickExam();scheduleLeaderboardRefresh();
}
function newsView(){
 const n=state.news,running=n?.refresh?.state==='running'||state.newsRequest;return `<span class="eyebrow">КОМПАНИЯ И ОТРАСЛЬ</span><h1>Новости</h1><div class="chips">${[['all','Для вас'],['company','Транснефть'],['tv','Транснефть ТВ'],['industry','Нефть и газ']].map(([v,t])=>`<button class="chip ${state.newsCategory===v?'active':''}" data-news-category="${v}">${t}${v!=='all'&&n?.counts?' · '+n.counts[v]:''}</button>`).join('')}</div><p class="notice" id="news-refresh-status">${running?'Обновляем источники…':n?.updated?'Лента обновлена '+formatDate(n.updated)+' МСК':'Загружаем публикации из источников'} · <button class="text-button" data-action="refresh-news" ${running?'disabled':''}>${running?'Обновляем…':'Обновить'}</button></p>${n?.refresh?.state==='partial'?`<p class="notice">${esc(Object.values(n.refresh.errors||{}).join('. '))}</p>`:''}<p class="notice">Публикаций: ${n?.total||0} · Если свежих материалов мало, добавляем доступные архивные публикации</p>${n?.items.length?n.items.map(r=>`<article class="card news-card"><div class="news-card-heading"><span class="news-mark">${r.category==='tv'?'▶':'ТЭК'}</span><span><span class="eyebrow">${esc(r.source)}</span><small>${r.published?(r.provider==='max'?'Опубликовано: ':'Обновление источника: ')+formatDate(r.published)+' МСК':'Дата публикации не передана источником'}</small></span></div><h2>${esc(r.title)}</h2><small>${r.provider==='max'?'Публикация канала MAX':'Фрагмент поиска Яндекса'}</small><p>${esc(r.snippet)}</p><a href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener noreferrer">Читать публикацию →</a></article>`).join(''):`<div class="empty">${n?.configured?'Свежие публикации ещё не получены. Лента обновляется в фоне.':'Лента пока не подключена: требуется ключ Yandex Search API в настройках хостинга.'}</div>`}<div class="quiz-footer">${n?.offset?`<button class="secondary" data-news-offset="${Math.max(0,n.offset-20)}">Назад</button>`:''}${n&&n.offset+20<n.total?`<button class="primary" data-news-offset="${n.offset+20}">Ещё новости</button>`:''}</div>`;
}
let newsPollTimer;
async function refreshNews(){
 if(state.newsRequest)return;state.newsRequest=true;render();
 try{const status=await api('news/refresh',{});state.news=await api('news',{category:state.newsCategory});state.news.refresh=status;if(status.state!=='running')toast(status.retry_after?'Лента недавно обновлялась. Показаны последние данные':'Лента обновлена')}
 finally{state.newsRequest=false;render()}
 if(state.news?.refresh?.state==='running')scheduleNewsPoll();
}
function scheduleNewsPoll(){clearTimeout(newsPollTimer);newsPollTimer=setTimeout(async()=>{if(state.page!=='news')return;try{state.news=await api('news',{category:state.newsCategory});render();if(state.news.refresh.state==='running')scheduleNewsPoll();else toast(state.news.refresh.state==='partial'?'Лента обновлена. Часть источников недоступна':'Лента обновлена')}catch(err){toast(err.message)}},1500)}
function settingsView(){
 const p={...defaults,...profile().preferences};
 return `<span class="eyebrow">ПРОФИЛЬ И ОФОРМЛЕНИЕ</span><h1>Настройки</h1>${personCard()}<section class="card"><h2>Основной отдел</h2><p>${esc(state.catalog.departments[state.me?.primary_department]?.name||'Не выбран')}</p><p>Ежемесячный экзамен назначается по основному отделу. Его смена повлияет на следующее назначение; текущий экзамен и попытки сохраняются.</p><button class="secondary" data-action="primary-department">Выбрать основной отдел</button></section><section class="card"><h2>Контактный номер</h2><p>${esc(state.me?.phone||'Номер не предоставлен')}</p><p>По желанию поделитесь номером MAX. Его увидит администратор обучения.</p><button class="secondary" data-action="share-phone">${state.me?.phone?'Обновить номер':'Поделиться номером'}</button></section><section class="card settings-card"><h2>Тема интерфейса</h2><div class="segmented">${[['light','Светлая'],['dark','Тёмная'],['system','Как на устройстве']].map(([v,t])=>`<button data-mode="${v}" class="${p.mode===v?'active':''}" aria-pressed="${p.mode===v}">${t}</button>`).join('')}</div><h3>Цветовая палитра</h3><div class="palette-options">${Object.entries(palette).map(([id,color])=>`<button data-palette="${id}" style="--swatch:${color}" class="swatch ${p.palette===id?'selected':''}" aria-label="${({blue:'Синяя',teal:'Бирюзовая',slate:'Серо-синяя',burgundy:'Бордовая'})[id]} палитра" aria-pressed="${p.palette===id}">${p.palette===id?icon('check'):''}</button>`).join('')}</div><div class="color-field"><label for="custom-color">Свой акцентный цвет</label><input id="custom-color" type="color" value="${esc(p.custom_color)}"><input id="custom-color-text" type="text" aria-label="Код цвета" maxlength="7" pattern="#[0-9a-fA-F]{6}" value="${esc(p.custom_color)}"><button class="secondary" data-action="apply-color">Применить цвет</button></div><h3>Размер текста</h3><div class="segmented">${[['small','Меньше'],['normal','Обычный'],['large','Крупнее']].map(([v,t])=>`<button data-text-size="${v}" class="${p.text_size===v?'active':''}" aria-pressed="${p.text_size===v}">${t}</button>`).join('')}</div><p class="notice">Настройки сохраняются в вашем профиле и применяются при следующем входе.</p><button class="secondary" data-action="reset-preferences">Стандартное оформление</button></section>${state.me?.is_admin?'<button class="card admin-entry" data-admin="open">'+icon('settings')+'<span><strong>Администратор</strong><small>Участники, статистика и Excel</small></span><span>→</span></button>':''}`;
}
function examView(){
 const e=state.exam;
 const title=`<span class="eyebrow">ПРОВЕРКА ЗНАНИЙ</span><h1>Экзамен</h1>`;
 if(!e?.exists||e.status!=='active')return title+monthlyExamView();
 const q=e.question;
 return title+`<div class="exam-bar"><span>Отвечено ${e.answered} из ${e.count}</span><strong id="exam-timer" role="timer" aria-label="Осталось времени">15:00</strong></div><div class="exam-numbers" aria-label="Вопросы экзамена">${Array.from({length:e.count},(_,i)=>`<button data-exam-index="${i}" class="${i===e.index?'active':''} ${e.selected_indices.includes(i)?'answered':''}" aria-label="Вопрос ${i+1}${e.selected_indices.includes(i)?', ответ выбран':''}" ${i===e.index?'aria-current="step"':''}>${i+1}</button>`).join('')}</div><article class="card"><span class="eyebrow">ВОПРОС ${e.index+1} ИЗ ${e.count}</span><h2 class="quiz-question">${esc(q.text)}</h2>${q.image?`<img class="quiz-image" src="${esc(q.image)}" alt="Схема из источника">`:''}<div class="options">${q.options.map((o,i)=>`<button class="option ${q.selected===i?'selected':''}" data-exam-answer="${i}" aria-pressed="${q.selected===i}"><span>${i+1}</span>${esc(o)}</button>`).join('')}</div><div class="quiz-footer"><button class="secondary" data-exam-index="${e.index-1}" ${e.index===0?'disabled':''}>Предыдущий</button><button class="primary" data-exam-index="${e.index+1}" ${e.index===e.count-1?'disabled':''}>Следующий</button></div></article><button class="secondary full finish-exam" data-action="finish-exam">Завершить экзамен</button><p class="notice">Ответы сохраняются автоматически. После завершения появятся результат и доступные попытки.</p>`;
}

function formatDate(ts){return ts?new Date(ts*1000).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short',timeZone:'Europe/Moscow'}):'До обновления'}
function scoreLabel(score){return score===2?'Верно с первого раза':score===1?'Верно после подсказки':'Ошибка'}
function assignmentView(){return ''}
function periodName(value){const [year,month]=value.split('-').map(Number);return new Date(Date.UTC(year,month-1,1)).toLocaleDateString('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'})}
function monthlyExamView(){
 const list=state.examList;
 return `<p class="page-subtitle">Один экзамен в месяц по основному отделу · до 3 попыток · зачёт от 7/10</p><p class="notice">Следующее назначение: ${formatDate(list?.next_assignment_at)} МСК</p>${list?.items.length?list.items.map(a=>`<section class="card monthly-exam ${a.status}"><span class="eyebrow">${esc(periodName(a.period))}${a.legacy?' · Архив прежней версии':''}</span><h2>${esc(state.catalog.departments[a.department]?.name||'')}</h2><strong class="exam-status">${({passed:'Сдан',pending:a.attempts.some(t=>t.status!=='active')?'Незачёт · доступна пересдача':'Экзамен назначен',unstarted:'Не приступал',active:'В процессе',failed:'Не сдан'})[a.status]}</strong><p>Срок: ${formatDate(a.due)} МСК</p>${a.attempts.map(t=>`<div class="exam-attempt"><span>Попытка ${t.number}<small>${formatDate(t.started)} МСК</small></span><strong>${t.score===null?'В процессе':t.score+'/'+t.count}<small>${t.score===null?'':t.score>=7?'Зачёт':'Незачёт'}</small></strong></div>`).join('')}${a.active_attempt?`<button class="primary full" data-resume-exam="${esc(a.active_attempt)}">Продолжить экзамен</button>`:a.can_retake?`<p>Осталось попыток: ${a.attempts_left}</p><button class="primary full" data-start-assignment="${esc(a.id)}">${a.attempts.length?'Пересдача':'Начать экзамен'}</button>`:a.status==='passed'?'<p>Экзамен сдан. Повторная сдача не требуется.</p>':a.legacy?'<p>Архив прежней версии. Пересдача недоступна.</p>':a.status==='unstarted'?'<p>Срок назначения завершён. Попыток не было.</p>':'<p class="exam-failed-text">'+(a.attempts_left===0?'Три попытки использованы':'Период сдачи завершён')+'</p>'}</section>`).join(''):'<div class="empty">Выберите основной отдел — экзамен будет назначен автоматически.</div>'}`;
}
function historyView(){
 const h=state.history;return `<span class="eyebrow">ПОДРОБНЫЕ РЕЗУЛЬТАТЫ</span><h1>История обучения</h1><div class="chips">${[['all','Разобрано'],['first','С первого раза'],['errors','С ошибками'],['exams','Экзамены'],['archive','Архив попыток']].map(([id,title])=>`<button class="chip ${state.historyFilter===id?'active':''}" data-history="${id}">${title}</button>`).join('')}</div><p class="page-subtitle">Записей: ${h?.total||0}${state.historyFilter==='archive'?' · Последние попытки по каждому вопросу, включая сброшенные темы':''}</p>${!h?.items?.length?'<div class="empty">Здесь появятся ваши результаты. Начните занятие или экзамен.</div>':h.items.map(r=>state.historyFilter==='exams'?`<button class="card history-row" data-history-exam="${esc(r.id)}"><span><span class="badge">${r.score>=7?'Сдан':'Не сдан'}</span><h3>${esc(state.catalog.departments[r.department]?.name||'')}</h3><small>${formatDate(r.started)} · ${r.status==='expired'?'Время истекло':'Завершён'}</small></span><strong>${r.score}/${r.count} →</strong></button>`:`<button class="card history-row" data-history-question="${esc(r.qid)}"><span><span class="badge ${(r.current_score??r.score)===2?'success':'failure'}">${scoreLabel(r.current_score??r.score)}</span><h3>${esc(r.text)}</h3><small>${esc(state.me.topics.find(t=>t.id===r.topic)?.title||r.topic)}${!r.current?' · В архиве после сброса':''}</small></span><span aria-hidden="true">→</span></button>`).join('')}<div class="history-pagination">${h?.offset?`<button class="secondary" data-history-offset="${Math.max(0,h.offset-20)}">Назад</button>`:''}${h&&h.offset+20<h.total?`<button class="primary" data-history-offset="${h.offset+20}">Далее</button>`:''}</div>`;
}
async function openHistory(filter,offset=0){if(!needProfile())return;state.historyFilter=filter;state.history=await api('history',{filter,offset});state.page='history';render();scrollTo(0,0)}
function showHistoryQuestion(q){
 $('#history-detail-content').innerHTML=`<div class="sheet-head"><span class="eyebrow">РАЗБОР ЗАДАНИЯ</span><button class="icon-button" data-action="close-history-detail" aria-label="Закрыть разбор">×</button></div><h2>${esc(q.text)}</h2><div class="feedback"><strong>Правильный ответ: ${esc(q.correct_text)}</strong><p>${esc(q.explanation)}</p></div>${sourceLinks(q.source_refs)}<h3>Ваши попытки</h3>${q.attempts.length?q.attempts.map(a=>`<div class="attempt-line"><strong>${scoreLabel(a.score)}</strong><small>${formatDate(a.at)}</small><p>${a.first_wrong?'Первый ответ: '+esc(a.first_wrong)+'<br>':''}${a.selected?'Итоговый ответ: '+esc(a.selected):'Текст выбранного ответа в прежней версии не сохранялся'}</p></div>`).join(''):`<p>${scoreLabel(q.legacy_score)} · Результат перенесён из прежней версии</p>`}`;
 $('#history-detail').showModal();
}
function showExamHistory(e){if(!e.exists)throw Error('Экзамен не найден');$('#history-detail-content').innerHTML=`<div class="sheet-head"><h2>Экзамен · ${e.score}/${e.count}</h2><button class="icon-button" data-action="close-history-detail" aria-label="Закрыть разбор">×</button></div><p>${formatDate(e.started)} · ${e.percent}% верных ответов</p>${e.review.map(q=>`<div class="attempt-line"><span class="badge ${q.correct?'success':'failure'}">${q.correct?'Верно':q.selected===null?'Без ответа':'Ошибка'}</span><h3>${q.index+1}. ${esc(q.text)}</h3><p>Ваш ответ: ${esc(q.selected||'не выбран')}</p><strong>Правильный: ${esc(q.correct_text)}</strong><p>${esc(q.explanation)}</p>${sourceLinks(q.source_refs)}</div>`).join('')}`;$('#history-detail').showModal()}
function confirmReset(topic){if(!needProfile())return;state.resetTopic=topic;$('#reset-topic-name').textContent=state.me.topics.find(t=>t.id===topic)?.title||'Выбранная тема';$('#reset-dialog').showModal()}

async function refresh(){state.me=await api('me')}
function showDepartments(primary=false){if(!needUser())return;state.primarySelection=primary||!state.me.primary_department;document.querySelector('[data-action="close-departments"]').hidden=!state.me.primary_department;$('#department-heading').textContent=state.primarySelection?'Выберите основной отдел':'Отдел для обучения';$('#department-list').innerHTML=Object.entries(state.catalog.departments).map(([id,d])=>`<button class="dept-item ${state.me.department===id?'selected':''}" data-department="${id}">${icon('department')}<span>${esc(d.name)}</span></button>`).join('');$('#departments').showModal()}
function showProfile(){
 if(!needUser())return;const p=profile();$('#profile-heading').textContent=p.complete?'Изменить профиль':'Давайте познакомимся';$('#profile-name').value=p.full_name;$('#profile-position').value=p.position;$('#profile-error').textContent='';$('#profile-close').hidden=!p.complete;
 if(!$('#profile-dialog').open)$('#profile-dialog').showModal();
}
$('#departments').addEventListener('cancel',e=>{if(state.me&&!state.me.primary_department)e.preventDefault()});
$('#profile-dialog').addEventListener('cancel',e=>{if(!profile().complete)e.preventDefault()});
async function startLesson(topic,replay=false){if(!needProfile())return;if(!state.me.department)return showDepartments();state.topic=topic||null;state.lesson=await api('lesson',{topic:topic||null,replay});state.feedback=null;renderQuiz();if(!$('#quiz').open)$('#quiz').showModal()}
function sourceLinks(refs){return refs?.length?'<div class="source-links">'+refs.map(r=>`<a href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener noreferrer">${esc(r.title)}${r.page?' · с. '+r.page:''}</a>`).join('')+'</div>':''}
function quizNavigation(l){return l.count?`<div class="question-navigation"><div class="quiz-footer"><button class="secondary" data-action="quiz-previous" ${!l.can_previous?'disabled':''}>← Предыдущий</button><button class="secondary" data-action="quiz-next-view" ${!l.can_next?'disabled':''}>Следующий →</button></div><button class="text-button full" data-action="question-list">Вопросы · ${l.done||0} из ${l.count} разобрано</button></div>`:''}
function showQuestionList(){
 const l=state.lesson;
 $('#question-list-content').innerHTML=`<div class="sheet-head"><h2>Вопросы занятия</h2><button class="icon-button" data-action="close-question-list" aria-label="Закрыть список">×</button></div><p>Можно переходить в любом порядке. Пропуск вопроса не считается ответом.</p><div class="question-grid">${l.questions.map(q=>`<button class="question-number ${q.status} ${q.index===l.index?'current':''}" data-practice-index="${q.index}" aria-label="Вопрос ${q.index+1}: ${({pending:'не разобран',retry:'есть подсказка',correct:'верно',hint:'после подсказки',wrong:'с ошибкой',done:'разобран'})[q.status]}">${q.index+1}</button>`).join('')}</div><div class="question-legend"><span class="correct">Верно</span><span class="hint">С подсказкой</span><span class="wrong">Ошибка</span><span>Не разобран</span></div>`;
 $('#question-list').showModal();
}
function renderQuiz(){
 const l=state.lesson,feedback=state.feedback;const head=`<div class="sheet-head"><span class="eyebrow">${l.replay?'ПОВТОРЕНИЕ':'ЗАДАНИЯ'} · ТН</span><button class="icon-button" data-action="close-quiz" aria-label="Закрыть занятие">×</button></div>`;
 if(feedback){$('#quiz-content').innerHTML=head+`<div class="feedback ${feedback.correct?'correct':''}"><h2>${feedback.correct?'Верно!':'Разберём ответ'}</h2>${!feedback.correct?'<p><strong>'+esc(feedback.correct_text)+'</strong></p>':''}<p>${esc(feedback.explanation)}</p></div><p class="source-line">${esc(feedback.source)}</p>${sourceLinks(feedback.source_refs)}<button class="primary full" data-action="next-question">${l.complete?'Завершить занятие':'Следующий вопрос'}</button>${quizNavigation(l)}`;return}
 if(l.complete){$('#quiz-content').innerHTML=head+`<div class="feedback correct"><h2>Всё разобрано!</h2><p>Прогресс сохранён. Можно повторить тему или продолжить обучение.</p></div>${state.topic?`<button class="primary full" data-repeat="${esc(state.topic)}">Пройти тему заново</button>`:'<button class="primary full" data-action="next-batch">Следующие задания</button>'}${l.has_history?quizNavigation(l):''}<button class="text-button" data-action="close-quiz">Вернуться к плану</button>`;return}
 const q=l.question;
 $('#quiz-content').innerHTML=head+`<div class="quiz-meta">${esc(q.title)} · ${l.index+1} из ${l.count}${l.reviewed?' · разбор':''}</div><div class="track"><span style="width:${(l.index+1)*100/l.count}%"></span></div><h2 class="quiz-question">${esc(q.text)}</h2>${q.image?`<img class="quiz-image" src="${esc(q.image)}" alt="Иллюстрация из источника">`:''}<div class="options">${q.options.map((o,i)=>`<button class="option" data-answer="${i}" ${l.reviewed||q.rejected.includes(i)?'disabled':''}><span>${i+1}</span>${esc(o)}</button>`).join('')}</div>${q.hint?'<div class="feedback"><h3>Подсказка</h3><p>'+esc(q.hint)+'</p></div>':''}${l.reviewed?'<div class="feedback"><h3>Правильный ответ: '+esc(l.feedback.correct_text)+'</h3><p>'+esc(l.feedback.explanation)+'</p></div>':''}${quizNavigation(l)}`;
}
async function search(query){
 if(!needProfile())return;state.query=query.trim();if(!state.query)return;state.page='library';state.searchBusy=true;state.searchError='';state.results=[];render();
 try{const data=await api('search',{query:state.query,mode:state.searchMode,department:state.filter==='department'?state.me.department:null});state.results=data.results}
 catch(e){state.searchError=e.message;state.results=[]}finally{state.searchBusy=false;render()}
}
let appearanceRevision=0;
function savePreferences(patch){
 const revision=++appearanceRevision;
 state.me.profile.preferences={...defaults,...profile().preferences,...patch};render();
 prefsQueue=prefsQueue.then(async()=>{try{
  const saved=await api('preferences',{preferences:patch});
  if(revision===appearanceRevision){state.me=saved;render();toast('Оформление сохранено')}
 }catch(e){if(revision===appearanceRevision){await refresh();render()}toast(e.message)}});return prefsQueue;
}
function adoptExam(e){state.exam=e;state.examAnchor={server:e.server_time,perf:performance.now()};expiryRetry=0}
function remainingExam(){if(!state.examAnchor||!state.exam?.deadline)return 0;return Math.max(0,Math.ceil(state.exam.deadline-state.examAnchor.server-(performance.now()-state.examAnchor.perf)/1000))}
async function loadExam(){state.examList=await api('exams');adoptExam(await api('exam'))}
async function examAction(path,body){if(examBusy)return;examBusy=true;document.querySelectorAll('[data-exam-answer]').forEach(b=>b.disabled=true);try{adoptExam(await api(path,body));await refresh();state.examList=await api('exams');render()}finally{examBusy=false}}
function tickExam(){
 if(state.exam?.status!=='active')return;const n=remainingExam(),timer=$('#exam-timer');if(timer){timer.textContent=String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');timer.classList.toggle('urgent',n<=60)}
 if(n===0){document.querySelectorAll('[data-exam-answer]').forEach(b=>b.disabled=true);if(!examBusy&&performance.now()>expiryRetry){examBusy=true;expiryRetry=performance.now()+5000;api('exam').then(e=>{adoptExam(e);return refresh()}).then(render).catch(e=>toast(e.message)).finally(()=>examBusy=false)}}
}
setInterval(tickExam,1000);
async function followEntry(){if(state.pendingEntry?.startsWith('exam_')&&state.me?.primary_department&&profile().complete){state.pendingEntry=null;await go('exam')}}
async function go(page){if(!needProfile())return;state.page=page;if(page==='exam')await loadExam();if(page==='news'){state.news=await api('news',{category:state.newsCategory});if(state.news.refresh?.state==='running')scheduleNewsPoll()}if(page==='exam'||page==='progress')state.assignments=(await api('assignments')).items;render();scrollTo(0,0)}
document.addEventListener('submit',async e=>{
 if(e.target.id==='search-form'){e.preventDefault();search($('#search-input').value);return}
 if(e.target.id==='profile-form'){
  e.preventDefault();const button=$('#profile-save');button.disabled=true;
  try{state.me=await api('profile',{full_name:$('#profile-name').value,position:$('#profile-position').value});$('#profile-dialog').close();render();toast('Профиль сохранён');await followEntry()}
  catch(err){$('#profile-error').textContent=err.message}finally{button.disabled=false}
 }
});
document.addEventListener('change',async e=>{if(e.target.id==='activity-direction'){const select=e.target;select.disabled=true;try{state.me=await api('direction',{direction:e.target.value||null});render()}catch(err){toast(err.message)}finally{select.disabled=false}return}if(e.target.id==='custom-color'||e.target.id==='custom-color-text')savePreferences({palette:'custom',custom_color:e.target.value})});
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b||b.disabled)return;
 try{
  if(b.dataset.page)return await go(b.dataset.page);
  if(b.dataset.search)return await search(b.dataset.search);
  if(b.dataset.searchMode){state.searchMode=b.dataset.searchMode;state.results=null;state.searchError='';render();return}
  if(b.dataset.filter){state.filter=b.dataset.filter;if(state.query)return await search(state.query);render();return}
  if(b.dataset.mode)return await savePreferences({mode:b.dataset.mode});
  if(b.dataset.palette)return await savePreferences({palette:b.dataset.palette});
  if(b.dataset.textSize)return await savePreferences({text_size:b.dataset.textSize});
  if(b.dataset.department){if(busy)return;busy=true;try{state.me=await api(state.primarySelection?'primary-department':'department',{department:b.dataset.department});$('#departments').close();render();if(!profile().complete)showProfile();else await followEntry()}finally{busy=false}return}
  if(b.dataset.newsCategory){state.newsCategory=b.dataset.newsCategory;state.news=await api('news',{category:state.newsCategory});render();return}
  if(b.dataset.newsOffset!==undefined){state.news=await api('news',{category:state.newsCategory,offset:Number(b.dataset.newsOffset)});render();return}
  if(b.dataset.startAssignment)return await examAction('exam/start',{assignment_id:b.dataset.startAssignment});
  if(b.dataset.resumeExam){state.page='exam';adoptExam(await api('history/exam',{id:b.dataset.resumeExam}));render();return}
  if(b.dataset.directionValue!==undefined){if(busy)return;busy=true;try{state.me=await api('direction',{direction:b.dataset.directionValue||null});$('#directions').close();render()}finally{busy=false}return}
  if(b.dataset.topic)return await startLesson(b.dataset.topic);
  if(b.dataset.repeat)return confirmReset(b.dataset.repeat);
  if(b.dataset.history)return await openHistory(b.dataset.history);
  if(b.dataset.historyOffset!==undefined)return await openHistory(state.historyFilter,Number(b.dataset.historyOffset));
  if(b.dataset.historyQuestion){const q=await api('history/question',{qid:b.dataset.historyQuestion});return showHistoryQuestion(q)}
  if(b.dataset.historyExam){const e=await api('history/exam',{id:b.dataset.historyExam});return showExamHistory(e)}
  if(b.dataset.examIndex!==undefined)return await examAction('exam/view',{id:state.exam.id,index:Number(b.dataset.examIndex)});
  if(b.dataset.examAnswer!==undefined)return await examAction('exam/answer',{id:state.exam.id,index:state.exam.index,position:Number(b.dataset.examAnswer)});
  if(b.dataset.practiceIndex!==undefined){state.lesson=await api('lesson/view',{token:state.lesson.token,index:Number(b.dataset.practiceIndex)});state.feedback=null;$('#question-list').close();renderQuiz();return}
  if(b.dataset.answer!==undefined){
   if(busy)return;busy=true;document.querySelectorAll('[data-answer]').forEach(b=>b.disabled=true);
   try{const r=await api('answer',{token:state.lesson.token,index:state.lesson.index,position:Number(b.dataset.answer)});state.lesson=r.lesson;state.feedback=r.retry?null:r;if(!r.retry){await refresh();render()}renderQuiz()}finally{busy=false}return;
  }
  switch(b.dataset.action){
   case'question-list':return showQuestionList();
   case'close-question-list':$('#question-list').close();break;
   case'share-phone':
    if(!window.WebApp?.initData||!window.WebApp?.requestContact)throw Error('Откройте мини-приложение внутри MAX, чтобы поделиться номером');
    try{const contact=await window.WebApp.requestContact();await api('contact',contact);await refresh();render();toast('Номер подтверждён MAX и сохранён')}catch(err){throw Error(err.message||'Номер не предоставлен. Вы можете продолжить без него')}break;
   case'primary-department':return showDepartments(true);
   case'refresh-news':return await refreshNews();
   case'cancel-reset':$('#reset-dialog').close();state.resetTopic=null;break;
   case'confirm-reset':
    if(busy)return;busy=true;
    try{state.lesson=await api('topic/reset',{topic:state.resetTopic,confirmed:true});state.topic=state.resetTopic;state.resetTopic=null;state.feedback=null;$('#reset-dialog').close();await refresh();render();renderQuiz();if(!$('#quiz').open)$('#quiz').showModal()}finally{busy=false}break;
   case'close-history-detail':$('#history-detail').close();break;
   case'directions':return showDirections();case'close-directions':$('#directions').close();break;
   case'departments':return showDepartments();case'close-departments':if(state.me.primary_department)$('#departments').close();break;
   case'edit-profile':return showProfile();case'close-profile':if(profile().complete)$('#profile-dialog').close();break;
   case'apply-color':return await savePreferences({palette:'custom',custom_color:$('#custom-color-text').value});
   case'settings':return await go('settings');case'reset-preferences':return await savePreferences(defaults);
   case'lesson':return await startLesson();
   case'close-quiz':$('#quiz').close();await refresh();state.page='tasks';render();break;
   case'next-question':state.feedback=null;renderQuiz();break;
   case'next-batch':return await startLesson();
   case'quiz-previous':case'quiz-next-view':state.lesson=await api('lesson/view',{token:state.lesson.token,delta:b.dataset.action==='quiz-previous'?-1:1});state.feedback=null;renderQuiz();break;
   case'clear-search':state.results=null;state.query='';state.searchError='';render();break;
   case'start-exam':if(!needProfile())return;if(!state.me.department)return showDepartments();return await examAction('exam/start',{});
   case'finish-exam':return await examAction('exam/finish',{id:state.exam.id});
  }
 }catch(err){toast(err.message);if($('#quiz').open&&state.lesson)renderQuiz();if(state.page==='exam')render()}
});
matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>applyTheme());
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&state.me&&state.exam?.status==='active')loadExam().then(()=>{if(state.page==='exam')render()}).catch(e=>toast(e.message))});
async function boot(){
 try{
  state.catalog=await api('catalog');const hash=new URLSearchParams(location.hash.slice(1));
  const native=window.WebApp?.initData||window.Telegram?.WebApp?.initData||hash.get('WebAppData')||hash.get('tgWebAppData'),launch=hash.get('launch');
  if(native||launch){state.me=await api('auth',native?{init_data:native}:{launch});sessionToken=state.me.session;try{sessionStorage.setItem('tn-study-session',sessionToken)}catch{}delete state.me.session;history.replaceState(null,'',location.pathname)}else{try{await refresh()}catch{}}
  state.pendingEntry=state.me?.entry||null;
  window.WebApp?.ready?.();window.Telegram?.WebApp?.ready?.();window.Telegram?.WebApp?.expand?.();render();
  if(state.me&&!state.me.primary_department)showDepartments(true);else if(state.me&&!profile().complete)showProfile();
  await followEntry();
 }catch(err){render();toast(err.message)}
}
boot();
