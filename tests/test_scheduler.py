from app import scheduler
from fake_llm import FakeLLM
from test_agent import Base,call

class SchedulerTests(Base):
    def test_due_and_duplicate(self):
        self.assertTrue(scheduler.create_schedule('2026-12-26T12:00',self.path)['ok'])
        self.assertFalse(scheduler.create_schedule('2026-12-26T12:00',self.path)['ok'])
        runs=scheduler.tick('2026-12-26T12:00:02',self.path,FakeLLM([call('submit_plan',{'plan':self.payload})]))
        self.assertEqual(len(runs),1)
        row=self.row('SELECT kind,status FROM runs WHERE id=?',(runs[0],))
        self.assertEqual(tuple(row),('schedule','ожидает подтверждения'))
        self.assertEqual(scheduler.tick('2026-12-26T12:01',self.path),[])
        self.assertEqual(self.snapshot(),self.seed)
    def test_future(self):
        scheduler.create_schedule('2030-01-01T00:00',self.path)
        self.assertEqual(scheduler.tick('2029-01-01T00:00',self.path),[])
    def test_invalid_time(self):
        self.assertFalse(scheduler.create_schedule('bad',self.path)['ok'])
