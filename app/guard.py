"""Проверки плана до песочницы и непосредственно перед записью."""

import json
from typing import Any

from .rules import expected_changes, requires_attention


def _nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_plan(payload: Any, snapshot: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["План должен быть объектом JSON."]
    allowed_top = {"summary", "decisions", "untouched", "remarks"}
    extra_top = set(payload) - allowed_top
    if extra_top:
        errors.append("В плане есть лишние поля: " + ", ".join(sorted(map(str, extra_top))) + ".")
    if not _nonempty_text(payload.get("summary")):
        errors.append("Поле summary должно содержать непустую строку.")
    for field in ("decisions", "untouched"):
        if not isinstance(payload.get(field), list):
            errors.append(f"Поле {field} должно быть списком.")
    if "remarks" in payload and (not isinstance(payload["remarks"], list) or not all(isinstance(x, str) for x in payload["remarks"])):
        errors.append("Поле remarks должно быть списком строк.")
    decisions = payload.get("decisions") if isinstance(payload.get("decisions"), list) else []
    untouched = payload.get("untouched") if isinstance(payload.get("untouched"), list) else []
    cases_by_id = {c["id"]: c for c in snapshot}
    expected_ids = {c["id"] for c in snapshot if requires_attention(c)}
    seen_decisions: set[Any] = set()
    for index, decision in enumerate(decisions):
        label = f"decisions[{index}]"
        if not isinstance(decision, dict):
            errors.append(f"{label} должен быть объектом.")
            continue
        if set(decision) != {"case_id", "reasons", "changes"}:
            errors.append(f"{label}: нужны только поля case_id, reasons и changes.")
        case_id = decision.get("case_id")
        if not isinstance(case_id, int) or isinstance(case_id, bool):
            errors.append(f"{label}: case_id должен быть целым числом.")
            continue
        if case_id in seen_decisions:
            errors.append(f"Дело {case_id} повторяется в decisions.")
        seen_decisions.add(case_id)
        if case_id not in cases_by_id:
            errors.append(f"В decisions указано неизвестное дело id {case_id}.")
            continue
        if case_id not in expected_ids:
            errors.append(f"Дело {case_id} не требует внимания и не должно быть в decisions.")
        reasons = decision.get("reasons")
        if not isinstance(reasons, list) or not reasons or not all(_nonempty_text(x) for x in reasons):
            errors.append(f"Для дела {case_id} reasons должен быть непустым списком непустых строк.")
        changes = decision.get("changes")
        expected = expected_changes(cases_by_id[case_id])
        if not isinstance(changes, list):
            errors.append(f"Для дела {case_id} changes должен быть списком.")
            continue
        if len(changes) != len(expected):
            errors.append(f"Для дела {case_id} передано неверное число изменений.")
        seen_fields = set()
        expected_by_field = {item["field"]: item for item in expected}
        for change_index, change in enumerate(changes):
            if not isinstance(change, dict):
                errors.append(f"Изменение {change_index + 1} дела {case_id} должно быть объектом.")
                continue
            if set(change) != {"field", "from", "to"}:
                errors.append(f"Изменение дела {case_id}: допустимы только ключи field, from и to.")
            field = change.get("field")
            if not isinstance(field, str) or field not in expected_by_field or field in seen_fields:
                errors.append(f"Для дела {case_id} указано неверное или повторное поле изменения.")
                continue
            seen_fields.add(field)
            wanted = expected_by_field[field]
            if change.get("from") != wanted["from"]:
                errors.append(f"Для дела {case_id} неверное исходное значение from.")
            if change.get("to") != wanted["to"]:
                errors.append(f"Для дела {case_id} неверное значение to.")
    if seen_decisions != expected_ids:
        missing = expected_ids - seen_decisions
        extra = seen_decisions - expected_ids
        if missing:
            errors.append("В decisions пропущены дела: " + ", ".join(map(str, sorted(missing))) + ".")
        if extra and not (extra - cases_by_id.keys()):
            # Не требующие внимания уже поясняются в проверке конкретного дела.
            pass
    expected_untouched = set(cases_by_id) - expected_ids
    seen_untouched: set[Any] = set()
    for index, item in enumerate(untouched):
        if not isinstance(item, dict):
            errors.append(f"untouched[{index}] должен быть объектом.")
            continue
        if set(item) != {"case_id", "reason"}:
            errors.append(f"untouched[{index}]: нужны только поля case_id и reason.")
        case_id = item.get("case_id")
        if not isinstance(case_id, int) or isinstance(case_id, bool):
            errors.append(f"untouched[{index}]: case_id должен быть целым числом.")
            continue
        if case_id in seen_untouched:
            errors.append(f"Дело {case_id} повторяется в untouched.")
        seen_untouched.add(case_id)
        if case_id not in expected_untouched:
            errors.append(f"Дело {case_id} не должно быть в untouched.")
        if not _nonempty_text(item.get("reason")):
            errors.append(f"Для дела {case_id} нужна непустая причина в untouched.")
    if seen_untouched != expected_untouched:
        errors.append("untouched должен покрывать ровно все дела без изменений.")
    return errors


def validate_apply(plan_row: dict[str, Any], snapshot: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    if not isinstance(plan_row, dict):
        return ["Запись плана должна быть объектом."]
    if plan_row.get("status") != "ожидает подтверждения":
        errors.append("План не ожидает подтверждения.")
    if plan_row.get("sandbox_ok") != 1:
        errors.append("План не прошёл проверку в песочнице.")
    if current != snapshot:
        errors.append("Данные изменились после подготовки плана: снимок дел больше не совпадает.")
    try:
        payload = plan_row.get("payload")
        if payload is None and "payload_json" in plan_row:
            payload = json.loads(plan_row["payload_json"])
        stored_snapshot = plan_row.get("snapshot")
        if stored_snapshot is None and "snapshot_json" in plan_row:
            stored_snapshot = json.loads(plan_row["snapshot_json"])
        if stored_snapshot != snapshot:
            errors.append("Снимок в плане не совпадает с переданным snapshot.")
        errors.extend(validate_plan(payload, current))
    except (TypeError, ValueError, json.JSONDecodeError):
        errors.append("Не удалось прочитать payload или snapshot плана.")
    return errors
