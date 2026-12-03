import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _path(name, default):
    value = Path(os.environ.get(name, default))
    return value if value.is_absolute() else BACKEND_DIR / value


def require(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is not set. Add it to backend/.env")
    return value


DATA_DIR = _path("DATA_DIR", "data")
DATABASE_PATH = _path("DATABASE_PATH", "data/research_helper.db")
FILES_DIR = _path("FILES_DIR", "data/files")
SANDBOX_DIR = _path("SANDBOX_DIR", "data/sandboxes")
LEGACY_SANDBOX_DB = _path("LEGACY_SANDBOX_DB", "data/sandbox.db")
SANDBOX_DEMO_DB = DATA_DIR / "sandbox_demo.db"
SANDBOX_DEMO_FILES = DATA_DIR / "sandbox_demo_files"

SCHEDULER_SECONDS = int(os.environ.get("SCHEDULER_SECONDS", "60"))
AGENT_PARALLEL = int(os.environ.get("AGENT_PARALLEL", "4"))

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
THINKING_SUMMARIES = os.environ.get("THINKING_SUMMARIES", "1") != "0"
THINKING_LEVEL_DEFAULTS = {"orchestrator": "medium"}
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
AGENTS = ("paper_finder", "orchestrator", "contact_finder", "correspondence", "data_checker")
AGENT_MODELS = {name: os.environ.get(f"MODEL_{name.upper()}", "").strip() for name in AGENTS}
THINKING_LEVELS = {name: (os.environ.get(f"THINKING_LEVEL_{name.upper()}", "").strip()
                          or THINKING_LEVEL_DEFAULTS.get(name, "")).lower() for name in AGENTS}
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")
CORE_API_KEY = os.environ.get("CORE_API_KEY", "")
SIGNUP_CODE = os.environ.get("SIGNUP_CODE", "")
TURNSTILE_SECRET = os.environ.get("TURNSTILE_SECRET", "")

REPORT_UTC_OFFSET_HOURS = float(os.environ.get("REPORT_UTC_OFFSET_HOURS", "5"))
SITE_URL = os.environ.get("SITE_URL", "https://rh.faahtech.pk").rstrip("/")
API_URL = os.environ.get("API_URL", "https://rh-api.faahtech.pk").rstrip("/")
GMAIL_REDIRECT_URI = f"{API_URL}/api/gmail/callback"
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
TOKEN_KEY = os.environ.get("TOKEN_KEY", "")

ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]


def openalex_key():
    return require("OPENALEX_API_KEY")


def gemini_keys():
    return [k.strip() for k in require("GEMINI_API_KEYS").split(",") if k.strip()]
