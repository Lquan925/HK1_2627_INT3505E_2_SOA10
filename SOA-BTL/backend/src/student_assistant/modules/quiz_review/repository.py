"""Truy cập kết quả đánh giá tham khảo quiz để tái sử dụng cho UC06, UC07 và UC10."""

from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from .models import QuizReview, QuizReviewItem


def get_review_for_owner(review_id: UUID, owner_id: UUID) -> QuizReview | None:
    statement = sa.select(QuizReview).where(
        QuizReview.id == review_id,
        QuizReview.client_session_id == owner_id,
    ).execution_options(populate_existing=True)
    return db.session.scalar(statement)


def get_review_items(review_id: UUID) -> list[QuizReviewItem]:
    statement = (
        sa.select(QuizReviewItem)
        .where(QuizReviewItem.review_id == review_id)
        .order_by(QuizReviewItem.question_number.asc())
    )
    return list(db.session.scalars(statement).all())


def list_reviews(owner_id: UUID, course_id: str | None = None) -> list[QuizReview]:
    statement = sa.select(QuizReview).where(QuizReview.client_session_id == owner_id)
    if course_id is not None:
        statement = statement.where(QuizReview.course_id == course_id)
    statement = statement.order_by(QuizReview.created_at.desc(), QuizReview.id.asc())
    return list(db.session.scalars(statement).all())


def create_review(review: QuizReview, items: list[QuizReviewItem]) -> tuple[QuizReview, list[QuizReviewItem]]:
    db.session.add(review)
    db.session.flush()
    for item in items:
        item.review_id = review.id
    db.session.add_all(items)
    db.session.commit()
    return review, get_review_items(review.id)
