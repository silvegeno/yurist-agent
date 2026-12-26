"""Настройки приложения и безопасное чтение простого файла .env."""

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def load_dotenv(path: str | Path | None = None) -> None:
    """Загрузить KEY=VALUE, оставив приоритет у окружения процесса."""
    env_path = Path(path) if path is not None else ROOT_DIR / ".env"
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key and not key.startswith("#"):
            os.environ.setdefault(key, value)


if os.environ.get("YURIST_SKIP_DOTENV") != "1":
    load_dotenv()

PORT = int(os.environ.get("PORT", "8002"))
OPENROUTER_BASE_URL = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "deepseek/deepseek-v4.1-flash-1214")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
DB_PATH = Path(os.environ.get("DB_PATH", str(ROOT_DIR / "data" / "crm.sqlite")))
MODEL_CALLS_LIMIT = int(os.environ.get("MODEL_CALL_LIMIT", os.environ.get("MODEL_CALLS_LIMIT", "10")))
TOOL_CALL_LIMIT = int(os.environ.get("TOOL_CALL_LIMIT", "40"))
TOKEN_LIMIT = int(os.environ.get("TOKEN_LIMIT", "200000"))
TIME_LIMIT_SEC = int(os.environ.get("TIME_LIMIT_SEC", "180"))
