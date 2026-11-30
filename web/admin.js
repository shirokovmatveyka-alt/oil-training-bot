'use strict';
let adminSession='',adminExpires=0;
const adminState={people:null,query:'',debts:false,person:null,target:null,download:null};
function administratorView(){
 const title='<span class="eyebrow">УПРАВЛЕНИЕ ОБУЧЕНИЕМ</span><h1>Администратор</h1>';
 if(!state.me?.is_admin)return title+'<div class="empty">Доступ разрешён только назначенному администратору</div>';
 if(!adminSession)return title+`<section class="card"><h2>Защищённый вход</h2><p>Ваш ID подтверждён. Введите пароль администратора.</p><form id="admin-login"><label class="form-field">Пароль<input name="password" type="password" autocomplete="current-password" maxlength="256" required></label><p id="admin-error" role="alert"></p><button class="primary full">Войти</button></form></section>`;
 if(adminState.person)return title+administratorPerson();
 const d=adminState.people;
 return title+`<div class="admin-toolbar"><button class="text-button" data-admin="refresh">Обновить</button><button class="text-button" data-admin="logout">Выйти</button></div><div class="stats"><div class="card stat"><strong>${d?.overview.people||0}</strong><span>участников</span></div><div class="card stat"><strong>${d?.overview.profiles||0}</strong><span>профилей</span></div><div class="card stat"><strong>${d?.overview.overdue||0}</strong><span>задолженностей</span></div></div><form id="admin-search" class="search-box"><input name="query" type="search" maxlength="180" aria-label="Поиск участников" placeholder="ФИО, ник, ID, должность, телефон" value="${esc(adminState.query)}"><button aria-label="Найти участника">${icon('search')}</button></form><div class="chips"><button class="chip ${!adminState.debts?'active':''}" data-admin-filter="all">Все участники</button><button class="chip ${adminState.debts?'active':''}" data-admin-filter="debts">Задолженности</button></div><section class="card"><h2>Скачать статистику</h2><p>Excel: участники, темы, попытки, экзамены, задолженности и ответы. Применяется текущий поиск и фильтр.</p><div class="quiz-footer"><button class="primary" data-admin-export="xlsx">Подготовить Excel</button><button class="secondary" data-admin-export="csv">Подготовить CSV</button></div>${adminState.download?`<button class="primary full download-ready" data-admin="download">Скачать ${adminState.download.filename.endsWith('.xlsx')?'Excel (.xlsx)':'архив CSV'}</button><small>Файл готов. Ссылка действует 5 минут.</small>`:''}</section><div class="section-heading"><h2>Участники</h2><span>${d?.total||0}</span></div>${d?.items.length?d.items.map(u=>`<button class="card history-row" data-admin-person="${esc(u.uid)}"><span><h3>${esc(u.full_name||'Профиль не заполнен')}</h3><p>${esc(u.position||'Должность не указана')}</p><small>${esc([u.first_name,u.last_name].filter(Boolean).join(' '))} ${u.username?'@'+esc(u.username):''} · ID ${esc(u.uid)}</small><p>${u.answered} заданий · ${u.first_try} с первого раза</p><small>Последний вход: ${formatDate(u.last_seen)}</small></span><span>→</span></button>`).join(''):'<div class="empty">Участники не найдены</div>'}<div class="quiz-footer">${d?.offset?`<button class="secondary" data-admin-offset="${Math.max(0,d.offset-20)}">Назад</button>`:''}${d&&d.offset+20<d.total?`<button class="primary" data-admin-offset="${d.offset+20}">Далее</button>`:''}</div><section class="card admin-password"><h2>Изменить пароль</h2><form id="admin-password"><label class="form-field">Текущий пароль<input name="current" type="password" autocomplete="current-password" maxlength="256" required></label><label class="form-field">Новый пароль<input name="new" type="password" autocomplete="new-password" minlength="10" maxlength="128" required></label><label class="form-field">Повторите новый пароль<input name="confirm" type="password" autocomplete="new-password" minlength="10" maxlength="128" required></label><button class="secondary full">Сохранить новый пароль</button><p class="notice">После смены все административные сессии завершатся. Для следующего входа понадобится новый пароль.</p></form></section>`;
}
function administratorPerson(){
 const d=adminState.person,s=d.summary,p=s.profile,m=d.messenger;
 return `<button class="text-button" data-admin="back">← Все участники</button><section class="card"><h2>${esc(p.full_name||'Профиль не заполнен')}</h2><p>${esc(p.position||'Должность не указана')}</p><dl class="identity-list"><dt>ID MAX</dt><dd>${esc(s.uid)}</dd><dt>Ник</dt><dd>${m.username?'@'+esc(m.username):'Не передан MAX'}</dd><dt>Имя в MAX</dt><dd>${esc(m.first_name||'Не передано')}</dd><dt>Фамилия в MAX</dt><dd>${esc(m.last_name||'Не передана')}</dd><dt>Телефон</dt><dd>${esc(m.phone||'Не предоставлен')}${m.phone_consent?'<small>Подтверждён MAX · '+formatDate(m.phone_consent)+'</small>':''}</dd><dt>Первый вход</dt><dd>${formatDate(d.activity?.first_seen)}</dd><dt>Последний вход</dt><dd>${formatDate(d.activity?.last_seen)}</dd><dt>Основной отдел</dt><dd>${esc(state.catalog.departments[s.primary_department]?.name||'Не выбран')}</dd><dt>Направление</dt><dd>${esc(s.directions?.find(d=>d.id===s.direction)?.title||'Все направления')}</dd><dt>Отдел для обучения</dt><dd>${esc(state.catalog.departments[s.department]?.name||'Не выбран')}</dd></dl><p>Разобрано ${s.answered} · с первого раза ${s.first_try} · баллов ${s.rating.total} · экзаменов ${s.exams_completed}</p>${d.practice?`<p>Текущее занятие: ${esc(s.topics.find(t=>t.id===d.practice.topic)?.title||'Подборка заданий')} · ${d.practice.done}/${d.practice.count} · ${d.practice.status==='active'?'В процессе':'Завершено'}</p>`:''}</section><div class="section-heading"><h2>Темы и прогресс</h2></div>${d.topics.map(t=>`<article class="card"><h3>${esc(t.title)}</h3><small>${esc(state.catalog.departments[t.department]?.name||'')}</small><p>${t.done}/${t.total} заданий</p><div class="track"><span style="width:${t.total?t.done/t.total*100:0}%"></span></div></article>`).join('')}<div class="section-heading"><h2>Экзамены и задолженности</h2></div>${d.active_exam?`<section class="card"><strong>Сейчас проходит экзамен</strong><p>Отвечено ${d.active_exam.answered}/${d.active_exam.count} · окончание ${formatDate(d.active_exam.deadline)}</p></section>`:''}${d.assignments.map(a=>`<article class="card assignment ${a.status==='overdue'?'overdue':''}"><h3>${esc(state.catalog.departments[a.department]?.name||'')}</h3><p>${({passed:'Сдан',pending:'Назначен',overdue:'Просрочен',active:'В процессе',failed:'Не сдан',unstarted:'Не приступал'})[a.status]} · срок ${formatDate(a.due)}</p></article>`).join('')||'<p>Экзамены ещё не назначены</p>'}${d.exams.items.map(e=>`<button class="card history-row" data-admin-exam="${esc(e.id)}"><span>Экзамен ${formatDate(e.started)}<small>${esc(state.catalog.departments[e.department]?.name||'')}</small></span><strong>${e.score}/${e.count} →</strong></button>`).join('')}<div class="quiz-footer">${d.exams.offset?`<button class="secondary" data-admin-exams="${Math.max(0,d.exams.offset-20)}">Предыдущие экзамены</button>`:''}${d.exams.offset+20<d.exams.total?`<button class="primary" data-admin-exams="${d.exams.offset+20}">Ещё экзамены</button>`:''}</div><div class="section-heading"><h2>Разобранные задания</h2><span>${d.history.total}</span></div>${d.history.items.map(q=>`<button class="card history-row" data-admin-question="${esc(q.qid)}"><span><span class="badge">${scoreLabel(q.current_score??q.score)}</span><h3>${esc(q.text)}</h3><small>${q.current?'В текущем прогрессе':'В архиве после сброса'}</small></span><span>→</span></button>`).join('')||'<p>Пока нет ответов</p>'}<div class="quiz-footer">${d.history.offset?`<button class="secondary" data-admin-history="${Math.max(0,d.history.offset-20)}">Назад</button>`:''}${d.history.offset+20<d.history.total?`<button class="primary" data-admin-history="${d.history.offset+20}">Далее</button>`:''}</div><section class="card participant-danger"><h2>Управление данными участника</h2><p>Действия применяются только к выбранному участнику и требуют подтверждения паролем администратора.</p><button class="secondary full" data-participant-reset="progress">Обнулить учебный прогресс</button><button class="danger-button full" data-participant-reset="factory">Забыть участника полностью</button></section>`;
}
async function loadPeople(offset=0){adminState.person=null;adminState.people=await api('admin/people',{query:adminState.query,debts:adminState.debts,offset})}
async function openAdministration(){if(!needUser()||!state.me.is_admin)return;state.page='admin';if(adminSession)try{await loadPeople()}catch(e){toast(e.message)}render();scrollTo(0,0)}
async function downloadReport(){
 const file=adminState.download;if(!file)throw Error('Сначала подготовьте файл');
 if(Date.now()>file.validUntil){adminState.download=null;render();throw Error('Ссылка устарела. Подготовьте файл заново')}
 const url=new URL(file.url,location.origin).href;
 // MAX checks the user gesture. This call runs immediately on the second tap.
 if(window.WebApp?.initData&&window.WebApp?.downloadFile){
  const result=await window.WebApp.downloadFile(url,file.filename);
  if(result.status==='cancelled'){toast('Скачивание отменено');return}
 }else if(window.Telegram?.WebApp?.initData&&window.Telegram?.WebApp?.downloadFile){
  window.Telegram.WebApp.downloadFile({url,file_name:file.filename});
 }else{
  const a=document.createElement('a');a.href=url;a.download=file.filename;document.body.append(a);a.click();a.remove();
 }
 adminState.download=null;render();toast('Файл передан на скачивание');
}
document.addEventListener('submit',async e=>{
 if(!['admin-login','admin-search','admin-password'].includes(e.target.id))return;
 e.preventDefault();const form=e.target,b=form.querySelector('button');if(b.disabled)return;b.disabled=true;
 try{
  const values=Object.fromEntries(new FormData(form));
  if(form.id==='admin-login'){const r=await api('admin/login',{password:values.password});form.reset();adminSession=r.admin_session;adminExpires=r.expires;await loadPeople()}
  if(form.id==='admin-search'){adminState.query=values.query.trim();adminState.download=null;await loadPeople()}
  if(form.id==='admin-password'){
   if(values.new!==values.confirm)throw Error('Новые пароли не совпадают');
   await api('admin/password',{current:values.current,new:values.new});form.reset();adminSession='';adminState.person=null;adminState.download=null;toast('Пароль изменён. Войдите с новым паролем');
  }
  render();
 }catch(err){if(!adminSession&&state.page==='admin')render();const error=document.querySelector('#admin-error');if(error)error.textContent=err.message;else toast(err.message)}finally{b.disabled=false}
});
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b||b.disabled)return;
 const relevant=b.dataset.admin||b.dataset.adminPerson||b.dataset.adminFilter||b.dataset.adminExport||b.dataset.adminOffset!==undefined||b.dataset.adminHistory!==undefined||b.dataset.adminQuestion||b.dataset.adminExam||b.dataset.adminExams!==undefined;
 if(!relevant)return;
 b.disabled=true;
 try{
  if(b.dataset.admin==='open')return await openAdministration();
  if(b.dataset.admin==='download')return await downloadReport();
  if(b.dataset.admin==='logout'){await api('admin/logout',{});adminSession='';adminState.person=null;adminState.download=null}
  if(b.dataset.admin==='refresh'||b.dataset.admin==='back')await loadPeople();
  if(b.dataset.adminFilter){adminState.debts=b.dataset.adminFilter==='debts';adminState.download=null;await loadPeople()}
  if(b.dataset.adminOffset!==undefined)await loadPeople(Number(b.dataset.adminOffset));
  if(b.dataset.adminPerson){adminState.target=b.dataset.adminPerson;adminState.person=await api('admin/person',{uid:adminState.target});scrollTo(0,0)}
  if(b.dataset.adminHistory!==undefined)adminState.person=await api('admin/person',{uid:adminState.target,offset:Number(b.dataset.adminHistory)});
  if(b.dataset.adminExams!==undefined)adminState.person.exams=await api('admin/exams',{uid:adminState.target,offset:Number(b.dataset.adminExams)});
  if(b.dataset.adminQuestion)return showHistoryQuestion(await api('admin/question',{uid:adminState.target,qid:b.dataset.adminQuestion}));
  if(b.dataset.adminExam)return showExamHistory(await api('admin/exam',{uid:adminState.target,id:b.dataset.adminExam}));
  if(b.dataset.adminExport){adminState.download=await api('admin/export',{format:b.dataset.adminExport,query:adminState.query,debts:adminState.debts});adminState.download.validUntil=Date.now()+adminState.download.expires_in*1000;toast('Готово. Нажмите «Скачать»')}
  render();
 }catch(err){toast(err.message);if(!adminSession)render()}finally{b.disabled=false}
});

