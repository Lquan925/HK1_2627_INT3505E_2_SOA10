"""Đăng ký các Blueprint REST API của AI Student Assistant."""

from flask import Flask

from ..modules.auth.api import consents_bp, sessions_bp
from ..modules.chat.api import bp as chat_bp
from ..modules.comments.api import bp as comments_bp
from ..modules.documents.api import bp as documents_bp
from ..modules.grade_planning.api import bp as grade_planning_bp
from ..modules.quiz_review.api import bp as quiz_reviews_bp
from ..modules.recommendations.api import bp as recommendations_bp
from .v2 import chat_v2_bp, documents_v2_bp


def register_blueprints(app: Flask) -> None:
    """Gắn các nhóm API vào ứng dụng theo đường dẫn trong đặc tả OpenAPI."""
    blueprints = (
        (sessions_bp, "/api/v1/client-sessions"),
        (consents_bp, "/api/v1/consents"),
        (chat_bp, "/api/v1/chat"),
        (documents_bp, "/api/v1/documents"),
        (quiz_reviews_bp, "/api/v1/quiz-reviews"),
        (grade_planning_bp, "/api/v1"),
        (comments_bp, "/api/v1/comments"),
        (recommendations_bp, "/api/v1/learning-analyses"),
        # API V2 (breaking changes: pagination envelope + Bearer-only auth)
        (documents_v2_bp, "/api/v2/documents"),
        (chat_v2_bp, "/api/v2/chat"),
    )
    for blueprint, prefix in blueprints:
        app.register_blueprint(blueprint, url_prefix=prefix)
