'use strict';
const community={standing:null,profile:null,loading:null,busy:false,error:'',timer:null};
async function openLeaderboard(offset=0){
 if(!needUser())return;
 community.profile=null;state.page='leaderboard';render();scrollTo(0,0);
 return refreshLeaderboard(offset);
}
async function refreshLeaderboard(offset=community.standing?.offset||0,manual=false){
 if(!state.me)return;
 if(community.loading){try{await community.loading}catch{}if(!manual||state.page!=='leaderboard')return;}
 clearTimeout(community.timer);community.busy=true;community.error='';
 if(state.page==='leaderboard')render();
 const request=api('leaderboard',{offset});community.loading=request;
 try{
  community.standing=await request;
  if(manual&&state.page==='leaderboard')toast('ТОП обновлён · участников: '+community.standing.total);
 }catch(err){community.error=err.message;if(manual)toast(err.message)}
 finally{community.loading=null;community.busy=false;if(state.page==='leaderboard')render();else scheduleLeaderboardRefresh()}
}
function scheduleLeaderboardRefresh(){
 clearTimeout(community.timer);
 if(document.hidden||state.page!=='leaderboard'||!state.me||community.busy)return;
 community.timer=setTimeout(()=>refreshLeaderboard(),10000);
}
function resumeLeaderboard(){
 if(typeof state==='undefined')return;
 clearTimeout(community.timer);
 if(!document.hidden&&state.page==='leaderboard'&&state.me)refreshLeaderboard();
}
document.addEventListener('visibilitychange',resumeLeaderboard);
window.addEventListener('focus',resumeLeaderboard);
window.addEventListener('pageshow',resumeLeaderboard);
function leaderboardView(){
 const d=community.standing;
 return `<span class="eyebrow">ЗНАНИЯ И ДОСТИЖЕНИЯ</span><h1>ТОП участников</h1><p class="page-subtitle">${esc(d?.rules||'')}</p>${d?.me?`<section class="card my-standing"><span class="rank-medal">${d.me.rank}</span><span><strong>Ваше место</strong><small>${d.me.points} баллов</small></span><button class="text-button" data-public-profile="${esc(d.me.slug)}">Мой профиль →</button></section>`:''}<div class="section-heading"><h2>Участники${d?' · '+d.total:''}</h2><button class="text-button" data-community="refresh" ${community.busy?'disabled aria-busy="true"':''}>${community.busy?'Обновляем…':'Обновить ТОП'}</button></div><p class="leaderboard-status" role="status">${community.error?esc(community.error):community.busy?'Загружаем актуальные результаты…':d?'Обновлено '+new Date(d.updated_at*1000).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'})+' · автоматически каждые 10 секунд':''}</p>${d?.items.length?d.items.map(u=>`<button class="card standing-row ${u.is_me?'is-me':''}" data-public-profile="${esc(u.slug)}"><span class="rank-medal place-${u.rank<=3?u.rank:'other'}">${u.rank}</span><span class="standing-name"><strong>${esc(u.full_name)}</strong><small>${esc(u.department_name)}</small>${u.profile_complete?'':'<small>Профиль заполняется</small>'}<small>Достижений: ${u.achievements.length}${u.is_me?' · Это вы':''}</small></span><span class="standing-points"><strong>${u.points}</strong><small>баллов →</small></span></button>`).join(''):`<section class="empty">${community.busy?'Загружаем участников…':'В боте пока нет зарегистрированных участников.'}</section>`}<div class="quiz-footer">${d?.offset?`<button class="secondary" data-leader-offset="${Math.max(0,d.offset-20)}">Назад</button>`:''}${d&&d.offset+20<d.total?`<button class="primary" data-leader-offset="${d.offset+20}">Далее</button>`:''}</div>`;
}
function publicProfileView(){
 const u=community.profile;if(!u)return '';
 return `<button class="text-button" data-community="back">← ТОП участников</button><span class="eyebrow">ПРОФИЛЬ УЧАСТНИКА</span><h1>${esc(u.full_name)}</h1><p class="page-subtitle">${esc(u.position)}</p><section class="card my-standing"><span class="rank-medal place-${u.rank<=3?u.rank:'other'}">${u.rank}</span><span><strong>${u.rank} место</strong><small>${esc(u.department_name)}</small></span></section><div class="stats"><section class="card stat"><strong>${u.points}</strong><span>всего баллов</span></section><section class="card stat"><strong>${u.practice_points}</strong><span>за задания</span></section><section class="card stat"><strong>${u.exam_points}</strong><span>за экзамены</span></section></div><section class="card"><h2>Результаты</h2><p>Разобрано заданий: ${u.answered}</p><p>С первого раза: ${u.first_try}</p><p>Экзаменов сдано: ${u.exams_passed}</p></section><div class="section-heading"><h2>Достижения</h2></div><div class="achievement-grid">${u.achievements.length?u.achievements.map(a=>`<article class="card achievement"><span class="icon-box">${icon('check')}</span><h3>${esc(a.title)}</h3><p>${esc(a.description)}</p></article>`).join(''):'<section class="empty">Достижения появятся после первых выполненных заданий и сданных экзаменов.</section>'}</div>`;
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b||b.disabled)return;
 try{
  if(b.dataset.community==='leaderboard')return await openLeaderboard();
  if(b.dataset.community==='refresh')return await refreshLeaderboard(0,true);
  if(b.dataset.community==='back')return await openLeaderboard(community.standing?.offset||0);
  if(b.dataset.leaderOffset!==undefined)return await openLeaderboard(Number(b.dataset.leaderOffset));
  if(b.dataset.publicProfile){const from=state.page,profile=await api('leaderboard/profile',{slug:b.dataset.publicProfile});if(state.page!==from)return;community.profile=profile;state.page='public-profile';render();scrollTo(0,0)}
 }catch(err){toast(err.message)}
});
