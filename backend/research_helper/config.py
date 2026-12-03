"""All settings and paths in one place. Everything else imports from here."""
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
# Every researcher gets their own sandbox: own database, files and clock, so one person moving
# the clock or waiting on the agents never touches anyone else, and nothing touches live reviews.
SANDBOX_DIR = _path("SANDBOX_DIR", "data/sandboxes")
# The older shared sandbox. Each researcher's records in it are copied into their own sandbox once.
LEGACY_SANDBOX_DB = _path("LEGACY_SANDBOX_DB", "data/sandbox.db")
SANDBOX_DEMO_DB = DATA_DIR / "sandbox_demo.db"
SANDBOX_DEMO_FILES = DATA_DIR / "sandbox_demo_files"

# Live reviews are checked on this interval; sandbox runs only when the researcher acts.
SCHEDULER_SECONDS = int(os.environ.get("SCHEDULER_SECONDS", "60"))
# How many papers the agents work on at the same time, across all researchers and sandboxes.
AGENT_PARALLEL = int(os.environ.get("AGENT_PARALLEL", "4"))

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
# The models send a short summary of their thinking for the agent view. 0 turns it off for Gemini.
THINKING_SUMMARIES = os.environ.get("THINKING_SUMMARIES", "1") != "0"
# How deeply each Gemini agent thinks before it answers: minimal, low, medium or high (Gemini 3 and later).
# Empty leaves the model's own default, which is high. The orchestrator makes many small rule-bound decisions,
# so it thinks at medium unless THINKING_LEVEL_ORCHESTRATOR says otherwise.
THINKING_LEVEL_DEFAULTS = {"orchestrator": "medium"}
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
# Which model each agent uses: "gemini:<model id>" or "openai:<model id>". Empty means GEMINI_MODEL.
AGENTS = ("paper_finder", "orchestrator", "contact_finder", "correspondence", "data_checker")
AGENT_MODELS = {name: os.environ.get(f"MODEL_{name.upper()}", "").strip() for name in AGENTS}
THINKING_LEVELS = {name: (os.environ.get(f"THINKING_LEVEL_{name.upper()}", "").strip()
                          or THINKING_LEVEL_DEFAULTS.get(name, "")).lower() for name in AGENTS}
# Sent to Crossref, Unpaywall and NCBI so they can reach us about our requests (Unpaywall needs it).
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")
# Optional: CORE works without a key at lower limits.
CORE_API_KEY = os.environ.get("CORE_API_KEY", "")
# Signup protection: the access code and the Turnstile secret stay on the server only.
SIGNUP_CODE = os.environ.get("SIGNUP_CODE", "")
TURNSTILE_SECRET = os.environ.get("TURNSTILE_SECRET", "")

# Public addresses, used to build the Google sign-in return address and to send people back to the site.
# Dates in the report are shown in the researcher's time zone (Pakistan, UTC+5). Stored times stay UTC.
REPORT_UTC_OFFSET_HOURS = float(os.environ.get("REPORT_UTC_OFFSET_HOURS", "5"))
SITE_URL = os.environ.get("SITE_URL", "https://rh.faahtech.pk").rstrip("/")
API_URL = os.environ.get("API_URL", "https://rh-api.faahtech.pk").rstrip("/")
GMAIL_REDIRECT_URI = f"{API_URL}/api/gmail/callback"
# Gmail: the OAuth client from Google Auth Platform, and the key that encrypts stored refresh tokens.
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
TOKEN_KEY = os.environ.get("TOKEN_KEY", "")

ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]


def openalex_key():
    return require("OPENALEX_API_KEY")


def gemini_keys():
    # Comma separated, tried in order.
    return [k.strip() for k in require("GEMINI_API_KEYS").split(",") if k.strip()]
