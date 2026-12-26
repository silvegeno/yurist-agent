import os
import subprocess
import unittest
from contextlib import closing
from app import db, guard, rules

class StageTwoFixes(unittest.TestCase):
    def test_change_order_independent(self):
        with closing(db.connect(':memory:')) as conn:
            snapshot=db.snapshot_cases(conn)
        payload={'summary':'Проверено','decisions':[{'case_id':c['id'],'reasons':['Причина'],'changes':list(reversed(rules.expected_changes(c)))} for c in snapshot if rules.requires_attention(c)],'untouched':[{'case_id':c['id'],'reason':'Нет изменений'} for c in snapshot if not rules.requires_attention(c)]}
        self.assertEqual(guard.validate_plan(payload,snapshot),[])
        payload['decisions'][1]['changes'][0]=payload['decisions'][1]['changes'][1]
        self.assertTrue(guard.validate_plan(payload,snapshot))
    def test_config_precedence(self):
        env=dict(os.environ,YURIST_SKIP_DOTENV='1',MODEL_CALL_LIMIT='3',MODEL_CALLS_LIMIT='7')
        result=subprocess.check_output([os.sys.executable,'-c','from app.config import MODEL_CALLS_LIMIT; print(MODEL_CALLS_LIMIT)'],env=env,text=True)
        self.assertEqual(result.strip(),'3')
        del env['MODEL_CALL_LIMIT']
        result=subprocess.check_output([os.sys.executable,'-c','from app.config import MODEL_CALLS_LIMIT; print(MODEL_CALLS_LIMIT)'],env=env,text=True)
        self.assertEqual(result.strip(),'7')