setInterval(()=>{if(adminSession&&Date.now()/1000>=adminExpires){adminSession='';adminState.person=null;adminState.people=null;adminState.download=null;if(state.page==='admin'){render();toast('Введите пароль администратора заново')}}},1000);

let participantReset=null;
function openParticipantReset(mode){
 const person=adminState.person;if(!person)return;
 participantReset={mode,uid:person.summary.uid,name:person.summary.profile.full_name};
 renderParticipantResetPassword();
 $('#participant-reset').showModal();
 $('#participant-reset-form input[name="password"]').focus();
}
function renderParticipantResetPassword(error=''){
 if(!participantReset)return;
 const factory=participantReset.mode==='factory';
 delete participantReset.confirmation;
 $('#participant-reset-content').innerHTML=`<div class="sheet-head"><h2>${factory?'Забыть участника полностью?':'Обнулить учебный прогресс?'}</h2><button class="icon-button" data-reset-close aria-label="Отмена">×</button></div><p><strong>${esc(participantReset.name)}</strong></p><p>${factory?'Удалятся профиль, контакты, настройки, баллы, ответы, экзамены и история. Открытые сессии завершатся. При следующем входе участник сможет зарегистрироваться заново.':'Ответы, баллы, история и экзамены будут обнулены. Профиль, контакты, отдел и оформление сохранятся. Открытые сессии участника завершатся.'}</p><p class="reset-warning">${factory?'Восстановления в портале нет. Права администратора, заданные на хостинге, сохраняются.':'Назначенный экзамен начнётся с нуля. Отменить сброс в портале нельзя.'}</p><form id="participant-reset-form"><label class="form-field">Пароль администратора<input name="password" type="password" autocomplete="current-password" required maxlength="256" aria-describedby="participant-reset-error"></label><p id="participant-reset-error" role="alert">${esc(error)}</p><button class="secondary full">Продолжить</button><button type="button" class="text-button full" data-reset-close>Отмена</button></form>`;
}
document.querySelector('#participant-reset').addEventListener('close',()=>{participantReset=null;$('#participant-reset-content').innerHTML=''});
document.addEventListener('submit',async e=>{
 if(e.target.id!=='participant-reset-form')return;e.preventDefault();const form=e.target,b=form.querySelector('button');if(b.disabled)return;b.disabled=true;
 try{
  const intent=participantReset,values=Object.fromEntries(new FormData(form));
  // Renew the admin session with this password before preparing the action.
  // An expired previous session must never strand the password dialog.
  const login=await api('admin/login',{password:values.password});adminSession=login.admin_session;adminExpires=login.expires;
  if(participantReset!==intent)return;
  const result=await api('admin/reset/prepare',{uid:intent.uid,mode:intent.mode,password:values.password});
  if(participantReset!==intent)return;
  form.reset();intent.confirmation=result.confirmation;
  $('#participant-reset-content').innerHTML=`<h2>Подтверждение проверено</h2><p>${esc(participantReset.name)}<br>ID: ${esc(participantReset.uid)}</p><p>Будет выполнено: <strong>${participantReset.mode==='factory'?'полное удаление данных участника':'обнуление учебных результатов'}</strong></p><p class="reset-warning">Это действие нельзя отменить в портале.</p><button class="danger-button full" data-reset-confirm>Подтвердить ${participantReset.mode==='factory'?'удаление':'сброс'}</button><button class="secondary full" data-reset-close>Отмена</button>`;
 }catch(err){const error=$('#participant-reset-error');if(error){error.textContent=err.message;const input=form.querySelector('input[name=password]');input?.focus();input?.select()}else toast(err.message)}finally{b.disabled=false}
});
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b||b.disabled)return;
 if(b.dataset.participantReset)return openParticipantReset(b.dataset.participantReset);
 if(b.hasAttribute('data-reset-close'))return $('#participant-reset').close();
 if(!b.hasAttribute('data-reset-confirm')||!participantReset)return;
 b.disabled=true;
 try{
  const result=await api('admin/reset/confirm',{uid:participantReset.uid,confirmation:participantReset.confirmation});$('#participant-reset').close();adminState.download=null;community.standing=null;community.profile=null;
  if(result.self_reset){sessionToken='';adminSession='';state.me=null;state.lesson=null;state.history=null;state.exam=null;state.examList=null;state.assignments=[];state.feedback=null;state.query='';state.results=null;adminState.person=null;adminState.people=null;adminState.target=null;adminState.query='';$('#profile-form').reset();$('#history-detail-content').innerHTML='';try{sessionStorage.removeItem('tn-study-session')}catch{}state.page='home';render();toast('Данные сброшены. Откройте портал заново через бота');return}
  if(result.mode==='factory'){await loadPeople();state.page='admin'}else adminState.person=await api('admin/person',{uid:adminState.target});render();toast(result.mode==='factory'?'Участник удалён из базы':'Учебный прогресс обнулён');
 }catch(err){if(participantReset&&(!adminSession||err.message.includes('Подтверждение устарело'))){renderParticipantResetPassword('Подтверждение истекло. Введите пароль ниже, чтобы продолжить');$('#participant-reset-form input[name=password]').focus()}else toast(err.message)}finally{b.disabled=false}
});
