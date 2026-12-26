import json
import os
import unittest
import uuid
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
from app import agent, db, rules, tools
from app.apply import confirm_plan, reject_plan
from app.llm import LLMError
from fake_llm import FakeLLM

def call(name, args, call_id='1'):
    return {'message':{'role':'assistant','content':None,'tool_calls':[{'id':call_id,'type':'function','function':{'name':name,'arguments':json.dumps(args,ensure_ascii=False)}}]},'usage':{'total_tokens':5},'finish_reason':'tool_calls'}

def plan(snapshot):
    return {'summary':'Проверено','decisions':[{'case_id':c['id'],'reasons':['Требует внимания'],'changes':rules.expected_changes(c)} for c in snapshot if rules.requires_attention(c)],'untouched':[{'case_id':c['id'],'reason':'Не требует внимания'} for c in snapshot if not rules.requires_attention(c)],'remarks':[]}

class Base(unittest.TestCase):
    def setUp(self):
        Path('tests/tmp').mkdir(exist_ok=True)
        self.path = 'tests/tmp/' + uuid.uuid4().hex + '.sqlite'
        with closing(db.connect(self.path)) as conn: self.seed = db.snapshot_cases(conn)
        self.payload = plan(self.seed)
    def tearDown(self):
        for suffix in ('','-journal','-wal','-shm'):
            try: os.remove(self.path + suffix)
            except FileNotFoundError: pass
    def row(self, sql, args=()):
        with closing(db.connect(self.path)) as conn: return conn.execute(sql,args).fetchone()
    def snapshot(self):
        with closing(db.connect(self.path)) as conn: return db.snapshot_cases(conn)
    def prepare(self):
        run = agent.create_run('тест',db_path=self.path)
        agent.process_run(run,FakeLLM([call('list_cases',{}),call('submit_plan',{'plan':self.payload})]),self.path)
        row = self.row('SELECT * FROM plans WHERE run_id=?',(run,))
        self.assertIsNotNone(row, self.row('SELECT error FROM runs WHERE id=?',(run,))['error'])
        return run,row['id']

class AgentTests(Base):
    def test_prepare_preserves_data(self):
        run,p = self.prepare()
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения')
        self.assertEqual(self.row('SELECT sandbox_ok FROM plans WHERE id=?',(p,))[0],1)
        self.assertEqual(self.snapshot(),self.seed)
    def test_reject(self):
        run,p = self.prepare()
        self.assertTrue(reject_plan(p,self.path)['ok'])
        self.assertEqual(self.snapshot(),self.seed)
        self.assertEqual(self.row('SELECT count(*) FROM verify_results')[0],0)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'отклонён')
    def test_limit_continue(self):
        with closing(db.connect(self.path)) as c:
            c.execute("UPDATE settings SET value='2' WHERE key='model_calls_limit'"); c.commit()
        run=agent.create_run('тест',db_path=self.path)
        agent.process_run(run,FakeLLM([call('list_cases',{}),call('get_case',{'case_id':1})]),self.path)
        row=self.row('SELECT * FROM runs WHERE id=?',(run,))
        self.assertEqual(row['status'],'остановлен по лимиту')
        self.assertIn('Сделано',row['error']); self.assertIn('Осталось',row['error'])
        agent.continue_run(run,FakeLLM([call('submit_plan',{'plan':self.payload})]),self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения')
        self.assertEqual(self.snapshot(),self.seed)
    def test_question(self):
        run=agent.create_run('тест',db_path=self.path)
        agent.process_run(run,FakeLLM([call('ask_user',{'question':'Как?','options':['Да','Нет']})]),self.path)
        q=self.row('SELECT * FROM questions WHERE run_id=?',(run,))
        with self.assertRaises(ValueError): agent.answer_question(run,q['id'],'Иное',db_path=self.path)
        agent.answer_question(run,q['id'],'Да',FakeLLM([call('submit_plan',{'plan':self.payload})]),self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения')
    def test_llm_failure(self):
        run=agent.create_run('тест',db_path=self.path)
        fake=FakeLLM([LLMError('network','failure')])
        agent.process_run(run,fake,self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ошибка')
        self.assertEqual(len(fake.calls),1)
    def test_tool_failure(self):
        run=agent.create_run('тест',db_path=self.path)
        fake=FakeLLM([call('list_cases',{})])
        with patch.object(tools,'execute_read_tool',side_effect=RuntimeError('ошибка')): agent.process_run(run,fake,self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ошибка')
        self.assertEqual(len(fake.calls),1)
    def test_active_run_rejected(self):
        agent.create_run('тест',db_path=self.path)
        with self.assertRaises(agent.ActiveRunError): agent.create_run('ещё',db_path=self.path)
    def test_invalid_plan_retried(self):
        run=agent.create_run('тест',db_path=self.path)
        bad=dict(self.payload, summary='')
        agent.process_run(run,FakeLLM([call('submit_plan',{'plan':bad}),call('submit_plan',{'plan':self.payload})]),self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения')
    def test_no_tool_is_error(self):
        run=agent.create_run('тест',db_path=self.path)
        agent.process_run(run,FakeLLM([{'message':{'role':'assistant','content':'готово'},'usage':{},'finish_reason':'stop'}]),self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ошибка')
