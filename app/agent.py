"""Цикл модели, контроль бюджета и сохранение контрольных точек."""
import json
import time
from contextlib import closing
from . import config, db, guard, tools
from .apply import dump, now, sandbox_preview
from .llm import LLMClient

ACTIVE = ('выполняется','ожидает ответа','ожидает подтверждения')

class ActiveRunError(Exception):
    def __init__(self, number, status):
        self.number, self.status = number, status
        super().__init__(f'Уже идёт запуск №{number}: {status}')

def log(conn, run_id, kind, name, args=None, result=None, ok=True, duration=None):
    conn.execute('INSERT INTO tool_log (run_id,seq,ts,kind,name,args_json,result_json,ok,duration_ms) SELECT ?,COALESCE(MAX(seq),0)+1,?,?,?,?,?,?,? FROM tool_log WHERE run_id=?', (run_id,now(),kind,name,dump(args) if args is not None else None,dump(result) if result is not None else None,int(ok),duration,run_id))

def create_run(prompt, kind='manual', schedule_id=None, db_path=None):
    with closing(db.connect(db_path)) as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT id,status FROM runs WHERE status IN (?,?,?) ORDER BY id LIMIT 1',ACTIVE).fetchone()
        if row:
            conn.rollback()
            raise ActiveRunError(row['id'],row['status'])
        limit = int(conn.execute("SELECT value FROM settings WHERE key='model_calls_limit'").fetchone()[0])
        budget = dict(model_calls=0,tool_calls=0,tokens=0,active_seconds=0,model_limit=limit,tool_limit=config.TOOL_CALL_LIMIT,token_limit=config.TOKEN_LIMIT,time_limit=config.TIME_LIMIT_SEC,cost_usd=0.0)
        messages = [{'role':'system','content':tools.SYSTEM_PROMPT},{'role':'user','content':prompt}]
        cursor = conn.execute('INSERT INTO runs (kind,schedule_id,prompt,status,messages_json,budget_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',(kind,schedule_id,prompt,'выполняется',dump(messages),dump(budget),now(),now()))
        run_id = cursor.lastrowid
        log(conn,run_id,'event','Запуск создан')
        conn.commit()
        return run_id

def save(conn, run_id, messages, budget, status=None, error=None, progress=None):
    conn.execute('UPDATE runs SET messages_json=?,budget_json=?,status=COALESCE(?,status),error=?,progress_json=?,updated_at=? WHERE id=?',(dump(messages),dump(budget),status,error,dump(progress) if progress else None,now(),run_id))
    conn.commit()

def normalize_messages(messages, reason='не выполнялось: ожидает решения пользователя'):
    for i in range(len(messages)-1, -1, -1):
        message = messages[i]
        if message.get('role') != 'assistant' or not message.get('tool_calls'):
            continue
        end = i + 1
        while end < len(messages) and messages[end].get('role') == 'tool':
            end += 1
        answered = {m.get('tool_call_id') for m in messages[i+1:end]}
        missing = [{'role':'tool','tool_call_id':c['id'],'content':dump({'ok':False,'skipped':reason})}
                   for c in message['tool_calls'] if c['id'] not in answered]
        messages[end:end] = missing
    return messages

def stop_limit(conn, run_id, messages, budget):
    normalize_messages(messages, 'не выполнялось: исчерпан лимит')
    progress = {'сделано':[f"Вызовов модели: {budget['model_calls']}", f"Вызовов инструментов: {budget['tool_calls']}"], 'осталось':['Сформировать план и дождаться подтверждения']}
    message = 'Сделано: ' + ', '.join(progress['сделано']) + '. Осталось: ' + ', '.join(progress['осталось'])
    log(conn,run_id,'event','Лимит достигнут',result=progress)
    save(conn,run_id,messages,budget,'остановлен по лимиту',message,progress)

