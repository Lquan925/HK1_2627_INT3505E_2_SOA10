"""Explicit, small real-provider smoke checks; no database or Portal access.

No arguments means configuration check only. API calls require explicit flags.
"""

import argparse
import json
import os
from pathlib import Path
import re
import sys

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR / "src"))

from student_assistant.config import get_config  # noqa: E402
from student_assistant.integrations.embeddings import (  # noqa: E402
    EmbeddingClient, EmbeddingError, GEMINI_MODEL_DIMENSIONS, MODEL_DIMENSIONS,
)
from student_assistant.integrations.llm import LLMClient, LLMError, valid_text  # noqa: E402


EXCERPTS = [{
    "chunk_id": "public-soa-example-1",
    "text": "SOA tổ chức hệ thống thành các dịch vụ. Các dịch vụ giao tiếp qua giao diện được xác định rõ.",
    "location_label": "Ví dụ công khai trong script, không phải tài liệu Portal",
}]


def emit(value):
    """Never emit credentials, including if accidentally repeated by an adapter."""
    secrets = [os.getenv(name, "").strip() for name in ("LLM_API_KEY", "EMBEDDING_API_KEY", "GEMINI_API_KEY")]

    def redact(item):
        if isinstance(item, str):
            for secret in secrets:
                if len(secret) >= 8:
                    item = item.replace(secret, "<redacted>")
            return re.sub(r"sk-[A-Za-z0-9_-]{8,}", "<redacted>", item)
        if isinstance(item, dict):
            return {key: redact(content) for key, content in item.items()}
        if isinstance(item, list):
            return [redact(content) for content in item]
        return item

    # JSON Unicode escapes remain valid on Windows consoles/pipes using cp1252.
    print(json.dumps(redact(value), ensure_ascii=True))


def readiness(config, *, llm, embedding):
    errors = []
    if llm:
        if config.get("LLM_PROVIDER") not in ("openai", "ollama", "gemini"):
            errors.append("LLM_PROVIDER phải là openai, ollama hoặc gemini.")
        key = config.get("LLM_API_KEY", "")
        if config.get("LLM_PROVIDER") in ("openai", "gemini") and (not valid_text(key, 4096) or any(not 33 <= ord(char) <= 126 for char in key.strip())):
            errors.append("LLM_API_KEY chưa hợp lệ; Gemini có thể dùng GEMINI_API_KEY.")
        model = config.get("LLM_MODEL")
        if (not valid_text(model, 200) or (config.get("LLM_PROVIDER") == "gemini"
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", model) is None)):
            errors.append("LLM_MODEL chưa được cấu hình hợp lệ.")
    if embedding:
        provider = config.get("EMBEDDING_PROVIDER")
        if provider not in ("openai", "ollama", "gemini"):
            errors.append("EMBEDDING_PROVIDER phải là openai, ollama hoặc gemini.")
        key = config.get("EMBEDDING_API_KEY", "")
        if provider in ("openai", "gemini") and (not valid_text(key, 4096)
                or any(not 33 <= ord(char) <= 126 for char in key.strip())):
            errors.append("EMBEDDING_API_KEY chưa hợp lệ; Gemini có thể dùng GEMINI_API_KEY.")
        model, dimensions = config.get("EMBEDDING_MODEL"), config.get("EMBEDDING_DIMENSIONS")
        supported = GEMINI_MODEL_DIMENSIONS if provider == "gemini" else MODEL_DIMENSIONS
        maximum = 16000 if provider == "ollama" else supported.get(model, 0)
        if (not valid_text(model, 200) or type(dimensions) is not int or not 1 <= dimensions <= maximum):
            errors.append("EMBEDDING_MODEL hoặc EMBEDDING_DIMENSIONS không được client hỗ trợ.")
    if config.get("AI_REQUEST_TIMEOUT_SECONDS", 0) <= 0:
        errors.append("AI_REQUEST_TIMEOUT_SECONDS phải lớn hơn 0.")
    if not 0 <= config.get("AI_MAX_RETRIES", -1) <= 10:
        errors.append("AI_MAX_RETRIES phải từ 0 đến 10.")
    return errors


def run_llm(config, *, grounded):
    client = LLMClient(config)
    try:
        response = client.answer_question(
            "Theo đoạn nguồn, các dịch vụ trong SOA giao tiếp qua gì?" if grounded
            else "Giải thích REST trong tối đa hai câu bằng tiếng Việt.",
            EXCERPTS if grounded else [], history=[],
            mode="COURSE_CONTEXT" if grounded else "GENERAL",
        )
        emit({"check": "grounded_provider_only" if grounded else "general_provider_only",
              "ok": True, "answer_status": response["answer_status"],
              "has_external_knowledge": response["has_external_knowledge"],
              "content_preview": response["content"][:400],
              "citation_count": len(response["citations"])})
    finally:
        client.close()


def run_embedding(config):
    client = EmbeddingClient(config)
    try:
        model, dimensions = client.embedding_profile()
        vectors = client.embed_texts(["SOA tổ chức hệ thống thành các dịch vụ."], model, dimensions)
        emit({"check": "embedding_provider_only", "ok": True,
              "vector_count": len(vectors), "dimensions": len(vectors[0])})
    finally:
        client.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="Chỉ kiểm tra cấu hình, không gọi API")
    parser.add_argument("--general", action="store_true", help="Gọi LLM thật cho câu hỏi GENERAL công khai")
    parser.add_argument("--embedding", action="store_true", help="Tạo một embedding thật cho văn bản công khai")
    parser.add_argument("--grounded", action="store_true", help="Thử LLM với excerpt mẫu; không phải RAG qua database")
    args = parser.parse_args(argv)
    calls = args.general or args.embedding or args.grounded
    if args.check_only and calls:
        parser.error("--check-only không dùng cùng các cờ gọi API")
    env_path = BACKEND_DIR / ".env"
    load_dotenv(env_path, override=False)
    try:
        config = get_config()
        errors = readiness(config, llm=not calls or args.general or args.grounded,
                           embedding=not calls or args.embedding)
        if errors:
            emit({"check": "configuration", "ok": False, "errors": errors,
                  "env_file_exists": env_path.exists(), "provider_called": False})
            return 2
        if not calls:
            emit({"check": "configuration", "ok": True, "provider_called": False,
                  "note": "Cấu hình có đủ trường; chưa xác minh key, quyền model hoặc kết nối mạng."})
            return 0
        if args.general:
            run_llm(config, grounded=False)
        if args.embedding:
            run_embedding(config)
        if args.grounded:
            run_llm(config, grounded=True)
        return 0
    except (EmbeddingError, LLMError) as error:
        emit({"ok": False, "error_code": error.code, "status": error.status, "message": str(error),
              "provider_status": getattr(error, "provider_status", None),
              "provider_code": getattr(error, "provider_code", None)})
        return 1
    except (ValueError, TypeError):
        emit({"ok": False, "error_code": "CONFIG_INVALID", "message": "Cấu hình kiểu số không hợp lệ."})
        return 2
    except Exception:
        # Do not print traceback/provider payloads: they may contain private data.
        emit({"ok": False, "error_code": "CHECK_FAILED",
              "message": "Không hoàn tất kiểm tra. Xem cấu hình và phụ thuộc cục bộ; không chia sẻ API key."})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
