# Đặc tả Unit Test (Phần 2): BVA, Decision Table & Branch Coverage

- **Phạm vi:** `modules/auth/`, `shared/`, `modules/grade_planning/`, `modules/quiz_review/`, `modules/recommendations/`
- **Mã nguồn test bổ sung:** [test_part2_bva_decision_tables.py](../../backend/tests/unit/test_part2_bva_decision_tables.py)
- **Báo cáo Coverage xuất kèm:** `backend/htmlcov/index.html` & `backend/coverage.json`

---

## 1. Phân tích Giá trị biên (BVA — Biên thường & Biên mạnh)

| Nhóm kiểm thử | Tham số | Các điểm biên đã kiểm thử | Kết quả kỳ vọng |
| --- | --- | --- | --- |
| **JWT Secret** | Độ dài `JWT_SECRET` | `31` bytes (biên mạnh dưới), `32` bytes (biên tối thiểu), `33` bytes (trên biên) | `31`: `secret_is_usable=False` & ném `JwtError`; `32`, `33`: ký & giải mã hợp lệ |
| **JWT `exp` / `iat`** | Thời gian hết hạn & kiểu | `exp = now + 1s` (sát hạn), `exp == now` (đúng hạn), `exp < now` (quá hạn), `exp`/`iat` = `True` (`bool`) | Sát hạn: hợp lệ; đúng hạn & quá hạn: `JwtError`; `bool`: `JwtError` |
| **Rate Limiter** | Ngưỡng `limit = 3` | `limit - 1` (lần 2), `limit` (lần 3), `limit + 1` (lần 4) | Lần 2: `allowed=True, remaining=1`; lần 3: `allowed=True, remaining=0`; lần 4: `allowed=False, retry_after >= 1` (`429`) |
| **Grade Planning (Thang điểm)** | `max_scale`, `target_score` | `max_scale = 0.99`, `1`; Hệ 4 (`0`, `4.0`, `4.01`); Hệ 10 (`-0.01`, `10.0`, `10.01`) | `0.99`, `-0.01`, `4.01`, `10.01` → `422 INVALID_GRADE_SCORE`; còn lại hợp lệ (`Decimal`) |
| **Grade Planning (Trọng số)** | `weight_percent` & tổng | `(50, 50)`, `(50, 49.99)`, `(50, 50.01)`, `(-0.01, 100.01)`, `(100.01, -0.01)` | Chỉ `(50, 50)` hợp lệ; còn lại → `422 INVALID_GRADE_WEIGHTS` |

---

## 2. Bảng quyết định (Decision Table)

### 2.1. Xác thực song song `Authorization: Bearer` vs `X-Session-Token`
| Case | `Authorization` | `X-Session-Token` | Kết quả (`read_session_token`) | Mã HTTP |
| :-: | --- | --- | --- | :-: |
| 1 | *(Thiếu)* | *(Thiếu)* | `None` | `401 UNAUTHORIZED` |
| 2 | `Bearer valid.jwt.tok` | *(Thiếu)* | `"valid.jwt.tok"` | `200` (nếu phiên sống) |
| 3 | *(Thiếu)* | `opaque-session-token` | `"opaque-session-token"` | `200` (nếu phiên sống) |
| 4 | `Bearer tok1` | `tok2` | Ném `ApiError` (`AMBIGUOUS_SESSION_TOKEN`) | `400 BAD_REQUEST` |
| 5 | `Basic abc` (sai cú pháp) | `tok2` | Ném `ApiError` (`AMBIGUOUS_SESSION_TOKEN`) | `400 BAD_REQUEST` |

### 2.2. Ma trận Consent (`data_category × purpose × scope_type`)
- **Hợp lệ:** Toàn bộ các cặp trong `CATEGORY_PURPOSES` (`COURSE_DOCUMENTS × {KNOWLEDGE_QA, KNOWLEDGE_SEARCH, DOCUMENT_SUMMARY, LEARNING_ANALYSIS}`, `QUIZ_SUBMISSIONS × {QUIZ_REVIEW, COMMENT_SUGGESTION, LEARNING_ANALYSIS}`, `GRADE_BOOK × {GRADE_PLANNING, LEARNING_ANALYSIS, QUIZ_REVIEW, COMMENT_SUGGESTION}`) với `ALL_AUTHORIZED_COURSES` hoặc `SELECTED_COURSES` (có `course_ids`).
- **Không hợp lệ:** Cặp chéo sai (vd: `GRADE_BOOK × KNOWLEDGE_QA`) → `422`.

---

## 3. Báo cáo Coverage (Trước vs Sau khi bổ sung Unit Test)

Chạy bằng `coverage run --branch --source=src/student_assistant -m pytest tests\unit`:

| Module / File | Trước (385 tests) | Sau (417 tests) | Chênh lệch |
| --- | :-: | :-: | :-: |
| `grade_planning/schemas.py` | 73% | **85%** | **+12%** |
| `grade_planning/service.py` | 79% | **81%** | **+2%** |
| `quiz_review/schemas.py` | 60% | **71%** | **+11%** |
| `recommendations/schemas.py` | 62% | **73%** | **+11%** |
| `shared/validation.py` | 74% | **83%** | **+9%** |
| **Tổng 5 nhóm (`auth`, `shared`, `grade_planning`, `quiz_review`, `recommendations`)** | **68%** | **71%** | **+3%** |

*(Kết quả cuối: **417 passed, 0 failed** trong `8.71s`. Báo cáo chi tiết từng dòng/nhánh đã xuất tại `backend/htmlcov/index.html` và `backend/coverage.json`.)*
