"""Truy cập dữ liệu mục tiêu điểm của sinh viên trong PostgreSQL (UC08, UC09)."""

from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from .models import GradeGoal


def list_goals(owner_id: UUID, course_id: str | None = None) -> list[GradeGoal]:
    """Liệt kê tất cả mục tiêu của owner theo thứ tự ổn định."""
    stmt = sa.select(GradeGoal).where(GradeGoal.client_session_id == owner_id)
    if course_id is not None:
        stmt = stmt.where(GradeGoal.course_id == course_id)
    stmt = stmt.order_by(GradeGoal.updated_at.desc(), GradeGoal.id.asc())
    return list(db.session.scalars(stmt).all())


def get_goal_for_owner(goal_id: UUID, owner_id: UUID) -> GradeGoal | None:
    """Tìm mục tiêu theo ID và đúng owner của phiên hiện tại."""
    return db.session.scalar(
        sa.select(GradeGoal).where(
            GradeGoal.id == goal_id,
            GradeGoal.client_session_id == owner_id,
        )
    )


def find_duplicate_goal(
    owner_id: UUID,
    course_id: str,
    scope_type: str,
    quiz_group_id: str | None,
) -> GradeGoal | None:
    """Kiểm tra mục tiêu trùng phạm vi trong cùng phiên."""
    stmt = sa.select(GradeGoal).where(
        GradeGoal.client_session_id == owner_id,
        GradeGoal.course_id == course_id,
        GradeGoal.scope_type == scope_type,
    )
    if quiz_group_id is None:
        stmt = stmt.where(GradeGoal.quiz_group_id.is_(None))
    else:
        stmt = stmt.where(GradeGoal.quiz_group_id == quiz_group_id)
    return db.session.scalar(stmt)


def create_goal(goal: GradeGoal) -> GradeGoal:
    """Lưu mục tiêu mới vào DB."""
    db.session.add(goal)
    db.session.commit()
    db.session.refresh(goal)
    return goal


def save_goal(goal: GradeGoal) -> GradeGoal:
    """Cập nhật mục tiêu đã thay đổi vào DB."""
    db.session.commit()
    db.session.refresh(goal)
    return goal