def process_run(run_id, llm=None, db_path=None):
    llm = llm or LLMClient()
    with closing(db.connect(db_path)) as conn:
        run = conn.execute('SELECT * FROM runs WHERE id=?',(run_id,)).fetchone()
        if not run or run['status'] != 'выполняется': return
        messages, budget = json.loads(run['messages_json']), json.loads(run['budget_json'])
        for key, value in (('tool_limit',config.TOOL_CALL_LIMIT),('token_limit',config.TOKEN_LIMIT),('time_limit',config.TIME_LIMIT_SEC),('cost_usd',0.0)):
            budget.setdefault(key,value)
        while True:
            if budget['model_calls'] >= budget['model_limit'] or budget['tool_calls'] >= budget['tool_limit'] or budget['tokens'] >= budget['token_limit'] or budget['active_seconds'] >= budget['time_limit']:
                stop_limit(conn,run_id,messages,budget)
                return
            normalize_messages(messages)
            start = time.monotonic()
            try:
                budget['model_calls'] += 1
                response = llm.chat(messages,tools.TOOL_SCHEMAS)
                elapsed = time.monotonic()-start
                budget['active_seconds'] += elapsed
                budget['tokens'] += response.get('usage',{}).get('total_tokens',0) or 0
                budget['cost_usd'] += float(response.get('usage',{}).get('cost',0) or 0)
                message = {k:v for k,v in response['message'].items() if k in ('role','content','tool_calls','name')}
                response = dict(response, message=message)
                log(conn,run_id,'model','Шаг модели',result=response,duration=round(elapsed*1000))
                messages.append(message)
                save(conn,run_id,messages,budget)
                calls = message.get('tool_calls') or []
                if not calls:
                    save(conn,run_id,messages,budget,'ошибка','Модель завершила ответ без плана: ' + str(message.get('content') or ''))
                    return
                for call in calls:
                    if budget['tool_calls'] >= budget['tool_limit'] or budget['active_seconds'] >= budget['time_limit'] or budget['tokens'] >= budget['token_limit']:
                        stop_limit(conn,run_id,messages,budget)
                        return
                    start = time.monotonic()
                    budget['tool_calls'] += 1
                    name = call['function']['name']
                    args = json.loads(call['function'].get('arguments') or '{}')
                    if name in tools.READ_TOOLS:
                        result = tools.execute_read_tool(name,args,conn)
                    elif name == 'submit_plan':
                        payload = args['plan']
                        snapshot = db.snapshot_cases(conn)
                        errors = guard.validate_plan(payload,snapshot)
                        if not errors:
                            ok, report = sandbox_preview(payload,snapshot,db_path)
                            if not ok: errors = ['Проверка песочницы не прошла: ' + dump(report)]
                        result = {'ok':False,'errors':errors} if errors else {'ok':True}
                        if not errors:
                            version = conn.execute('SELECT COALESCE(MAX(version),0)+1 FROM plans WHERE run_id=?',(run_id,)).fetchone()[0]
                            conn.execute('INSERT INTO plans (run_id,version,status,payload_json,snapshot_json,sandbox_ok,sandbox_report_json,created_at) VALUES (?,?,?,?,?,?,?,?)',(run_id,version,'ожидает подтверждения',dump(payload),dump(snapshot),1,dump(report),now()))
                    elif name == 'ask_user':
                        question, options = args['question'], args['options']
                        if not isinstance(question,str) or not question.strip() or not isinstance(options,list) or not 2 <= len(options) <= 5 or any(not isinstance(x,str) or not x.strip() for x in options):
                            result = {'ok':False,'errors':['Нужны вопрос и от 2 до 5 непустых вариантов']}
                        else:
                            conn.execute("INSERT INTO questions (run_id,text,options_json,status,created_at) VALUES (?,?,?,'open',?)",(run_id,question,dump(options),now()))
                            result = None
                    else:
                        raise ValueError('Неизвестный инструмент: ' + name)
                    elapsed = time.monotonic()-start
                    budget['active_seconds'] += elapsed
                    log(conn,run_id,'tool',name,args,result,duration=round(elapsed*1000))
                    if result is not None:
                        messages.append({'role':'tool','tool_call_id':call['id'],'content':dump(result)})
                    if name == 'submit_plan' and result['ok']:
                        log(conn,run_id,'event','План принят кодом')
                        normalize_messages(messages)
                        save(conn,run_id,messages,budget,'ожидает подтверждения')
                        return
                    if name == 'ask_user' and result is None:
                        log(conn,run_id,'event','Вопрос задан')
                        normalize_messages(messages)
                        save(conn,run_id,messages,budget,'ожидает ответа')
                        return
                    save(conn,run_id,messages,budget)
            except Exception as e:
                budget['active_seconds'] += time.monotonic()-start
                progress = {'сделано':['Выполненные шаги сохранены в журнале'], 'осталось':['Подготовить план']}
                log(conn,run_id,'event','Ошибка',result=str(e),ok=False)
                save(conn,run_id,messages,budget,'ошибка',str(e),progress)
                return

