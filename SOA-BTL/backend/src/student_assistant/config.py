"""Read backend settings from the environment at app creation time."""

import os

from sqlalchemy.engine import URL


def get_database_url() -> str | URL:
    """Ưu tiên URL có sẵn; ghép thông tin Docker mà không lỗi ký tự mật khẩu."""
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return database_url
    if os.getenv("DB_HOST"):
        return URL.create(
            "postgresql+psycopg",
            username=os.getenv("DB_USER", "ai_student_assistant"),
            password=os.getenv("DB_PASSWORD"),
            host=os.environ["DB_HOST"],
            port=int(os.getenv("DB_PORT") or "5432"),
            database=os.getenv("DB_NAME", "ai_student_assistant"),
        )
    return "postgresql+psycopg://localhost/ai_student_assistant"


def _int_env(name: str, default: int, *, minimum: int = 0) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return max(int(raw), minimum)
    except ValueError:
        return default


def _float_env(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return max(float(raw), minimum)
    except ValueError:
        return default


def _optional_bool_env(name: str) -> bool | None:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return None
    if raw in ("true", "1", "yes", "on"):
        return True
    if raw in ("false", "0", "no", "off"):
        return False
    return None


def get_config() -> dict:
    """Keep provider secrets on the backend and out of source control."""
    llm_provider = os.getenv("LLM_PROVIDER", "")
    embedding_provider = os.getenv("EMBEDDING_PROVIDER", "")
    gemini_key = os.getenv("GEMINI_API_KEY", "")
    return {
        "SECRET_KEY": os.getenv("SECRET_KEY") or None,
        # JWT chỉ là lớp vận chuyển Bearer; phiên vẫn được kiểm tra trong database.
        "JWT_SECRET": os.getenv("JWT_SECRET") or os.getenv("SECRET_KEY") or None,
        "JWT_TTL_SECONDS": int(os.getenv("JWT_TTL_SECONDS") or "900"),
        "LOCAL_DEMO_ENABLED": os.getenv("LOCAL_DEMO_ENABLED", "").lower() == "true",
        "LOCAL_DEMO_OWNER_ID": os.getenv("LOCAL_DEMO_OWNER_ID", ""),
        "LOCAL_DEMO_COURSE_IDS": os.getenv("LOCAL_DEMO_COURSE_IDS", ""),
        "SQLALCHEMY_DATABASE_URI": get_database_url(),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "OPENAPI_SPEC_DIR": os.getenv("OPENAPI_SPEC_DIR") or None,
        "LLM_PROVIDER": llm_provider,
        "OLLAMA_BASE_URL": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        "OLLAMA_CONTEXT_LENGTH": int(os.getenv("OLLAMA_CONTEXT_LENGTH") or "8192"),
        "LLM_API_KEY": os.getenv("LLM_API_KEY") or (gemini_key if llm_provider == "gemini" else ""),
        "LLM_MODEL": os.getenv("LLM_MODEL", ""),
        "EMBEDDING_PROVIDER": embedding_provider,
        "EMBEDDING_API_KEY": os.getenv("EMBEDDING_API_KEY") or (gemini_key if embedding_provider == "gemini" else ""),
        "EMBEDDING_MODEL": os.getenv("EMBEDDING_MODEL", ""),
        "EMBEDDING_DIMENSIONS": int(os.getenv("EMBEDDING_DIMENSIONS") or "1536"),
        "AI_REQUEST_TIMEOUT_SECONDS": int(os.getenv("AI_REQUEST_TIMEOUT_SECONDS") or "30"),
        "AI_MAX_RETRIES": int(os.getenv("AI_MAX_RETRIES") or "2"),
        # Rate limiting & audit logging: None nghĩa là bật ở runtime thật, tắt mặc định khi TESTING=True.
        "RATE_LIMIT_ENABLED": _optional_bool_env("RATE_LIMIT_ENABLED"),
        "RATE_LIMIT_TRUST_PROXY": os.getenv("RATE_LIMIT_TRUST_PROXY", "").lower() in ("true", "1", "yes"),
        "RATE_LIMIT_WINDOW_SECONDS": _int_env("RATE_LIMIT_WINDOW_SECONDS", 60, minimum=1),
        "RATE_LIMIT_SESSION_CREATE_PER_MINUTE": _int_env("RATE_LIMIT_SESSION_CREATE_PER_MINUTE", 20, minimum=0),
        "RATE_LIMIT_TOKEN_REFRESH_PER_MINUTE": _int_env("RATE_LIMIT_TOKEN_REFRESH_PER_MINUTE", 30, minimum=0),
        "RATE_LIMIT_AI_PER_MINUTE": _int_env("RATE_LIMIT_AI_PER_MINUTE", 30, minimum=0),
        "RATE_LIMIT_DEFAULT_PER_MINUTE": _int_env("RATE_LIMIT_DEFAULT_PER_MINUTE", 120, minimum=0),
        "AUDIT_LOG_ENABLED": _optional_bool_env("AUDIT_LOG_ENABLED"),
        "API_DEPRECATION_SUNSET": os.getenv("API_DEPRECATION_SUNSET") or "Wed, 07 Apr 2027 00:00:00 GMT",
        # Monitoring & Alerting thresholds (P95 ms, tỷ lệ lỗi 5xx, số request đồng thời)
        "ALERT_P95_THRESHOLD_MS": _float_env("ALERT_P95_THRESHOLD_MS", 1000.0, minimum=1.0),
        "ALERT_ERROR_5XX_RATE_THRESHOLD": _float_env("ALERT_ERROR_5XX_RATE_THRESHOLD", 0.05, minimum=0.0),
        "ALERT_CONCURRENT_REQUESTS_THRESHOLD": _int_env("ALERT_CONCURRENT_REQUESTS_THRESHOLD", 30, minimum=1),
        "ALERT_MIN_SAMPLES": _int_env("ALERT_MIN_SAMPLES", 5, minimum=1),
        "ALERT_COOLDOWN_SECONDS": _int_env("ALERT_COOLDOWN_SECONDS", 60, minimum=0),
        "ALERT_WEBHOOK_URL": os.getenv("ALERT_WEBHOOK_URL") or "",
    }
