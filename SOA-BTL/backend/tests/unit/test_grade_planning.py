"""Kiểm thử đơn vị cho công thức tính điểm và kiểm tra dữ liệu grade_planning (UC08, UC09)."""

from decimal import Decimal
from uuid import uuid4

import pytest

from student_assistant.errors import ApiError
from student_assistant.modules.grade_planning.schemas import (
    GradeComponentInput,
    parse_calculate_grade,
    parse_create_grade_goal,
)
from student_assistant.modules.grade_planning.service import compute_weighted_average


def _comp(
    name: str,
    weight_percent: str | int | float,
    max_score: str | int | float = 10,
    earned_score: str | int | float | None = None,
    is_completed: bool = True,
    data_source: str = "MANUAL",
) -> GradeComponentInput:
    return GradeComponentInput(
        name=name,
        weight_percent=Decimal(str(weight_percent)),
        max_score=Decimal(str(max_score)),
        earned_score=Decimal(str(earned_score)) if earned_score is not None else None,
        is_completed=is_completed,
        data_source=data_source,
    )


def test_weighted_average_example_from_spec():
    # Ví dụ từ đặc tả UC09: 5 quiz trọng số 20%, đã làm 7, 8, 9; mục tiêu 8.0 => cần 8.0
    result = compute_weighted_average(
        goal_id=uuid4(),
        target_score=Decimal("8"),
        max_scale=Decimal("10"),
        components=[
            _comp("Quiz 1", 20, 10, 7, True),
            _comp("Quiz 2", 20, 10, 8, True),
            _comp("Quiz 3", 20, 10, 9, True),
            _comp("Quiz 4", 20, 10, None, False),
            _comp("Quiz 5", 20, 10, None, False),
        ],
    )
    assert result["is_feasible"] is True
    assert result["required_avg_remaining_score"] == pytest.approx(8.0)
    assert result["max_possible_final_score"] == pytest.approx(8.8)


def test_weighted_average_with_mixed_weights_and_scales():
    # Thành phần 1: 30%, 15/20 (= 7.5/10) -> đóng góp 2.25
    # Thành phần 2: 70%, chưa làm -> cần (8.2 - 2.25) / 0.7 = 8.5/10
    result = compute_weighted_average(
        goal_id=uuid4(),
        target_score=Decimal("8.2"),
        max_scale=Decimal("10"),
        components=[
            _comp("Midterm", 30, 20, 15, True),
            _comp("Final", 70, 100, None, False),
        ],
    )
    assert result["is_feasible"] is True
    assert result["required_avg_remaining_score"] == pytest.approx(8.5)
    assert result["max_possible_final_score"] == pytest.approx(9.25)


def test_infeasible_goal_still_returns_required_avg_and_max_possible():
    # Đã làm 50% được 4/10 -> đóng góp 2.0. Mục tiêu 8.0 -> max possible = 7.0, required = 12.0
    result = compute_weighted_average(
        goal_id=uuid4(),
        target_score=Decimal("8"),
        max_scale=Decimal("10"),
        components=[
            _comp("Quiz 1", 50, 10, 4, True),
            _comp("Quiz 2", 50, 10, None, False),
        ],
    )
    assert result["is_feasible"] is False
    assert result["max_possible_final_score"] == pytest.approx(7.0)
    assert result["required_avg_remaining_score"] == pytest.approx(12.0)


def test_all_completed_returns_null_required_avg():
    result = compute_weighted_average(
        goal_id=uuid4(),
        target_score=Decimal("8"),
        max_scale=Decimal("10"),
        components=[
            _comp("Quiz 1", 40, 10, 8, True),
            _comp("Quiz 2", 60, 10, 9, True),
        ],
    )
    assert result["is_feasible"] is True
    assert result["required_avg_remaining_score"] is None
    assert result["max_possible_final_score"] == pytest.approx(8.6)


