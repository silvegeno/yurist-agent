import json
from contextlib import closing
from unittest.mock import patch
from app import agent, apply, db, tools, config
from fake_llm import FakeLLM
from test_agent import Base, call

class FixTests(Base):
    def history(self,run): return json.loads(self.row('SELECT messages_json FROM runs WHERE id=?',(run,))[0])
    def check_history(self,history):
        for i,m in enumerate(history):
            if m.get('tool_calls'):
                following=[]
                for x in history[i+1:]:
                    if x['role']!='tool': break
                    following.append(x['tool_call_id'])
                self.assertCountEqual([c['id'] for c in m['tool_calls']],following)
    def multi(self,*responses):
        m=responses[0]
        m['message']['tool_calls']=[r['message']['tool_calls'][0] for r in responses]
        return m
    def test_multi_plan(self):
        run=agent.create_run('x',db_path=self.path)
        agent.process_run(run,FakeLLM([self.multi(call('list_cases',{},'a'),call('submit_plan',{'plan':self.payload},'b'))]),self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения'); self.check_history(self.history(run))
    def test_question_and_resume(self):
        run=agent.create_run('x',db_path=self.path)
        agent.process_run(run,FakeLLM([self.multi(call('ask_user',{'question':'Как?','options':['Да','Нет']},'a'),call('list_cases',{},'b'))]),self.path)
        self.check_history(self.history(run)); q=self.row('SELECT id FROM questions WHERE run_id=?',(run,))[0]
        agent.answer_question(run,q,'Да',FakeLLM([call('submit_plan',{'plan':self.payload})]),self.path); self.check_history(self.history(run))
    def test_multi_limit(self):
        with patch.object(config,'TOOL_CALL_LIMIT',1):
            run=agent.create_run('x',db_path=self.path)
            agent.process_run(run,FakeLLM([self.multi(call('list_cases',{},'a'),call('list_cases',{},'b'))]),self.path)
            self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'остановлен по лимиту'); self.check_history(self.history(run))
            agent.continue_run(run,FakeLLM([call('submit_plan',{'plan':self.payload})]),self.path)
            self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения')
    def test_time_continue(self):
        run=agent.create_run('x',db_path=self.path)
        with closing(db.connect(self.path)) as c:
            b=json.loads(c.execute('SELECT budget_json FROM runs WHERE id=?',(run,)).fetchone()[0]); b['active_seconds']=b['time_limit']; c.execute('UPDATE runs SET budget_json=? WHERE id=?',(json.dumps(b),run)); c.commit()
        agent.process_run(run,FakeLLM([]),self.path); agent.continue_run(run,FakeLLM([call('submit_plan',{'plan':self.payload})]),self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения')
    def test_verification_exception(self):
        run,p=self.prepare()
        with patch.object(apply,'verify_after_write',side_effect=RuntimeError('сбой')): result=apply.confirm_plan(p,db_path=self.path)
        self.assertEqual(result['status'],'ошибка проверки'); self.assertEqual(self.row('SELECT status FROM plans WHERE id=?',(p,))[0],'применён'); self.assertEqual(self.row('SELECT ok FROM verify_results WHERE plan_id=?',(p,))[0],0)
    def test_reasoning_filtered_and_cost(self):
        run=agent.create_run('x',db_path=self.path); response=call('submit_plan',{'plan':self.payload}); response['message'].update(reasoning='secret',reasoning_details=['secret']); response['usage']['cost']=0.3
        agent.process_run(run,FakeLLM([response]),self.path); row=self.row('SELECT messages_json,budget_json FROM runs WHERE id=?',(run,)); self.assertNotIn('reasoning',row[0]); self.assertEqual(json.loads(row[1])['cost_usd'],0.3)
    def test_read_missing(self):
        with closing(db.connect(self.path)) as c:
            self.assertEqual(tools.execute_read_tool('get_case',{'case_id':'999'},c),{'error':'дело 999 не найдено'}); c.execute('DELETE FROM notes WHERE case_id=1'); self.assertEqual(tools.execute_read_tool('get_case_notes',{'case_id':'1'},c),{'notes':[]})

class CostTests(__import__('unittest').TestCase):
    def test_cost_and_default(self):
        from app.llm import LLMClient
        import io
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self,*args): self.close()
        for usage,expected in [({'cost':0.125},0.125),({},0)]:
            body=json.dumps({'choices':[{'message':{'role':'assistant'}}],'usage':usage}).encode()
            with patch('urllib.request.urlopen',return_value=Response(body)):
                self.assertEqual(LLMClient(api_key='test').chat([],[])['usage']['cost'],expected)
