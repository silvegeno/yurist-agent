"""Проверка плана на копии и подтверждённая запись."""
import json
import sqlite3
from datetime import datetime
from contextlib import closing
from . import db, guard

def now():
    return datetime.now().isoformat(timespec='seconds')

def dump(value):
    return json.dumps(value, ensure_ascii=False)

def apply_ops(conn, plan_id, payload, now_iso):
    count = 0
    for decision in payload['decisions']:
        case_id = decision['case_id']
        for change in decision['changes']:
            row = conn.execute('SELECT priority,next_step FROM cases WHERE id=?', (case_id,)).fetchone()
            priority, step = row['priority'], row['next_step']
            if change['field'] == 'priority': priority = change['to']
            elif change['field'] == 'next_step': step = change['to']
            else: raise ValueError('Недопустимое поле')
            conn.execute('UPDATE cases SET priority=?,next_step=? WHERE id=?', (priority,step,case_id))
            conn.execute('INSERT INTO applied_ops VALUES (?,?,?,?,?,?)', (plan_id,case_id,change['field'],change['from'],change['to'],now_iso))
            count += 1
    return count

def verify_after_write(conn, plan_id, snapshot, payload):
    current = {row['id']:row for row in db.snapshot_cases(conn)}
    before = {row['id']:row for row in snapshot}
    changes = {(d['case_id'], c['field']):c for d in payload['decisions'] for c in d['changes']}
    rows = []
    for (case_id, field), change in changes.items():
        actual = current.get(case_id, {}).get(field)
        rows.append(dict(case_id=case_id,name=before[case_id]['name'],field=field,was=change['from'],expected=change['to'],actual=actual,ok=actual == change['to']))
    other = []
    for case_id in before.keys() | current.keys():
        old, new = before.get(case_id), current.get(case_id)
        if old is None or new is None:
            other.append({'case_id':case_id,'field':'row','was':old,'actual':new})
            continue
        for field in old:
            if (case_id, field) not in changes and old[field] != new[field]:
                other.append({'case_id':case_id,'field':field,'was':old[field],'actual':new[field]})
    return {'ok':all(r['ok'] for r in rows) and not other,'rows':rows,'untouched_ok':not other,'changed_other':other}

def sandbox_preview(payload, snapshot, db_path=None):
    with closing(db.connect(db_path)) as source, closing(sqlite3.connect(':memory:')) as copy:
        source.backup(copy)
        copy.row_factory = sqlite3.Row
        try:
            apply_ops(copy, -1, payload, now())
            report = verify_after_write(copy, -1, snapshot, payload)
        except Exception as e:
            report = {'ok':False,'rows':[],'untouched_ok':False,'changed_other':[], 'errors':[str(e)]}
        return report['ok'], report

def confirm_plan(plan_id, version=None, db_path=None):
    with closing(db.connect(db_path)) as conn:
        try:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM plans WHERE id=?', (plan_id,)).fetchone()
            if row is None: raise ValueError('План не найден')
            plan = dict(row)
            if plan['status'] in ('применён','отклонён'):
                conn.rollback()
                return {'ok':False,'status':plan['status'],'message':'План уже ' + plan['status'], 'report':None}
            if version is not None and version != plan['version']:
                conn.rollback()
                return {'ok':False,'status':plan['status'],'message':'Версия плана не совпадает','report':None}
            snapshot, payload = json.loads(plan['snapshot_json']), json.loads(plan['payload_json'])
            current = db.snapshot_cases(conn)
            if current != snapshot:
                conn.execute("UPDATE plans SET status='устарел',decided_at=? WHERE id=?", (now(),plan_id))
                conn.execute("UPDATE runs SET status='ошибка',error=?,updated_at=? WHERE id=?", ('Данные изменились после подготовки плана',now(),plan['run_id']))
                conn.execute("INSERT INTO tool_log (run_id,seq,ts,kind,name,ok) SELECT ?,COALESCE(MAX(seq),0)+1,?,'event','Устарел',1 FROM tool_log WHERE run_id=?",(plan['run_id'],now(),plan['run_id']))
                conn.commit()
                return {'ok':False,'status':'устарел','message':'Данные изменились после подготовки плана','report':None,'resume_required':True}
            checked = dict(plan)
            if checked['status'] == 'ошибка записи': checked['status'] = 'ожидает подтверждения'
            errors = guard.validate_apply(checked,snapshot,current)
            if errors:
                conn.rollback()
                return {'ok':False,'status':plan['status'],'message':'; '.join(errors),'report':None}
            count = apply_ops(conn,plan_id,payload,now())
            conn.execute("UPDATE plans SET status='применён',decided_at=? WHERE id=?",(now(),plan_id))
            conn.commit()
        except Exception as e:
            conn.rollback()
            if 'plan' in locals():
                conn.execute("UPDATE plans SET status='ошибка записи' WHERE id=?",(plan_id,))
                conn.execute("UPDATE runs SET status='ошибка',error=?,updated_at=? WHERE id=?",(str(e),now(),plan['run_id']))
                conn.commit()
            return {'ok':False,'status':'ошибка записи','message':str(e),'report':None}
    with closing(db.connect(db_path)) as conn:
        try:
            report = verify_after_write(conn,plan_id,snapshot,payload)
        except Exception as e:
            report = {'error':str(e)}
            message = 'Проверка после записи не выполнена: ' + str(e)
            conn.execute('INSERT INTO verify_results (plan_id,run_id,ok,report_json,created_at) VALUES (?,?,?,?,?)',(plan_id,plan['run_id'],0,dump(report),now()))
            conn.execute("UPDATE runs SET status='ошибка',error=?,updated_at=? WHERE id=?",(message,now(),plan['run_id']))
            conn.commit()
            return {'ok':False,'status':'ошибка проверки','message':message,'report':report}
        conn.execute('INSERT INTO verify_results (plan_id,run_id,ok,report_json,created_at) VALUES (?,?,?,?,?)',(plan_id,plan['run_id'],int(report['ok']),dump(report),now()))
        status = 'применён' if report['ok'] else 'ошибка записи'
        conn.execute('UPDATE plans SET status=?,decided_at=? WHERE id=?',(status,now(),plan_id))
        conn.execute('UPDATE runs SET status=?,outcome=?,updated_at=? WHERE id=?',('завершён' if report['ok'] else 'ошибка',f'Применено операций: {count}',now(),plan['run_id']))
        conn.commit()
        return {'ok':report['ok'],'status':status,'message':f'Применено операций: {count}', 'report':report}

def reject_plan(plan_id, db_path=None):
    with closing(db.connect(db_path)) as conn:
        row = conn.execute('SELECT run_id,status FROM plans WHERE id=?',(plan_id,)).fetchone()
        if not row or row['status'] != 'ожидает подтверждения':
            return {'ok':False,'message':'План не ожидает подтверждения'}
        conn.execute("UPDATE plans SET status='отклонён',decided_at=? WHERE id=?",(now(),plan_id))
        conn.execute("UPDATE runs SET status='отклонён',outcome=?,updated_at=? WHERE id=?",('План отклонён. Данные не изменены.',now(),row['run_id']))
        conn.commit()
        return {'ok':True,'status':'отклонён'}