def answer_question(run_id, question_id, answer, llm=None, db_path=None):
    with closing(db.connect(db_path)) as conn:
        row = conn.execute("SELECT q.*,r.messages_json,r.status AS run_status FROM questions q JOIN runs r ON r.id=q.run_id WHERE q.id=? AND q.run_id=?",(question_id,run_id)).fetchone()
        if not row or row['status'] != 'open' or row['run_status'] != 'ожидает ответа' or answer not in json.loads(row['options_json']):
            raise ValueError('Недопустимый ответ')
        messages = json.loads(row['messages_json'])
        assistant = next(m for m in reversed(messages) if m.get('role') == 'assistant' and any(c['function']['name'] == 'ask_user' for c in m.get('tool_calls',[])))
        call = next(c for c in assistant['tool_calls'] if c['function']['name'] == 'ask_user')
        response = next(m for m in messages[messages.index(assistant)+1:] if m.get('role') == 'tool' and m.get('tool_call_id') == call['id'])
        response['content'] = dump({'answer':answer})
        normalize_messages(messages)
        conn.execute("UPDATE questions SET status='answered',answer=?,answered_at=? WHERE id=?",(answer,now(),question_id))
        conn.execute("UPDATE runs SET status='выполняется',messages_json=?,updated_at=? WHERE id=?",(dump(messages),now(),run_id))
        conn.commit()
    process_run(run_id,llm,db_path)

def continue_run(run_id, llm=None, db_path=None):
    with closing(db.connect(db_path)) as conn:
        row = conn.execute('SELECT status,budget_json FROM runs WHERE id=?',(run_id,)).fetchone()
        if not row or row['status'] != 'остановлен по лимиту': raise ValueError('Запуск не остановлен по лимиту')
        budget = json.loads(row['budget_json'])
        limit = int(conn.execute("SELECT value FROM settings WHERE key='model_calls_limit'").fetchone()[0])
        budget['model_limit'] += limit
        for key, amount in (('tool_limit',config.TOOL_CALL_LIMIT),('token_limit',config.TOKEN_LIMIT),('time_limit',config.TIME_LIMIT_SEC)):
            budget[key] = budget.get(key, amount) + amount
        conn.execute("UPDATE runs SET status='выполняется',budget_json=?,updated_at=? WHERE id=?",(dump(budget),now(),run_id))
        conn.commit()
    process_run(run_id,llm,db_path)

def resume_after_stale(run_id, llm=None, db_path=None):
    with closing(db.connect(db_path)) as conn:
        row = conn.execute("SELECT r.messages_json FROM runs r JOIN plans p ON p.run_id=r.id WHERE r.id=? AND p.status='устарел' ORDER BY p.id DESC LIMIT 1",(run_id,)).fetchone()
        if not row: raise ValueError('Устаревший план не найден')
        messages = json.loads(row['messages_json'])
        messages.append({'role':'user','content':'Данные изменились после подготовки плана: снимок дел больше не совпадает. Сформируй обновлённый план заново.'})
        conn.execute("UPDATE runs SET status='выполняется',messages_json=?,error=NULL,updated_at=? WHERE id=?",(dump(messages),now(),run_id))
        conn.commit()
    process_run(run_id,llm,db_path)





