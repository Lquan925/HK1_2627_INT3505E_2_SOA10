"""Smoke tooling must not call providers implicitly or disclose credentials."""

import importlib.util
import io
import json
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_ai.py"
spec = importlib.util.spec_from_file_location("check_ai_script", SCRIPT)
check_ai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_ai)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(check_ai, "load_dotenv", lambda *args, **kwargs: None)
    for name, value in {
        "LLM_PROVIDER": "openai", "LLM_API_KEY": "test-secret-key-12345", "LLM_MODEL": "test-model",
        "EMBEDDING_PROVIDER": "openai", "EMBEDDING_API_KEY": "test-embedding-secret-12345",
        "EMBEDDING_MODEL": "text-embedding-3-small", "EMBEDDING_DIMENSIONS": "1536",
        "AI_REQUEST_TIMEOUT_SECONDS": "30", "AI_MAX_RETRIES": "0",
    }.items():
        monkeypatch.setenv(name, value)


def test_default_and_check_only_never_create_clients(configured, monkeypatch, capsys):
    def unexpected(*args, **kwargs):
        pytest.fail("Configuration checks must not create provider clients")

    monkeypatch.setattr(check_ai, "LLMClient", unexpected)
    monkeypatch.setattr(check_ai, "EmbeddingClient", unexpected)
    assert check_ai.main([]) == 0
    assert check_ai.main(["--check-only"]) == 0
    output = capsys.readouterr().out
    assert '"provider_called": false' in output
    assert "test-secret-key-12345" not in output
    assert "test-embedding-secret-12345" not in output


def test_missing_keys_return_configuration_error_without_network(configured, monkeypatch, capsys):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("EMBEDDING_API_KEY", "")
    assert check_ai.main(["--check-only"]) == 2
    output = capsys.readouterr().out
    assert "LLM_API_KEY" in output and "EMBEDDING_API_KEY" in output
    assert '"provider_called": false' in output


def test_explicit_provider_error_closes_client_and_redacts_secret(configured, monkeypatch, capsys):
    closed = []

    class Client:
        def __init__(self, config):
            pass

        def answer_question(self, *args, **kwargs):
            raise check_ai.LLMError(503, "LLM_UNAVAILABLE", "test-secret-key-12345")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(check_ai, "LLMClient", Client)
    assert check_ai.main(["--general"]) == 1
    assert closed == [True]
    output = capsys.readouterr().out
    assert "test-secret-key-12345" not in output and "<redacted>" in output


def test_grounded_mode_is_provider_only_and_closes_client(configured, monkeypatch, capsys):
    closed = []

    class Client:
        def __init__(self, config):
            pass

        def answer_question(self, question, excerpts, *, history, mode):
            assert excerpts == check_ai.EXCERPTS and history == [] and mode == "COURSE_CONTEXT"
            return {"content": "Qua giao diện được xác định rõ.", "answer_status": "ANSWERED",
                    "has_external_knowledge": False, "citations": [{"chunk_id": "public-soa-example-1"}]}

        def close(self):
            closed.append(True)

    monkeypatch.setattr(check_ai, "LLMClient", Client)
    assert check_ai.main(["--grounded"]) == 0
    assert closed == [True]
    assert "grounded_provider_only" in capsys.readouterr().out


def test_check_only_cannot_be_combined_with_provider_calls(configured):
    with pytest.raises(SystemExit) as caught:
        check_ai.main(["--check-only", "--general"])
    assert caught.value.code == 2


def test_output_is_valid_redacted_json_on_windows_cp1252(configured, monkeypatch):
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="cp1252")
    with monkeypatch.context() as patch:
        patch.setattr(check_ai.sys, "stdout", stream)
        check_ai.emit({"message": "Chưa cấu hình AI 🙂 test-secret-key-12345"})
        stream.flush()
    rendered = buffer.getvalue().decode("cp1252")
    assert json.loads(rendered) == {"message": "Chưa cấu hình AI 🙂 <redacted>"}
    assert "test-secret-key-12345" not in rendered


def configure_gemini(monkeypatch):
    for name, value in {
        "GEMINI_API_KEY": "test-gemini-secret-12345",
        "LLM_PROVIDER": "gemini", "LLM_API_KEY": "", "LLM_MODEL": "gemini-3.8-flash",
        "EMBEDDING_PROVIDER": "gemini", "EMBEDDING_API_KEY": "",
        "EMBEDDING_MODEL": "gemini-embedding-001", "EMBEDDING_DIMENSIONS": "1536",
    }.items():
        monkeypatch.setenv(name, value)


def test_gemini_check_only_uses_shared_key_without_creating_clients(configured, monkeypatch, capsys):
    configure_gemini(monkeypatch)

    def unexpected(*args, **kwargs):
        pytest.fail("Configuration checks must not create provider clients")

    monkeypatch.setattr(check_ai, "LLMClient", unexpected)
    monkeypatch.setattr(check_ai, "EmbeddingClient", unexpected)
    assert check_ai.main(["--check-only"]) == 0
    output = capsys.readouterr().out
    assert '"provider_called": false' in output
    assert "test-gemini-secret-12345" not in output


@pytest.mark.parametrize("name,value", [
    ("GEMINI_API_KEY", ""), ("GEMINI_API_KEY", "key with spaces"),
    ("LLM_MODEL", "../invalid"), ("EMBEDDING_MODEL", "text-embedding-3-small"),
    ("EMBEDDING_DIMENSIONS", "3073"),
])
def test_gemini_invalid_configuration_does_not_call_provider(configured, monkeypatch, capsys, name, value):
    configure_gemini(monkeypatch)
    monkeypatch.setenv(name, value)
    assert check_ai.main(["--check-only"]) == 2
    output = capsys.readouterr().out
    assert '"provider_called": false' in output
    assert "test-gemini-secret-12345" not in output


def test_gemini_error_output_redacts_shared_key(configured, monkeypatch, capsys):
    configure_gemini(monkeypatch)
    check_ai.emit({"message": "provider repeated test-gemini-secret-12345"})
    output = capsys.readouterr().out
    assert "test-gemini-secret-12345" not in output
    assert "<redacted>" in output
