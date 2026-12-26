"""Инструменты модели."""
from . import db
SYSTEM_PROMPT = 'Ты — помощник юриста в учебной мини-CRM дел. Отвечай по-русски, коротко и по делу.\nРаботай только с данными, полученными через инструменты. Не выдумывай дела, поля и значения.\nСделка в поручении — это дело в таблице cases.\n\nПравило отбора (применяй буквально):\n- Дело требует внимания, если оно открыто (status = «Открыта») и одновременно выполнено хотя бы\n  одно условие: дней без контакта 7 или больше; следующий шаг пуст (next_step = NULL).\n- Для таких дел: приоритет (priority) установить «Высокий»; если следующий шаг пуст — записать\n  «Связаться с клиентом»; если следующий шаг уже заполнен — не менять его.\n- Закрытые дела и остальные поля изменять нельзя.\n\nПорядок работы:\n1. Вызови list_cases и получи все дела. При необходимости открой get_case / get_case_notes.\n2. По каждому делу реши, требует ли оно внимания, и сформулируй причины.\n3. Вызови submit_plan один раз с полным планом: decisions (все дела, требующие внимания, с\n   причинами и изменениями), untouched (все остальные дела с причиной), remarks (замечания,\n   например расхождения между карточкой и заметкой).\n4. Если submit_plan вернул ошибки — исправь план и вызови submit_plan снова.\n5. После успешного submit_plan остановись. Запись изменений выполнит код только после\n   подтверждения пользователя. Никогда не пиши, что изменения уже применены.\n\nВопрос через ask_user задавай только тогда, когда без ответа нельзя выполнить поручение.\nРасхождение в заметках само по себе не мешает применить правило: отрази его в remarks.'
PROMPT_TEXT = 'Проверь сделки по заданным правилам. Найди открытые сделки, требующие внимания, и объясни причины. Подготовь изменения приоритета и следующего шага. Покажи, что именно изменится, и дождись моего подтверждения. После применения проверь сохранённые данные и подготовь отчёт.'
SYSTEM_PROMPT = SYSTEM_PROMPT.replace('\n\nВопрос через ask_user', '\n\nОформление плана для человека:\n- В summary, reasons, reason и remarks называй дело по клиенту (поле client), а не по номеру\n  и не по внутреннему названию name. Например: «ООО «Аврора»».\n- Технические имена полей и служебные значения в тексте не пиши: вместо priority — «приоритет»,\n  next_step — «следующий шаг», hearing_at — «дата заседания», status — «статус», NULL — «не заполнен».\n- В remarks каждое замечание — отдельной строкой, одной фразой.\n\nВопрос через ask_user')
PROMPT_EXAMPLES = [
    {'title': 'Стандартное поручение', 'text': PROMPT_TEXT},
    {'title': 'Какие дела требуют внимания', 'text': 'Проверь все дела и скажи, какие из них требуют внимания по правилу: открытые и без контакта 7 дней и больше или с пустым следующим шагом. Что предлагаешь изменить? Дождись моего подтверждения.'},
    {'title': 'Кому срочно звонить', 'text': 'Кому из клиентов нужно срочно позвонить? Найди открытые дела, где нет контакта 7 дней и больше или не назначен следующий шаг, и подготовь изменения. Покажи, что именно изменится, и дождись подтверждения.'},
    {'title': 'Привести дела в порядок', 'text': 'Наведи порядок в открытых делах: у требующих внимания подними приоритет и заполни следующий шаг, если он пуст; остальные дела не трогай. Сначала покажи план и дождись моего подтверждения.'},
]
READ_TOOLS = ("list_cases", "get_case", "get_case_notes")
def schema(name, description, properties, required):
    return {"type":"function", "function":{"name":name,"description":description,"parameters":{"type":"object","properties":properties,"required":required,"additionalProperties":False}}}
TOOL_SCHEMAS = [
    schema("list_cases", "Получить все дела", {}, []),
    schema("get_case", "Получить дело и заметки", {"case_id":{"type":"integer"}}, ["case_id"]),
    schema("get_case_notes", "Получить заметки", {"case_id":{"type":"integer"}}, ["case_id"]),
    schema("submit_plan", "Передать полный план", {"plan":{"type":"object","properties":{"summary":{"type":"string"},"decisions":{"type":"array","items":{"type":"object","properties":{"case_id":{"type":"integer"},"reasons":{"type":"array","items":{"type":"string"}},"changes":{"type":"array","items":{"type":"object","properties":{"field":{"type":"string"},"from":{"type":["string","null"]},"to":{"type":"string"}},"required":["field","from","to"],"additionalProperties":False}}},"required":["case_id","reasons","changes"],"additionalProperties":False}},"untouched":{"type":"array","items":{"type":"object","properties":{"case_id":{"type":"integer"},"reason":{"type":"string"}},"required":["case_id","reason"],"additionalProperties":False}},"remarks":{"type":"array","items":{"type":"string"}}},"required":["summary","decisions","untouched"],"additionalProperties":False}}, ["plan"]),
    schema("ask_user", "Задать вопрос", {"question":{"type":"string"},"options":{"type":"array","items":{"type":"string"},"minItems":2,"maxItems":5}}, ["question","options"]),
]
def execute_read_tool(name, args, conn):
    if name == "list_cases":
        return {"cases":db.snapshot_cases(conn)}
    if name not in READ_TOOLS:
        raise ValueError("Неизвестный инструмент: " + name)
    case_id = int(args["case_id"])
    row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    if row is None:
        return {"error":f"дело {case_id} не найдено"}
    notes = [dict(row) for row in conn.execute("SELECT id,case_id,text FROM notes WHERE case_id=? ORDER BY id", (case_id,))]
    if name == "get_case_notes":
        return {"notes":notes}
    row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    return {"case":dict(row) if row else None, "notes":notes}

