"""Клиент Chat Completions."""
import json
import socket
import time
import urllib.error
import urllib.request
from . import config

class LLMError(Exception):
    def __init__(self, category, detail):
        self.category, self.detail = category, str(detail)
        super().__init__(f"{category}: {detail}")

class LLMClient:
    def __init__(self, api_key=None, base_url=None, model=None, timeout=60, retries=2, retry_delay=1.0):
        self.api_key = config.OPENROUTER_API_KEY if api_key is None else api_key
        self.base_url = (base_url or config.OPENROUTER_BASE_URL).rstrip('/')
        self.model = model or config.OPENROUTER_MODEL
        self.timeout, self.retries, self.retry_delay = timeout, retries, retry_delay

    def chat(self, messages, tools):
        body = {"model": self.model, "messages": messages, "max_tokens": 1200, "temperature": 0.2}
        if tools:
            body.update(tools=tools, tool_choice="auto")
        request = urllib.request.Request(self.base_url + '/chat/completions', data=json.dumps(body).encode(), headers={"Content-Type":"application/json", "Authorization":"Bearer " + self.api_key}, method="POST")
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    result = json.loads(response.read().decode('utf-8'))
                choice = result['choices'][0]
                usage = result.get('usage') or {}
                return {"message": choice['message'], "finish_reason": choice.get('finish_reason'), "usage": {k: usage.get(k, 0) or 0 for k in ('prompt_tokens','completion_tokens','total_tokens','cost')}}
            except urllib.error.HTTPError as e:
                category = 'http_5xx' if e.code >= 500 else 'http_4xx'
                error = LLMError(category, f'HTTP {e.code}')
            except (TimeoutError, socket.timeout) as e:
                error = LLMError('timeout', str(e))
            except urllib.error.URLError as e:
                error = LLMError('timeout' if isinstance(e.reason, (TimeoutError, socket.timeout)) else 'network', str(e.reason))
            except (ValueError, KeyError, IndexError, TypeError, UnicodeError) as e:
                raise LLMError('parse', str(e)) from e
            if error.category == 'http_4xx' or attempt == self.retries:
                raise error
            time.sleep(self.retry_delay)

def check_model(client=None):
    client = client or LLMClient()
    start = time.monotonic()
    try:
        tool = {"type":"function","function":{"name":"test_tool","description":"test","parameters":{"type":"object","properties":{}}}}
        result = client.chat([{"role":"user","content":"Вызови тестовый инструмент."}], [tool])
        ok = bool(result['message'].get('tool_calls')) or result.get('finish_reason') == 'tool_calls'
        detail = 'Инструменты доступны' if ok else 'Модель не вызвала инструмент'
    except Exception as e:
        ok, detail = False, str(e)
    return {"ok":ok,"model":getattr(client,"model",config.OPENROUTER_MODEL),"latency_ms":round((time.monotonic()-start)*1000),"detail":detail}
