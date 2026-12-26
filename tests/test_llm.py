import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from app.llm import LLMClient, LLMError, check_model

class Handler(BaseHTTPRequestHandler):
    code = 200
    body = b'{}'
    count = 0
    def log_message(self, *args): pass
    def do_POST(self):
        type(self).count += 1
        self.rfile.read(int(self.headers['Content-Length']))
        self.send_response(self.code)
        self.end_headers()
        self.wfile.write(self.body)

class LLMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
    def setUp(self):
        Handler.count=0; Handler.code=200
        Handler.body=json.dumps({'choices':[{'message':{'role':'assistant','tool_calls':[{'id':'1'}]},'finish_reason':'tool_calls'}],'usage':{'total_tokens':3}}).encode()
        self.client=LLMClient(api_key='test',base_url=f'http://127.0.0.1:{self.server.server_port}',retries=2,retry_delay=0)
    def test_success(self):
        self.assertEqual(self.client.chat([],[])['usage']['total_tokens'],3)
        self.assertTrue(check_model(self.client)['ok'])
    def test_500_retries(self):
        Handler.code=500
        with self.assertRaises(LLMError) as e: self.client.chat([],[])
        self.assertEqual(e.exception.category,'http_5xx'); self.assertEqual(Handler.count,3)
    def test_400_no_retry(self):
        Handler.code=400
        with self.assertRaises(LLMError) as e: self.client.chat([],[])
        self.assertEqual(e.exception.category,'http_4xx'); self.assertEqual(Handler.count,1)
    def test_parse(self):
        Handler.body=b'not json'
        with self.assertRaises(LLMError) as e: self.client.chat([],[])
        self.assertEqual(e.exception.category,'parse'); self.assertEqual(Handler.count,1)
