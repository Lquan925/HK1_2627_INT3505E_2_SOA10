"""Controlled-latency Ollama-compatible Stub AI Server for Load Testing.

Speaks the exact REST contract used by ``student_assistant.integrations.ollama``:
- ``GET  /health``     — liveness & latency configuration check
- ``POST /api/embed``  — deterministic L2-normalized vectors of exact ``dimensions``
- ``POST /api/chat``   — schema-valid JSON responses for GENERAL, COURSE_CONTEXT
                         (with verbatim quotes passing ``checked_citations``) and summary

Uses only the Python standard library (``ThreadingHTTPServer``) so it handles
100+ concurrent virtual users without external dependencies and without touching
production backend source code or real Gemini/OpenAI quotas.
"""

from __future__ import annotations

import argparse
from hashlib import blake2b
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import random
import re
import time

_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ỹ]+")


def _float_env(name: str, default: float) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return max(float(raw), 0.0)
    except ValueError:
        return default


def _sleep_ms(base_ms: float, jitter_ms: float) -> None:
    if base_ms <= 0 and jitter_ms <= 0:
        return
    delay_ms = base_ms
    if jitter_ms > 0:
        delay_ms = max(0.0, base_ms + random.uniform(-jitter_ms, jitter_ms))
    if delay_ms > 0:
        time.sleep(delay_ms / 1000.0)


def build_deterministic_vector(text: str, dimensions: int) -> list[float]:
    """Generate a deterministic, L2-normalized vector so pgvector cosine score > 0.

    Tokens hash into vector buckets while a small positive baseline component in
    slot 0 ensures related course queries reliably obtain positive cosine similarity.
    """
    vec = [0.0] * dimensions
    vec[0] = 0.35
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        vec[1 % dimensions] = 1.0
    else:
        for tok in tokens[:128]:
            digest = blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % dimensions
            vec[idx] += 1.0
            idx2 = int.from_bytes(digest[4:], "big") % dimensions
            vec[idx2] += 0.5

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _pick_verbatim_quote(source_text: str, max_len: int = 120) -> str:
    """Select a guaranteed verbatim substring matching ``_match_verbatim_quote``."""
    stripped = source_text.strip()
    if not stripped:
        return source_text[:1] or "x"
    first_line = stripped.splitlines()[0].strip()
    candidate = first_line[:max_len].strip() if first_line else stripped[:max_len].strip()
    if candidate and candidate in source_text:
        return candidate
    return stripped[: min(len(stripped), max_len)]


def build_chat_answer(user_payload: dict) -> dict:
    """Build a schema-compliant JSON response for LLMClient's strict validators."""
    # Summary task: {"excerpts": [...], "detail_level": "SHORT"|"DETAILED", "topic": ...}
    if "detail_level" in user_payload:
        excerpts = user_payload.get("excerpts") or []
        citations = []
        if excerpts:
            first = excerpts[0]
            citations.append(
                {
                    "chunk_id": first["chunk_id"],
                    "quote": _pick_verbatim_quote(first["text"]),
                }
            )
        return {
            "summary": "Tóm tắt kiểm thử tải: tài liệu trình bày nguyên tắc thiết kế SOA, phân tách module và quản lý vòng đời API.",
            "citations": citations,
        }

    mode = user_payload.get("mode", "GENERAL")
    if mode == "GENERAL":
        question = str(user_payload.get("question") or "").strip()[:80]
        return {
            "content": f"Trả lời kiến thức chung (stub load test) cho câu hỏi: {question}. SOA tổ chức hệ thống thành các dịch vụ độc lập.",
            "answer_status": "ANSWERED",
            "has_external_knowledge": True,
            "external_knowledge_note": "Câu trả lời dựa trên kiến thức chung, không sử dụng tài liệu Portal.",
            "citations": [],
        }

    excerpts = user_payload.get("excerpts") or []
    if not excerpts:
        return {
            "content": "Chưa có đủ tài liệu phù hợp để trả lời câu hỏi này.",
            "answer_status": "INSUFFICIENT_CONTEXT",
            "has_external_knowledge": False,
            "external_knowledge_note": None,
            "citations": [],
        }

    first = excerpts[0]
    quote = _pick_verbatim_quote(first["text"])
    label = first.get("location_label") or "tài liệu môn học"
    return {
        "content": f"Theo {label}, nội dung tài liệu nêu rõ: {quote}",
        "answer_status": "ANSWERED",
        "has_external_knowledge": False,
        "external_knowledge_note": None,
        "citations": [{"chunk_id": first["chunk_id"], "quote": quote}],
    }


def make_handler(embed_latency_ms: float, chat_latency_ms: float, jitter_ms: float):
    class StubAIHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            # Keep stdout/stderr quiet during high-VU load tests.
            return

        def _send_json(self, status: int, body: dict) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            if self.path == "/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "embed_latency_ms": embed_latency_ms,
                        "chat_latency_ms": chat_latency_ms,
                        "jitter_ms": jitter_ms,
                    },
                )
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self):
            try:
                body = self._read_json()
            except Exception:
                self._send_json(400, {"error": "invalid_json"})
                return

            if self.path == "/api/embed":
                _sleep_ms(embed_latency_ms, jitter_ms)
                texts = body.get("input") or []
                dimensions = int(body.get("dimensions") or 1536)
                embeddings = [build_deterministic_vector(str(t), dimensions) for t in texts]
                self._send_json(200, {"embeddings": embeddings})
                return

            if self.path == "/api/chat":
                _sleep_ms(chat_latency_ms, jitter_ms)
                messages = body.get("messages") or []
                user_text = ""
                for msg in reversed(messages):
                    if isinstance(msg, dict) and msg.get("role") == "user":
                        user_text = str(msg.get("content") or "")
                        break
                try:
                    user_payload = json.loads(user_text) if user_text else {}
                except ValueError:
                    user_payload = {}

                answer = build_chat_answer(user_payload)
                self._send_json(
                    200,
                    {
                        "done": True,
                        "done_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(answer, ensure_ascii=False),
                        },
                    },
                )
                return

            self._send_json(404, {"error": "not_found"})

    return StubAIHandler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("STUB_AI_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("STUB_AI_PORT", "11434")))
    parser.add_argument(
        "--embed-latency-ms",
        type=float,
        default=_float_env("STUB_EMBED_LATENCY_MS", 15.0),
    )
    parser.add_argument(
        "--chat-latency-ms",
        type=float,
        default=_float_env("STUB_CHAT_LATENCY_MS", 60.0),
    )
    parser.add_argument(
        "--jitter-ms",
        type=float,
        default=_float_env("STUB_JITTER_MS", 10.0),
    )
    args = parser.parse_args(argv)

    handler = make_handler(args.embed_latency_ms, args.chat_latency_ms, args.jitter_ms)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    server.daemon_threads = True
    print(
        f"[stub-ai] Listening on http://{args.host}:{args.port} "
        f"(embed={args.embed_latency_ms}ms, chat={args.chat_latency_ms}ms, jitter=+-{args.jitter_ms}ms)",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
