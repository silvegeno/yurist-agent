"""Единственное правило выбора дел и ожидаемых изменений."""

from typing import Any

EXPECTED_ATTENTION_NAMES = ["Альфа", "Бета", "Эпсилон"]


def requires_attention(case: dict[str, Any]) -> bool:
    return case.get("status") == "Открыта" and (
        case.get("days_without_contact", 0) >= 7 or (case.get("next_step") or "").strip() == ""
    )


def expected_changes(case: dict[str, Any]) -> list[dict[str, Any]]:
    if not requires_attention(case):
        return []
    changes = [{"field": "priority", "from": case.get("priority"), "to": "Высокий"}]
    if (case.get("next_step") or "").strip() == "":
        changes.append({"field": "next_step", "from": case.get("next_step"), "to": "Связаться с клиентом"})
    return changes


def pick_attention(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [case for case in cases if requires_attention(case)]
