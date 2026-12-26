"""Локальный HTTP API и фоновые задачи."""
import json
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from app import agent, apply, config, db, llm, scheduler, tools

ROOT = Path(__file__).resolve().parent

def create_server(port=None, db_path=None, llm_factory=None):
    factory = llm_factory or llm.LLMClient
    with closing(db.connect(db_path)): pass
    lock = threading.RLock()
    model = {'value': None}
    stop = threading.Event()
    def check():
        value = llm.check_model(factory())
        model['value'] = value
        return value
    def background(fn, run_id, *args):
        def work():
            try: fn(run_id, *args, llm=factory(), db_path=db_path)
            except Exception as e:
                with closing(db.connect(db_path)) as c:
                    agent.log(c,run_id,'event','Ошибка фоновой задачи',result=str(e),ok=False)
                    c.execute("UPDATE runs SET status='ошибка',error=? WHERE id=?",(str(e),run_id)); c.commit()
        threading.Thread(target=work,daemon=True).start()
    def journal(c, run_id, short=False):
        rows=[]
        for row in c.execute('SELECT seq,ts,kind,name,args_json,result_json,ok,duration_ms FROM tool_log WHERE run_id=? ORDER BY seq',(run_id,)):
            item=dict(row)
            for k in ('args','result'):
                raw=item.pop(k+'_json')
                item[k]=json.loads(raw) if raw is not None else None
                if short and k=='result' and raw and len(raw)>600: item[k]=raw[:600]+'…'
            rows.append(item)
        return rows
    def state():
        with closing(db.connect(db_path)) as c:
            cases=db.snapshot_cases(c)
            for case in cases:
                case['notes']=[dict(x) for x in c.execute('SELECT id,case_id,text FROM notes WHERE case_id=? ORDER BY id',(case['id'],))]
            row=c.execute('SELECT * FROM runs ORDER BY id DESC LIMIT 1').fetchone()
            run=plan=question=verify=None; logs=[]
            if row:
                run={k:row[k] for k in ('id','kind','status','prompt','error')}
                run.update(progress=json.loads(row['progress_json']) if row['progress_json'] else None,budget=json.loads(row['budget_json']))
                p=c.execute('SELECT * FROM plans WHERE run_id=? ORDER BY id DESC LIMIT 1',(row['id'],)).fetchone()
                if p:
                    plan={k:p[k] for k in ('id','version','status','sandbox_ok','decided_at')}
                    plan.update(payload=json.loads(p['payload_json']),sandbox_report=json.loads(p['sandbox_report_json']) if p['sandbox_report_json'] else None)
                    v=c.execute('SELECT * FROM verify_results WHERE plan_id=? ORDER BY id DESC LIMIT 1',(p['id'],)).fetchone()
                    if v: verify={'ok':bool(v['ok']),'report':json.loads(v['report_json'])}
                q=c.execute("SELECT id,text,options_json FROM questions WHERE run_id=? AND status='open' ORDER BY id DESC LIMIT 1",(row['id'],)).fetchone()
                if q: question={'id':q['id'],'text':q['text'],'options':json.loads(q['options_json'])}
                logs=journal(c,row['id'],True)
            schedules=[dict(x) for x in c.execute('SELECT s.id,s.run_at,s.status,s.run_id,r.status AS run_status,s.error FROM schedule s LEFT JOIN runs r ON r.id=s.run_id ORDER BY s.run_at')]
            return dict(model_check=model['value'],cases=cases,limit=int(c.execute("SELECT value FROM settings WHERE key='model_calls_limit'").fetchone()[0]),prompt_example=tools.PROMPT_TEXT,prompt_examples=tools.PROMPT_EXAMPLES,run=run,plan=plan,question=question,verify=verify,schedule=schedules,journal=logs,limits=dict(TOOL_CALL_LIMIT=config.TOOL_CALL_LIMIT,TOKEN_LIMIT=config.TOKEN_LIMIT,TIME_LIMIT_SEC=config.TIME_LIMIT_SEC))
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def send_json(self,obj,status=200):
            data=json.dumps(obj,ensure_ascii=False).encode('utf-8'); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
        def do_GET(self):
            try:
                url=urlparse(self.path)
                if url.path in ('/','/app.js','/style.css'):
                    file={'/':'index.html','/app.js':'app.js','/style.css':'style.css'}[url.path]; data=(ROOT/'web'/file).read_bytes()
                    self.send_response(200); self.send_header('Content-Type',{'index.html':'text/html','app.js':'text/javascript','style.css':'text/css'}[file]+'; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data); return
                if url.path=='/api/state': return self.send_json(state())
                if url.path=='/api/journal':
                    run_id=int(parse_qs(url.query)['run_id'][0])
                    with closing(db.connect(db_path)) as c: return self.send_json({'ok':True,'journal':journal(c,run_id)})
                self.send_json({'ok':False,'message':'Не найдено'},404)
            except (ValueError,KeyError,IndexError): self.send_json({'ok':False,'message':'Некорректный запрос'},400)
            except Exception as e: self.send_json({'ok':False,'message':str(e)},500)
        def do_POST(self):
            try:
                n=int(self.headers.get('Content-Length','0')); body=json.loads(self.rfile.read(n) or b'{}'); path=urlparse(self.path).path; parts=path.strip('/').split('/')
                if not isinstance(body,dict): raise ValueError('Ожидается объект JSON')
                if path=='/api/check_model': return self.send_json(check())
                if path=='/api/run':
                    prompt=body.get('prompt','')
                    if not isinstance(prompt,str) or not prompt.strip(): raise ValueError('Введите поручение')
                    result=model['value']
                    if not result or not result['ok']: result=check()
                    if not result['ok']: return self.send_json({'ok':False,'message':'Модель недоступна: '+result['detail']},503)
                    with lock:
                        try: run_id=agent.create_run(prompt,db_path=db_path)
                        except agent.ActiveRunError as e: return self.send_json({'ok':False,'message':str(e),'active_run':{'id':e.number,'status':e.status}},409)
                    background(agent.process_run,run_id); return self.send_json({'ok':True,'run_id':run_id})
                if path=='/api/reset':
                    with lock, closing(db.connect(db_path)) as c:
                        row=c.execute('SELECT id FROM runs WHERE status IN (?,?,?) ORDER BY id LIMIT 1',agent.ACTIVE).fetchone()
                        if row: return self.send_json({'ok':False,'message':f'Идёт запуск №{row[0]}: дождитесь решения'},409)
                        db.reset_dataset(c)
                    return self.send_json({'ok':True,'message':'Исходные данные восстановлены'})
                if path=='/api/limits':
                    limit=body.get('limit')
                    if type(limit) is not int or not 1<=limit<=50: raise ValueError('Лимит должен быть целым числом от 1 до 50')
                    with closing(db.connect(db_path)) as c: c.execute("UPDATE settings SET value=? WHERE key='model_calls_limit'",(str(limit),)); c.commit()
                    return self.send_json({'ok':True,'limit':limit})
                if path=='/api/schedule': return self.send_json(scheduler.create_schedule(body.get('run_at'),db_path))
                if len(parts)==4 and parts[:2]==['api','plan']:
                    plan_id=int(parts[2])
                    if parts[3]=='confirm':
                        result=apply.confirm_plan(plan_id,body.get('version'),db_path)
                        if result.get('resume_required'):
                            with closing(db.connect(db_path)) as c: run_id=c.execute('SELECT run_id FROM plans WHERE id=?',(plan_id,)).fetchone()[0]
                            background(agent.resume_after_stale,run_id)
                        return self.send_json(result)
                    if parts[3]=='reject': return self.send_json(apply.reject_plan(plan_id,db_path))
                if len(parts)==4 and parts[:2]==['api','run']:
                    run_id=int(parts[2])
                    with closing(db.connect(db_path)) as c:
                        row=c.execute('SELECT status FROM runs WHERE id=?',(run_id,)).fetchone()
                        if parts[3]=='answer':
                            q=c.execute("SELECT options_json FROM questions WHERE id=? AND run_id=? AND status='open'",(body.get('question_id'),run_id)).fetchone()
                            if not row or row[0]!='ожидает ответа' or not q or body.get('answer') not in json.loads(q[0]): raise ValueError('Недопустимый ответ')
                            background(agent.answer_question,run_id,body['question_id'],body['answer']); return self.send_json({'ok':True})
                        if parts[3]=='continue':
                            if not row or row[0]!='остановлен по лимиту': return self.send_json({'ok':False,'message':'Запуск не остановлен по лимиту'},409)
                            background(agent.continue_run,run_id); return self.send_json({'ok':True})
                self.send_json({'ok':False,'message':'Не найдено'},404)
            except (ValueError,TypeError,json.JSONDecodeError) as e: self.send_json({'ok':False,'message':str(e)},400)
            except Exception as e: self.send_json({'ok':False,'message':str(e)},500)
    server=ThreadingHTTPServer(('127.0.0.1',config.PORT if port is None else port),Handler)
    server.daemon_threads=True; server.stop_event=stop
    original_close=server.server_close
    def close(): stop.set(); original_close()
    server.server_close=close
    threading.Thread(target=check,daemon=True).start()
    threading.Thread(target=scheduler.run_forever,kwargs={'stop_event':stop,'db_path':db_path,'poll':1.0,'llm_factory':factory},daemon=True).start()
    thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    return server,thread

if __name__=='__main__':
    server,thread=create_server()
    print(f'http://127.0.0.1:{server.server_port}',flush=True)
    try: thread.join()
    except KeyboardInterrupt: server.shutdown(); server.server_close()
