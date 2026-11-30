"""Errors exposed by Chat endpoints without leaking another owner's data."""


class ChatError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def invalid_session():
    return ChatError(401, "INVALID_SESSION", "Phiên không hợp lệ hoặc đã hết hạn.")


def access_denied():
    return ChatError(403, "CHAT_ACCESS_DENIED", "Không đủ quyền sử dụng hội thoại hoặc tài liệu nguồn.")
