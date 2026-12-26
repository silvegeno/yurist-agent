let state = null;
const $ = id => document.getElementById(id);
const esc = x => String(x ?? '—').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fieldLabel = field => ({priority:'Приоритет',next_step:'Следующий шаг',hearing_at:'Дата заседания',status:'Статус',days_without_contact:'Дней без контакта'}[field] || field);
const value = x => x == null || x === '' || /^(none|null)$/i.test(String(x)) ? 'не заполнен' : x;
const empty = x => x == null || x === '' ? '—' : x;
const client = id => state.cases.find(c => String(c.id) === String(id))?.client || String(id);
const escapeRegex = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
function plain(text) {
  if (text == null) return '';
  let result = String(text);
  const words = {hearing_at:'дата заседания',next_step:'следующий шаг',priority:'приоритет',status:'статус',days_without_contact:'дней без контакта',case_id:'номер дела'};
  result = result.replace(/\b(hearing_at|next_step|priority|status|days_without_contact|case_id)\b/gi, x => words[x.toLowerCase()]);
  result = result.replace(/=\s*\bNULL\b|\b(?:NULL|None)\b/gi, 'не заполнено');
  for (const c of state.cases) if (c.name) result = result.replace(new RegExp(`(?<![А-Яа-яЁёA-Za-z0-9_])${escapeRegex(c.name)}(?![А-Яа-яЁёA-Za-z0-9_])`, 'gi'), () => c.client);
  const lookup = (match, id, suffix = '') => {
    const c = state.cases.find(item => String(item.id) === id);
    return c ? c.client : match;
  };
  // Список после слова «дела»: обрабатываем только его элементы, не даты и не количества.
  result = result.replace(/дел(?:о|а|е|у)\s+\d+(?:\s*\([^)]*\))?(?:\s*,\s*\d+(?:\s*\([^)]*\))?)*/gi, group => group.replace(/^(дел(?:о|а|е|у)\s+)?(\d+)(?:\s*\([^)]*\))?|,\s*(\d+)(?:\s*\([^)]*\))?/gi, (match, prefix, first, next) => {
    const id = first || next, c = state.cases.find(item => String(item.id) === id);
    return c ? (next ? ', ' : '') + c.client : match;
  }));
  return result.replace(/№\s*(\d+)\b/g, lookup);
}
function table(headers, rows) { return `<div class="scroll"><table><thead><tr>${headers.map(x=>`<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`; }
function stripClient(text, c) {
  const p = plain(text);
  if (!c) return p;
  return p.replace(new RegExp('^\\s*' + escapeRegex(c) + '\\s*[:—,-]\\s*'), '');
}
const td = x => `<td>${esc(x)}</td>`;
async function post(path, data={}) {
  try { const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}); const j=await r.json(); $('message').textContent=j.message||(j.ok?'Действие выполнено':'Не удалось выполнить действие'); if(!r.ok||j.ok===false) $('message').textContent=j.message||'Ошибка'; await refresh(); return j; }
  catch(e) { $('message').textContent='Ошибка: '+e.message; }
}
async function refresh() {
  try { const r=await fetch('/api/state'); if(!r.ok) throw Error('Не удалось получить состояние'); state=await r.json(); if(state.run){ const j=await fetch('/api/journal?run_id='+state.run.id); if(j.ok) state.journal=(await j.json()).journal; } render(); }
  catch(e) { $('message').textContent=e.message; }
}
function render() {
  const s=state, r=s.run, p=s.plan, active=r&&['выполняется','ожидает ответа','ожидает подтверждения'].includes(r.status);
  $('cases').innerHTML=s.cases.map(c=>`<article class="card"><h3>${esc(c.client)}</h3>${[['Статус',c.status],['Дней без контакта',c.days_without_contact],['Следующий шаг',c.next_step],['Приоритет',c.priority]].map(([label,v])=>`<p><strong>${label}:</strong> ${esc(empty(v))}</p>`).join('')}<div class="notes"><strong>Заметки</strong><p>${c.notes.map(n=>esc(n.text)).join('<br>')||'—'}</p></div></article>`).join('');
  const select=$('exampleSelect'), selected=select.value;
  select.innerHTML=s.prompt_examples.map((e,i)=>`<option value="${i}">${esc(e.title)}</option>`).join('');
  if (selected !== '') select.value=selected;
  if(document.activeElement!==$('limit')) $('limit').value=s.limit;
  $('reset').disabled=!!active; $('run').disabled=!!active;
  $('model').textContent=s.model_check?`${s.model_check.model}: ${s.model_check.detail}`:'Проверка модели…';
  const b=r?.budget||{};
  $('status').innerHTML=r?`<span class="badge">${esc(r.status)}</span> №${esc(r.id)} · ${r.kind==='manual'?'вручную':'по расписанию'}<p>Шаги модели: ${esc(b.model_calls)} из ${esc(b.model_limit)}; инструменты: ${esc(b.tool_calls)} из ${esc(b.tool_limit)}; токены: ${esc(b.tokens)} из ${esc(b.token_limit)}; секунды: ${Number(b.active_seconds).toFixed(1)} из ${esc(b.time_limit)}; стоимость: $${Number(b.cost_usd||0).toFixed(5)}</p><p>${esc(r.error||'')}</p>`:'Ожидает запуска';
  $('continue').hidden=r?.status!=='остановлен по лимиту'; $('planSection').hidden=!p;
  if(p) { const a=p.payload; $('plan').innerHTML=`<p>${esc(plain(a.summary))}</p><div class="cards">${a.decisions.map(d=>`<article class="card"><h3>${esc(client(d.case_id))}</h3><ul>${d.reasons.map(x=>`<li>${esc(stripClient(x, client(d.case_id)))}</li>`).join('')}</ul><ul>${d.changes.map(c=>`<li>${esc(fieldLabel(c.field))}: ${esc(value(c.from))} → ${esc(value(c.to))}</li>`).join('')}</ul></article>`).join('')}</div><h3>Не требуют внимания</h3><ul>${a.untouched.map(d=>`<li>${esc(client(d.case_id))} — ${esc(stripClient(d.reason, client(d.case_id)))}</li>`).join('')}</ul><h3>Замечания</h3>${a.remarks?.length?`<ul>${a.remarks.map(x=>`<li>${esc(plain(x))}</li>`).join('')}</ul>`:'<p>Нет замечаний</p>'}<p>Проверено на копии данных: ${p.sandbox_ok?'ок':esc(JSON.stringify(p.sandbox_report))}</p>`; $('confirm').disabled=$('reject').disabled=p.status!=='ожидает подтверждения'||!p.sandbox_ok; }
  const v=s.verify; $('verifySection').hidden=!v;
  if(v) { const z=v.report; $('verify').innerHTML=table(['Клиент','Поле','Было','Ожидалось','Факт','Статус'],(z.rows||[]).map(x=>`<tr>${td(client(x.case_id))}${td(fieldLabel(x.field))}${td(value(x.was))}${td(value(x.expected))}${td(value(x.actual))}${td(x.ok?'ок':'ошибка')}</tr>`))+`<p>Другие дела и поля не изменены: ${z.untouched_ok?'да':'нет'}</p><p>Итог: ${v.ok?'успешно':esc(z.error||'ошибка')}</p>`; }
  const q=s.question; $('questionSection').hidden=!q;
  if(q) { const selectedAnswer=document.querySelector('input[name=answer]:checked')?.value; $('question').innerHTML=`<p>${esc(q.text)}</p>${q.options.map(x=>`<label><input type="radio" name="answer" value="${esc(x)}" ${selectedAnswer===x?'checked':''}> ${esc(x)}</label><br>`).join('')}`; }
  const statuses={pending:'Ожидает запуска',started:'Выполняется',done:'Выполнено',error:'Ошибка'};
  $('schedules').innerHTML=table(['Время','Статус','Запуск','Ошибка'],s.schedule.map(x=>{const time=String(x.run_at).replace(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})$/, '$3.$2.$1 $4'); return `<tr>${td(time)}${td(x.run_status||statuses[x.status]||x.status)}${td(x.run_id==null?'—':'№'+x.run_id)}${td(x.error||'—')}</tr>`;}));
  const kinds={model:'шаг модели',tool:'инструмент',event:'событие'};
  $('journal').innerHTML=table(['№','Время','Вид','Название','Аргументы','Результат'],s.journal.map(x=>`<tr>${td(x.seq)}${td(x.ts)}${td(kinds[x.kind]||x.kind)}${td(x.name)}<td><details><summary>Показать</summary>${esc(JSON.stringify(x.args))}</details></td><td><details><summary>Показать</summary>${esc(JSON.stringify(x.result))}</details></td></tr>`));
}
$('example').onclick=()=>$('prompt').value=state.prompt_examples[Number($('exampleSelect').value)].text;
$('run').onclick=()=>post('/api/run',{prompt:$('prompt').value}); $('reset').onclick=()=>post('/api/reset'); $('saveLimit').onclick=()=>post('/api/limits',{limit:Number($('limit').value)}); $('check').onclick=()=>post('/api/check_model');
$('confirm').onclick=()=>post(`/api/plan/${state.plan.id}/confirm`,{version:state.plan.version}); $('reject').onclick=()=>post(`/api/plan/${state.plan.id}/reject`); $('answer').onclick=()=>post(`/api/run/${state.run.id}/answer`,{question_id:state.question.id,answer:document.querySelector('input[name=answer]:checked')?.value}); $('continue').onclick=()=>post(`/api/run/${state.run.id}/continue`); $('schedule').onclick=()=>post('/api/schedule',{run_at:$('runAt').value});
refresh(); setInterval(refresh,1500);
