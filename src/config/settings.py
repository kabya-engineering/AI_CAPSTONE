"""Central configuration.

Secrets (API keys) come from environment variables / .env, since they must
never be committed to version control. Everything else -- which provider,
which model, concurrency, folder paths -- is application configuration, not
a secret, so it lives in the versioned config.json next to this file
instead. An environment variable of the same name still overrides
config.json when set, for one-off runs (e.g. `LLM_PROVIDER=anthropic
python main.py`) without editing the committed file.
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

with CONFIG_PATH.open("r", encoding="utf-8") as _fh:
    _file_config = json.load(_fh)


def _setting(key: str, default):
    """Env var (if set) overrides config.json; config.json provides the default."""
    env_value = os.getenv(key.upper())
    return env_value if env_value is not None else _file_config.get(key, default)


DATA_DIR = Path(_setting("data_dir", BASE_DIR / "data"))
OUTPUT_DIR = Path(_setting("output_dir", BASE_DIR / "output"))
STRUCTURED_DATA_DIR = OUTPUT_DIR / "structured_data"
CUSTOMER_EMAILS_DIR = OUTPUT_DIR / "customer_emails"
CASE_SUMMARIES_DIR = OUTPUT_DIR / "case_summaries"
FINAL_REPORT_PATH = OUTPUT_DIR / "final_report.csv"
LOG_DIR = Path(_setting("log_dir", BASE_DIR / "logs"))

SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".docx"}

# LLM_PROVIDER controls which backend generates structured output / text:
#   "openai"    -> uses OpenAI Chat Completions (requires OPENAI_API_KEY)
#   "gemini"    -> uses Google Gemini (requires GEMINI_API_KEY / GOOGLE_API_KEY)
#   "anthropic" -> uses Anthropic Claude (requires ANTHROPIC_API_KEY)
#   "mock"      -> deterministic local heuristic, no API key / network required
LLM_PROVIDER = str(_setting("llm_provider", "mock")).lower()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = _setting("openai_model", "gpt-4o-mini")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
GEMINI_MODEL = _setting("gemini_model", "gemini-1.5-flash")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = _setting("anthropic_model", "claude-haiku-4-5-20251001")

try:
    MAX_WORKERS = int(_setting("max_workers", 4))
except (TypeError, ValueError):
    MAX_WORKERS = 4
MAX_WORKERS = max(MAX_WORKERS, 1)


def ensure_directories() -> None:
    for directory in (
        DATA_DIR,
        OUTPUT_DIR,
        STRUCTURED_DATA_DIR,
        CUSTOMER_EMAILS_DIR,
        CASE_SUMMARIES_DIR,
        LOG_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)
