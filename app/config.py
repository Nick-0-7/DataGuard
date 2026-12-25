import os
import secrets
from pathlib import Path
from urllib.parse import quote_plus
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _build_database_uri() -> str:
    explicit_uri = (os.getenv("DATABASE_URL") or os.getenv("MYSQL_URL") or "").strip()
    if explicit_uri:
        # Railway/cloud MySQL URLs often use mysql:// — normalize for PyMySQL driver
        if explicit_uri.startswith("mysql://"):
            explicit_uri = "mysql+pymysql://" + explicit_uri[len("mysql://"):]
        if explicit_uri.startswith("mysql+pymysql://") and "charset=" not in explicit_uri:
            sep = "&" if "?" in explicit_uri else "?"
            explicit_uri = f"{explicit_uri}{sep}charset=utf8mb4"
        return explicit_uri

    db_password = os.getenv("DB_PASSWORD") or os.getenv("MYSQLPASSWORD") or ""
    db_user = (os.getenv("DB_USER") or os.getenv("MYSQLUSER") or "root").strip() or "root"
    db_host = (os.getenv("DB_HOST") or os.getenv("MYSQLHOST") or "127.0.0.1").strip() or "127.0.0.1"
    db_port = (os.getenv("DB_PORT") or os.getenv("MYSQLPORT") or "3306").strip() or "3306"
    db_name = (os.getenv("DB_NAME") or os.getenv("MYSQLDATABASE") or "dataguard_db").strip() or "dataguard_db"

    if db_password:
        encoded_pw = quote_plus(db_password)
        return (
            f"mysql+pymysql://{db_user}:{encoded_pw}@{db_host}:{db_port}/{db_name}"
            "?charset=utf8mb4"
        )

    # Local fallback if MySQL password has not yet been configured in .env.
    # Set DB_PASSWORD (or DATABASE_URL) in .env to connect directly to MySQL 8.0.
    sqlite_path = BASE_DIR / "dataguard_local.db"
    return f"sqlite:///{sqlite_path.as_posix()}"


class Config:
    BASE_DIR = BASE_DIR
    SECRET_KEY = os.getenv("SECRET_KEY", "").strip() or secrets.token_hex(32)
    SQLALCHEMY_DATABASE_URI = _build_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }
    UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", "").strip() or str(BASE_DIR / "uploads")
    SAMPLE_DATA_FOLDER = os.getenv("SAMPLE_DATA_FOLDER", "").strip() or str(BASE_DIR / "sample_data")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_MB", "16")) * 1024 * 1024
    ALLOWED_EXTENSIONS = {"csv"}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = (
        os.getenv("SESSION_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes")
        or os.getenv("FLASK_ENV", "").strip().lower() == "production"
    )

    DB_BACKEND = "mysql" if SQLALCHEMY_DATABASE_URI.startswith("mysql") else "sqlite"

    # Optional AI-Assisted RCA Summary (guardrailed over ranked rule-based evidence)
    LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or "auto").strip().lower()
    GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
    GEMINI_MODEL = (os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    OPENAI_API_KEY = (os.getenv("OPENAI_API_KEY") or "").strip()
    OPENAI_MODEL = (os.getenv("OPENAI_MODEL") or "gpt-4o-mini").strip()
    OPENAI_BASE_URL = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip().rstrip("/")
    LLM_TIMEOUT_SECONDS = int(os.getenv("LLM_TIMEOUT_SECONDS", "15"))

    # Scheduled Automated Monitoring & Cron Trigger
    SCHEDULER_ENABLED = os.getenv("SCHEDULER_ENABLED", "0").strip().lower() in ("1", "true", "yes")
    SCHEDULER_DEFAULT_INTERVAL_MINUTES = max(1, int(os.getenv("SCHEDULER_INTERVAL_MINUTES", "60")))
    SCHEDULER_POLL_SECONDS = max(5, int(os.getenv("SCHEDULER_POLL_SECONDS", "30")))
    CRON_SECRET = (os.getenv("CRON_SECRET") or "").strip()


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test-ephemeral-key-" + secrets.token_hex(8)
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    DB_BACKEND = "sqlite"
    WTF_CSRF_ENABLED = False
    SCHEDULER_ENABLED = False
    LLM_PROVIDER = "disabled"
    GEMINI_API_KEY = ""
    OPENAI_API_KEY = ""
    CRON_SECRET = "test-cron-secret-value"
