"""Quản lý mục tiêu và tính điểm cần đạt theo công thức, trọng số thực tế (UC08, UC09).

Kiểm tra tính khả thi; không tự giả định trọng số các quiz bằng nhau.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from ...errors import conflict, not_found, unprocessable
from ...extensions import db
from ...shared.auth import has_consent, require_consent
from . import repository
from .models import GradeGoal
from .schemas import CreateGradeGoalInput, GradeComponentInput, SUPPORTED_GRADING_RULE

GRADE_DATA_CATEGORY = "GRADE_BOOK"
GRADE_PURPOSE = "GRADE_PLANNING"
HUNDRED = Decimal("100")
ZERO = Decimal("0")


def _format_score(value: Decimal) -> str:
    """Định dạng số điểm gọn gàng để hiển thị trong lời giải thích."""
    normalized = value.quantize(Decimal("0.01")) if value != value.to_integral_value() else value.to_integral_value()
    return str(normalized)


def _require_portal_consent(owner_id: UUID, course_id: str) -> None:
    require_consent(owner_id, GRADE_DATA_CATEGORY, GRADE_PURPOSE, course_id)


def list_goals(owner_id: UUID, course_id: str | None, limit: int, offset: int) -> list[GradeGoal]:
    """Liệt kê mục tiêu của owner; loại bỏ mục tiêu PORTAL đã mất consent."""
    goals = repository.list_goals(owner_id, course_id)
    consent_cache: dict[str, bool] = {}
    visible: list[GradeGoal] = []

    for goal in goals:
        if goal.data_source == "PORTAL":
            allowed = consent_cache.get(goal.course_id)
            if allowed is None:
                allowed = has_consent(owner_id, GRADE_DATA_CATEGORY, GRADE_PURPOSE, goal.course_id)
                consent_cache[goal.course_id] = allowed
            if not allowed:
                continue
        visible.append(goal)

    return visible[offset : offset + limit]


def create_goal(owner_id: UUID, payload: CreateGradeGoalInput) -> GradeGoal:
    """Tạo mới mục tiêu điểm số cho môn học hoặc nhóm bài quiz."""
    if payload.data_source == "PORTAL":
        _require_portal_consent(owner_id, payload.course_id)

    if repository.find_duplicate_goal(owner_id, payload.course_id, payload.scope_type, payload.quiz_group_id):
        raise conflict("Mục tiêu điểm số đã tồn tại cho phạm vi này.")

    goal = GradeGoal(
        client_session_id=owner_id,
        course_id=payload.course_id,
        scope_type=payload.scope_type,
        quiz_group_id=payload.quiz_group_id,
        target_score=payload.target_score,
        max_scale=payload.max_scale,
        grading_rule=payload.grading_rule,
        data_source=payload.data_source,
    )
    try:
        return repository.create_goal(goal)
    except IntegrityError as exc:
        db.session.rollback()
        raise conflict("Mục tiêu điểm số đã tồn tại cho phạm vi này.") from exc


def update_goal(owner_id: UUID, goal_id: UUID, target_score: Decimal) -> GradeGoal:
    """Cập nhật mức điểm mục tiêu của owner trong thang điểm đã lưu."""
    goal = repository.get_goal_for_owner(goal_id, owner_id)
    if goal is None:
        raise not_found("Không tìm thấy mục tiêu điểm số.")

    if goal.data_source == "PORTAL":
        _require_portal_consent(owner_id, goal.course_id)

    max_scale = Decimal(goal.max_scale)
    if target_score < ZERO or target_score > max_scale:
        raise unprocessable(
            "INVALID_GRADE_SCORE",
            "Điểm mục tiêu 'target_score' phải nằm trong khoảng [0, max_scale].",
            {"invalid_fields": ["target_score"], "max_scale": float(max_scale)},
        )

    goal.target_score = target_score
    return repository.save_goal(goal)


def compute_weighted_average(
    goal_id: UUID,
    target_score: Decimal,
    max_scale: Decimal,
    components: list[GradeComponentInput],
) -> dict:
    """Tính điểm cần đạt theo công thức trung bình có trọng số (stateless).

    Không làm tròn giá trị trung gian trước khi xét tính khả thi.
    """
    total_weight = ZERO
    current_contribution = ZERO
    remaining_weight_ratio = ZERO
    remaining_count = 0

    for idx, comp in enumerate(components):
        if comp.weight_percent < ZERO or comp.weight_percent > HUNDRED:
            raise unprocessable(
                "INVALID_GRADE_WEIGHTS",
                f"Trọng số thành phần '{comp.name}' phải nằm trong [0, 100].",
                {"invalid_fields": [f"components[{idx}].weight_percent"]},
            )
        if comp.max_score <= ZERO:
            raise unprocessable(
                "INVALID_GRADE_SCORE",
                f"Điểm tối đa của thành phần '{comp.name}' phải lớn hơn 0.",
                {"invalid_fields": [f"components[{idx}].max_score"]},
            )

        if comp.is_completed:
            if comp.earned_score is None:
                raise unprocessable(
                    "INSUFFICIENT_GRADE_DATA",
                    f"Thành phần đã hoàn thành '{comp.name}' bị thiếu điểm đạt được.",
                    {"missing_fields": [f"components[{idx}].earned_score"]},
                )
            if comp.earned_score < ZERO or comp.earned_score > comp.max_score:
                raise unprocessable(
                    "INVALID_GRADE_SCORE",
                    f"Điểm đạt được của '{comp.name}' phải nằm trong [0, max_score].",
                    {"invalid_fields": [f"components[{idx}].earned_score"]},
                )
            weight_ratio = comp.weight_percent / HUNDRED
            current_contribution += (comp.earned_score / comp.max_score) * max_scale * weight_ratio
        else:
            if comp.earned_score is not None:
                raise unprocessable(
                    "INVALID_GRADE_SCORE",
                    f"Thành phần chưa hoàn thành '{comp.name}' không được gửi kèm điểm đạt được.",
                    {"invalid_fields": [f"components[{idx}].earned_score"]},
                )
            remaining_weight_ratio += comp.weight_percent / HUNDRED
            remaining_count += 1

        total_weight += comp.weight_percent

    if total_weight != HUNDRED:
        raise unprocessable(
            "INVALID_GRADE_WEIGHTS",
            f"Tổng trọng số phải bằng 100% (hiện tại: {_format_score(total_weight)}%).",
            {"invalid_fields": ["components"], "total_weight_percent": float(total_weight)},
        )

    max_possible_final_score = current_contribution + max_scale * remaining_weight_ratio
    is_feasible = target_score <= max_possible_final_score

    if remaining_weight_ratio > ZERO:
        required_avg: Decimal | None = max(ZERO, (target_score - current_contribution) / remaining_weight_ratio)
    else:
        required_avg = None

    if remaining_weight_ratio == ZERO:
        if is_feasible:
            explanation = (
                f"Tất cả thành phần đã hoàn thành với điểm tổng kết {_format_score(current_contribution)}/{_format_score(max_scale)}, "
                f"đạt mục tiêu {_format_score(target_score)}."
            )
        else:
            explanation = (
                f"Tất cả thành phần đã hoàn thành với điểm tổng kết {_format_score(current_contribution)}/{_format_score(max_scale)}, "
                f"không đạt mục tiêu {_format_score(target_score)}."
            )
    elif is_feasible:
        assert required_avg is not None
        explanation = (
            f"Bạn cần đạt trung bình {_format_score(required_avg)}/{_format_score(max_scale)} ở {remaining_count} "
            f"bài còn lại để hoàn thành mục tiêu {_format_score(target_score)} "
            f"(điểm tối đa có thể đạt: {_format_score(max_possible_final_score)})."
        )
    else:
        assert required_avg is not None
        explanation = (
            f"Mục tiêu {_format_score(target_score)} không khả thi vì ngay cả khi đạt điểm tối đa ở {remaining_count} "
            f"bài còn lại, điểm cao nhất có thể đạt chỉ là {_format_score(max_possible_final_score)}/{_format_score(max_scale)} "
            f"(cần trung bình {_format_score(required_avg)})."
        )

    return {
        "goal_id": str(goal_id),
        "target_score": float(target_score),
        "is_feasible": is_feasible,
        "required_avg_remaining_score": float(required_avg) if required_avg is not None else None,
        "max_possible_final_score": float(max_possible_final_score),
        "explanation": explanation,
    }


def calculate_grade(owner_id: UUID, goal_id: UUID, components: list[GradeComponentInput]) -> dict:
    """Dự tính mức điểm cần đạt cho mục tiêu đã lưu (stateless)."""
    goal = repository.get_goal_for_owner(goal_id, owner_id)
    if goal is None:
        raise not_found("Không tìm thấy mục tiêu điểm số.")

    if goal.grading_rule != SUPPORTED_GRADING_RULE:
        raise unprocessable(
            "UNSUPPORTED_GRADING_RULE",
            f"Hiện chỉ hỗ trợ công thức '{SUPPORTED_GRADING_RULE}'.",
        )

    uses_portal = goal.data_source == "PORTAL" or any(c.data_source == "PORTAL" for c in components)
    if uses_portal:
        _require_portal_consent(owner_id, goal.course_id)

    result = compute_weighted_average(
        goal_id=goal.id,
        target_score=Decimal(goal.target_score),
        max_scale=Decimal(goal.max_scale),
        components=components,
    )

    if uses_portal:
        _require_portal_consent(owner_id, goal.course_id)

    return result
