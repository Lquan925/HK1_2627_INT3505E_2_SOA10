"""Kiểm tra và tuần tự hóa dữ liệu cho gợi ý comment (UC07 - Stateless)."""

from dataclasses import dataclass

from ...errors import bad_request, unprocessable
from ...shared.validation import require_enum

COMMENT_PURPOSES = ("REQUEST_REGRADE", "ASK_EXPLANATION")
COMMENT_TONES = ("CONCISE", "FORMAL", "DETAILED")
COMMENT_NOTE = "Vui lòng kiểm tra và chỉnh sửa nội dung trước khi tự gửi trên University Portal."


@dataclass(frozen=True)
class CommentSuggestionInput:
    purpose: str
    tone: str
    question_numbers: list[int] | None
    student_note: str | None


def parse_comment_suggestion(body: dict) -> CommentSuggestionInput:
    purpose = require_enum(body, "purpose", COMMENT_PURPOSES)
    tone = require_enum(body, "tone", COMMENT_TONES)

    raw_numbers = body.get("question_numbers")
    question_numbers: list[int] | None = None
    if raw_numbers is not None:
        if not isinstance(raw_numbers, list) or not 1 <= len(raw_numbers) <= 200:
            raise bad_request(
                "Trường 'question_numbers' phải là mảng từ 1 đến 200 số nguyên >= 1.",
                {"invalid_fields": ["question_numbers"]},
            )
        cleaned_numbers: list[int] = []
        for idx, value in enumerate(raw_numbers):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise bad_request(
                    f"Phần tử question_numbers[{idx}] phải là số nguyên >= 1.",
                    {"invalid_fields": ["question_numbers"]},
                )
            if value not in cleaned_numbers:
                cleaned_numbers.append(value)
        question_numbers = cleaned_numbers

    raw_note = body.get("student_note")
    student_note: str | None = None
    if raw_note is not None:
        if not isinstance(raw_note, str) or "\x00" in raw_note:
            raise bad_request("Trường 'student_note' phải là chuỗi hợp lệ hoặc null.", {"invalid_fields": ["student_note"]})
        cleaned_note = raw_note.strip()
        if len(cleaned_note) > 2000:
            raise bad_request("Trường 'student_note' tối đa 2000 ký tự.", {"invalid_fields": ["student_note"]})
        student_note = cleaned_note or None

    return CommentSuggestionInput(
        purpose=purpose,
        tone=tone,
        question_numbers=question_numbers,
        student_note=student_note,
    )


def validate_question_numbers(requested: list[int] | None, available: set[int]) -> None:
    if requested is None:
        return
    missing = [num for num in requested if num not in available]
    if missing:
        raise unprocessable(
            "INVALID_QUESTION_NUMBERS",
            f"Các câu hỏi {missing} không thuộc lượt đánh giá này.",
            {"missing_question_numbers": missing},
        )


def serialize_comment_suggestion(suggested_content: str) -> dict:
    return {
        "suggested_content": suggested_content,
        "note": COMMENT_NOTE,
    }
