import copy

class FakeLLM:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.model = 'fake'

    def chat(self, messages, tools):
        self.calls.append(copy.deepcopy(messages))
        item = self.script.pop(0)
        if isinstance(item, Exception): raise item
        return item(messages) if callable(item) else item