def test_already_exceeded_target_clamps_required_avg_to_zero():
    result = compute_weighted_average(
        goal_id=uuid4(),
        target_score=Decimal("5"),
        max_scale=Decimal("10"),
        components=[
            _comp("Quiz 1", 60, 10, 10, True),
            _comp("Quiz 2", 40, 10, None, False),
        ],
    )
    assert result["is_feasible"] is True
    assert result["required_avg_remaining_score"] == pytest.approx(0.0)


def test_invalid_total_weight_raises_422():
    with pytest.raises(ApiError) as exc_info:
        compute_weighted_average(
            goal_id=uuid4(),
            target_score=Decimal("8"),
            max_scale=Decimal("10"),
            components=[
                _comp("Quiz 1", 40, 10, 8, True),
                _comp("Quiz 2", 40, 10, None, False),
            ],
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INVALID_GRADE_WEIGHTS"


def test_completed_missing_score_raises_insufficient_grade_data():
    with pytest.raises(ApiError) as exc_info:
        compute_weighted_average(
            goal_id=uuid4(),
            target_score=Decimal("8"),
            max_scale=Decimal("10"),
            components=[
                _comp("Quiz 1", 50, 10, None, True),
                _comp("Quiz 2", 50, 10, None, False),
            ],
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INSUFFICIENT_GRADE_DATA"


def test_incomplete_with_score_raises_invalid_grade_score():
    with pytest.raises(ApiError) as exc_info:
        compute_weighted_average(
            goal_id=uuid4(),
            target_score=Decimal("8"),
            max_scale=Decimal("10"),
            components=[
                _comp("Quiz 1", 50, 10, 8, True),
                _comp("Quiz 2", 50, 10, 7, False),
            ],
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INVALID_GRADE_SCORE"


def test_score_exceeding_max_score_raises_invalid_grade_score():
    with pytest.raises(ApiError) as exc_info:
        compute_weighted_average(
            goal_id=uuid4(),
            target_score=Decimal("8"),
            max_scale=Decimal("10"),
            components=[
                _comp("Quiz 1", 50, 10, 11, True),
                _comp("Quiz 2", 50, 10, None, False),
            ],
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INVALID_GRADE_SCORE"


def test_parse_create_grade_goal_validation():
    with pytest.raises(ApiError) as exc_info:
        parse_create_grade_goal(
            {
                "course_id": "INT3306",
                "scope_type": "COURSE_FINAL",
                "target_score": 8,
                "max_scale": 10,
                "grading_rule": "DROP_LOWEST",
                "data_source": "MANUAL",
            }
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "UNSUPPORTED_GRADING_RULE"

    with pytest.raises(ApiError) as exc_info:
        parse_create_grade_goal(
            {
                "course_id": "INT3306",
                "scope_type": "QUIZ_AVERAGE",
                "target_score": 8,
                "max_scale": 10,
                "grading_rule": "WEIGHTED_AVERAGE",
                "data_source": "MANUAL",
            }
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INVALID_GRADE_SCOPE"

    with pytest.raises(ApiError) as exc_info:
        parse_create_grade_goal(
            {
                "course_id": "INT3306",
                "scope_type": "COURSE_FINAL",
                "target_score": 11,
                "max_scale": 10,
                "grading_rule": "WEIGHTED_AVERAGE",
                "data_source": "MANUAL",
            }
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INVALID_GRADE_SCORE"


def test_parse_calculate_grade_rejects_empty_components():
    with pytest.raises(ApiError) as exc_info:
        parse_calculate_grade({"components": []})
    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "BAD_REQUEST"


def test_grade_planning_routes_match_openapi():
    from student_assistant import create_app

    app = create_app({"TESTING": True})
    routes = {
        (rule.rule, tuple(sorted(m for m in rule.methods if m not in {"HEAD", "OPTIONS"})))
        for rule in app.url_map.iter_rules()
        if rule.endpoint.startswith("grade_planning.")
    }
    assert routes == {
        ("/api/v1/grade-goals", ("GET",)),
        ("/api/v1/grade-goals", ("POST",)),
        ("/api/v1/grade-goals/<goal_id>", ("PATCH",)),
        ("/api/v1/grade-goals/<goal_id>/calculate", ("POST",)),
    }
