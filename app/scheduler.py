"""Однократные отложенные запуски."""
import sqlite3
from contextlib import closing
from datetime import datetime
from . import agent, db
from .apply import now
from .tools import PROMPT_TEXT

def create_schedule(run_at, db_path=None):
    try:
        if datetime.strptime(run_at,'%Y-%m-%dT%H:%M').strftime('%Y-%m-%dT%H:%M') != run_at: raise ValueError()
    except (ValueError,TypeError):
        return {'ok':False,'message':'Неверный формат даты и времени'}
    with closing(db.connect(db_path)) as conn:
        try:
            conn.execute("INSERT INTO schedule (run_at,status,created_at) VALUES (?,'pending',?)",(run_at,now()))
            conn.commit()
        except sqlite3.IntegrityError:
            return {'ok':False,'message':'Дубль не создан: задание на это время уже есть'}
    return {'ok':True,'message':'Запуск назначен на ' + run_at}

def tick(now_iso=None, db_path=None, llm=None):
    current = now_iso or now()
    with closing(db.connect(db_path)) as conn:
        ids = [r['id'] for r in conn.execute("SELECT id FROM schedule WHERE status='pending' AND run_at<=? ORDER BY run_at,id",(current,))]
    runs = []
    for schedule_id in ids:
        with closing(db.connect(db_path)) as conn:
            count = conn.execute("UPDATE schedule SET status='started',started_at=? WHERE id=? AND status='pending'",(current,schedule_id)).rowcount
            conn.commit()
        if not count: continue
        try:
            run_id = agent.create_run(PROMPT_TEXT,kind='schedule',schedule_id=schedule_id,db_path=db_path)
            runs.append(run_id)
            agent.process_run(run_id,llm=llm,db_path=db_path)
            with closing(db.connect(db_path)) as conn:
                row = conn.execute('SELECT status,error FROM runs WHERE id=?',(run_id,)).fetchone()
                success = row['status'] in ('ожидает подтверждения','завершён')
                conn.execute('UPDATE schedule SET status=?,run_id=?,finished_at=?,error=? WHERE id=?',('done' if success else 'error',run_id,now(),None if success else (row['error'] or row['status']),schedule_id))
                conn.commit()
        except Exception as e:
            detail = f'Пропущен: уже идёт запуск №{e.number}' if isinstance(e,agent.ActiveRunError) else str(e)
            with closing(db.connect(db_path)) as conn:
                conn.execute("UPDATE schedule SET status='error',finished_at=?,error=? WHERE id=?",(now(),detail,schedule_id))
                conn.commit()
    return runs

def run_forever(stop_event, db_path=None, poll=1.0, llm_factory=None):
    while not stop_event.is_set():
        tick(db_path=db_path, llm=llm_factory() if llm_factory else None)
        stop_event.wait(poll)
