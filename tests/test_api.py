import json, threading, time, urllib.request, urllib.error
from contextlib import closing
from app import db, agent, tools
from fake_llm import FakeLLM
from test_agent import Base, call
from server import create_server

class ApiTests(Base):
    def setUp(self):
        super().setUp()
        payload=self.payload
        class Client:
            model='fake'
            def chat(self,messages,schemas):
                if schemas and schemas[0]['function']['name']=='test_tool': return call('test_tool',{})
                return call('submit_plan',{'plan':payload})
        self.server,self.thread=create_server(port=0,db_path=self.path,llm_factory=Client)
        self.url='http://127.0.0.1:'+str(self.server.server_port)
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(); super().tearDown()
    def req(self,path,body=None):
        request=urllib.request.Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(request,timeout=3) as r: return r.status,r.read().decode('utf-8-sig')
        except urllib.error.HTTPError as e: return e.code,e.read().decode('utf-8')
    def get(self,path): return json.loads(self.req(path)[1])
    def post(self,path,body={}):
        code,text=self.req(path,body); return code,json.loads(text)
    def start(self):
        code,data=self.post('/api/run',{'prompt':'тест'}); self.assertEqual(code,200)
        for _ in range(100):
            s=self.get('/api/state')
            if s['plan']: return s
            time.sleep(.02)
        self.fail('План не создан')
    def test_static(self):
        self.assertIn('вымышлен',self.req('/')[1]); self.assertEqual(self.req('/app.js')[0],200)
    def test_prompt_examples(self):
        state = self.get('/api/state')
        examples = state['prompt_examples']
        self.assertIsInstance(examples, list)
        self.assertEqual(len(examples), 4)
        self.assertTrue(all(item.get('title') and item.get('text') for item in examples))
        self.assertEqual(len({item['title'] for item in examples}), 4)
        self.assertEqual(examples[0]['text'], tools.PROMPT_TEXT)
        self.assertEqual(state['prompt_example'], tools.PROMPT_TEXT)
    def test_empty(self): self.assertEqual(self.post('/api/run',{'prompt':''})[0],400)
    def test_run_and_conflict(self):
        s=self.start(); self.assertEqual(s['plan']['status'],'ожидает подтверждения'); self.assertTrue(s['journal']); self.assertEqual(self.post('/api/run',{'prompt':'ещё'})[0],409); self.assertEqual(self.post('/api/reset')[0],409)
    def test_limits(self):
        self.assertEqual(self.post('/api/limits',{'limit':3})[0],200); self.assertEqual(self.get('/api/state')['limit'],3); self.assertEqual(self.post('/api/limits',{'limit':0})[0],400)
    def test_schedule(self):
        self.assertTrue(self.post('/api/schedule',{'run_at':'2099-01-01T10:00'})[1]['ok']); self.assertIn('Дубль',self.post('/api/schedule',{'run_at':'2099-01-01T10:00'})[1]['message'])
    def test_confirm_reset(self):
        s=self.start(); p=s['plan']; self.assertTrue(self.post(f"/api/plan/{p['id']}/confirm",{'version':p['version']})[1]['ok']); self.assertNotEqual(self.get('/api/state')['cases'][0]['priority'],self.seed[0]['priority']); self.assertTrue(self.post('/api/reset')[1]['ok']); self.assertEqual(self.get('/api/state')['cases'][0]['priority'],self.seed[0]['priority'])
    def test_reject(self):
        s=self.start(); self.assertTrue(self.post(f"/api/plan/{s['plan']['id']}/reject")[1]['ok'])
    def test_journal(self):
        s=self.start(); self.assertTrue(self.get('/api/journal?run_id='+str(s['run']['id']))['journal'])
    def test_answer_valid(self):
        run=agent.create_run('тест',db_path=self.path)
        agent.process_run(run,FakeLLM([call('ask_user',{'question':'Как?','options':['Да','Нет']})]),self.path)
        q=self.row('SELECT id FROM questions WHERE run_id=?',(run,))[0]
        code,result=self.post(f'/api/run/{run}/answer',{'question_id':q,'answer':'Да'})
        self.assertEqual(code,200); self.assertTrue(result['ok'])
        for _ in range(100):
            if self.get('/api/state')['run']['status'] in ('ожидает подтверждения','ошибка'): break
            time.sleep(.02)
    def test_answer_invalid(self): self.assertEqual(self.post('/api/run/999/answer',{'question_id':1,'answer':'Да'})[0],400)
    def test_continue_invalid(self): self.assertEqual(self.post('/api/run/999/continue')[0],409)


