from contextlib import closing
from unittest.mock import patch
from app import agent, db
from app import apply
from fake_llm import FakeLLM
from test_agent import Base, call, plan

class ApplyTests(Base):
    def test_confirm_and_repeat(self):
        run,p=self.prepare()
        result=apply.confirm_plan(p,db_path=self.path)
        self.assertTrue(result['ok'],result)
        self.assertEqual(len(result['report']['rows']),5)
        self.assertTrue(result['report']['untouched_ok'])
        cases=self.snapshot()
        self.assertEqual([(c['priority'],c['next_step']) for c in cases],[('Высокий','Позвонить клиенту'),('Высокий','Связаться с клиентом'),('Обычный','Отправить предложение'),('Обычный',None),('Высокий','Связаться с клиентом')])
        self.assertEqual(cases[3]['status'],'Закрыта')
        self.assertEqual(self.row('SELECT count(*) FROM applied_ops')[0],5)
        self.assertEqual(self.row('SELECT ok FROM verify_results')[0],1)
        self.assertFalse(apply.confirm_plan(p,db_path=self.path)['ok'])
        self.assertEqual(self.row('SELECT count(*) FROM applied_ops')[0],5)
    def test_stale_and_resume(self):
        run,p=self.prepare()
        with closing(db.connect(self.path)) as conn:
            conn.execute("UPDATE cases SET client='Изменён' WHERE id=4"); conn.commit()
        changed=self.snapshot()
        self.assertEqual(apply.confirm_plan(p,db_path=self.path)['status'],'устарел')
        self.assertEqual(self.snapshot(),changed)
        agent.resume_after_stale(run,FakeLLM([call('submit_plan',{'plan':plan(changed)})]),self.path)
        self.assertEqual(self.row('SELECT status FROM runs WHERE id=?',(run,))[0],'ожидает подтверждения')
        self.assertEqual(self.row('SELECT count(*) FROM plans')[0],2)
    def test_rollback_and_retry(self):
        run,p=self.prepare()
        def fail(conn, plan_id, payload, timestamp):
            conn.execute("UPDATE cases SET priority='Высокий' WHERE id=1")
            raise RuntimeError('сбой')
        with patch.object(apply,'apply_ops',side_effect=fail):
            self.assertEqual(apply.confirm_plan(p,db_path=self.path)['status'],'ошибка записи')
        self.assertEqual(self.snapshot(),self.seed)
        self.assertEqual(self.row('SELECT count(*) FROM applied_ops')[0],0)
        self.assertTrue(apply.confirm_plan(p,db_path=self.path)['ok'])
        self.assertEqual(self.row('SELECT count(*) FROM applied_ops')[0],5)
    def test_version_rejected(self):
        _,p=self.prepare()
        self.assertFalse(apply.confirm_plan(p,version=99,db_path=self.path)['ok'])
        self.assertEqual(self.snapshot(),self.seed)
    def test_sandbox_rows(self):
        ok,report=apply.sandbox_preview(self.payload,self.seed,self.path)
        self.assertTrue(ok)
        self.assertEqual(len(report['rows']),5)
        self.assertEqual(self.snapshot(),self.seed)
