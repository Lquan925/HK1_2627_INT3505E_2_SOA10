"""Kiểm tra cấu hình kết nối khi chạy cục bộ và trong Docker."""

import pytest
from sqlalchemy.engine import make_url

from student_assistant.config import get_config


@pytest.fixture(autouse=True)
def clear_database_environment(monkeypatch):
    for name in ["DATABASE_URL", "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME"]:
        monkeypatch.delenv(name, raising=False)


def test_explicit_database_url_takes_precedence(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("DB_HOST", "db")
    assert get_config()["SQLALCHEMY_DATABASE_URI"] == "sqlite://"


def test_docker_database_credentials_preserve_special_characters(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DB_HOST", "db")
    monkeypatch.setenv("DB_PORT", "5432")
    monkeypatch.setenv("DB_NAME", "student_assistant")
    monkeypatch.setenv("DB_USER", "student")
    monkeypatch.setenv("DB_PASSWORD", "test:p@ss/word?#%")
    url = make_url(get_config()["SQLALCHEMY_DATABASE_URI"])
    assert url.host == "db"
    assert url.port == 5432
    assert url.database == "student_assistant"
    assert url.username == "student"
    assert url.password == "test:p@ss/word?#%"


def test_default_database_remains_local():
    url = make_url(get_config()["SQLALCHEMY_DATABASE_URI"])
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "localhost"
    assert url.database == "ai_student_assistant"


def test_embedding_dimensions_default(monkeypatch):
    monkeypatch.delenv("EMBEDDING_DIMENSIONS", raising=False)
    assert get_config()["EMBEDDING_DIMENSIONS"] == 1536


def test_embedding_dimensions_from_environment(monkeypatch):
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "768")
    assert get_config()["EMBEDDING_DIMENSIONS"] == 768


@pytest.mark.parametrize("provider", ["gemini", "openai", "ollama", ""])
def test_shared_gemini_key_is_only_used_for_gemini(monkeypatch, provider):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-secret")
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("EMBEDDING_PROVIDER", provider)
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    config = get_config()
    expected = "test-gemini-secret" if provider == "gemini" else ""
    assert config["LLM_API_KEY"] == config["EMBEDDING_API_KEY"] == expected


def test_explicit_provider_keys_override_shared_gemini_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-secret")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_API_KEY", "test-llm-secret")
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-embedding-secret")
    config = get_config()
    assert config["LLM_API_KEY"] == "test-llm-secret"
    assert config["EMBEDDING_API_KEY"] == "test-embedding-secret"


def test_shared_gemini_key_supports_mixed_providers(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-secret")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-openai-secret")
    config = get_config()
    assert config["LLM_API_KEY"] == "test-gemini-secret"
    assert config["EMBEDDING_API_KEY"] == "test-openai-secret"


def test_empty_integer_env_vars_fall_back_to_defaults(monkeypatch):
    monkeypatch.setenv("JWT_TTL_SECONDS", "")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "")
    monkeypatch.setenv("AI_REQUEST_TIMEOUT_SECONDS", "")
    monkeypatch.setenv("AI_MAX_RETRIES", "")
    config = get_config()
    assert config["JWT_TTL_SECONDS"] == 900
    assert config["OLLAMA_CONTEXT_LENGTH"] == 8192
    assert config["EMBEDDING_DIMENSIONS"] == 1536
    assert config["AI_REQUEST_TIMEOUT_SECONDS"] == 30
    assert config["AI_MAX_RETRIES"] == 2
