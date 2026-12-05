import { escapeHtml as e } from '../chat/model.js';

export function defaultQuizItem(number = 1) {
  return {
    question_number: number,
    question_type: 'ESSAY',
    question_text: '',
    student_answer: '',
    correct_answer_or_rubric: '',
    official_points: 0,
    max_points: 1,
  };
}

export function buildQuizReviewBody(draft, courseId) {
  return {
    course_id: String(courseId || draft.course_id || '').trim(),
    external_quiz_id: String(draft.external_quiz_id || 'quiz-manual-01').trim(),
    quiz_title: String(draft.quiz_title || 'Bài kiểm tra').trim(),
    quiz_status: 'GRADED',
    data_source: draft.data_source === 'PORTAL' ? 'PORTAL' : 'MANUAL',
    is_complete_attempt: Boolean(draft.is_complete_attempt),
    portal_official_score: draft.portal_official_score !== '' && draft.portal_official_score !== null ? Number(draft.portal_official_score) : null,
    portal_max_score: draft.portal_max_score !== '' && draft.portal_max_score !== null ? Number(draft.portal_max_score) : null,
    items: draft.items.map((item, idx) => ({
      question_number: Number(item.question_number || idx + 1),
      question_type: item.question_type === 'MULTIPLE_CHOICE' ? 'MULTIPLE_CHOICE' : 'ESSAY',
      question_text: String(item.question_text || '').trim(),
      student_answer: String(item.student_answer ?? ''),
      correct_answer_or_rubric: String(item.correct_answer_or_rubric ?? '').trim() || null,
      official_points: Number(item.official_points),
      max_points: Number(item.max_points),
    })),
  };
}

export function renderQuizReview(state, hasQuizConsent, hasCommentConsent) {
  const draft = state.quizDraft;
  const review = state.quizReview;
  const comment = state.commentSuggestion;

  return `<h2>Review quiz & Gợi ý comment (UC06–07)</h2>
<p class="subtitle">AI chỉ đánh giá tham khảo và soạn nháp comment; không sửa điểm hoặc tự gửi lên Portal.</p>
<div class="card">
  <div class="actions" style="margin-top:0">
    <button type="button" data-action="read-portal-quiz" ${state.busy ? 'disabled' : ''}>Đọc từ trang Quiz Portal</button>
    <button type="button" data-action="load-quiz-reviews" ${state.busy ? 'disabled' : ''}>Tải lịch sử review</button>
  </div>
  <label class="doc-row spaced">
    <input type="checkbox" id="quiz-portal-consent" ${hasQuizConsent ? 'checked' : ''}>
    <span>Cho phép dùng bài làm Quiz Portal (QUIZ_SUBMISSIONS · QUIZ_REVIEW)</span>
  </label>
  <label class="doc-row">
    <input type="checkbox" id="comment-portal-consent" ${hasCommentConsent ? 'checked' : ''}>
    <span>Cho phép gợi ý comment từ Quiz Portal (QUIZ_SUBMISSIONS · COMMENT_SUGGESTION)</span>
  </label>
</div>

<form id="quiz-review-form" class="card">
  <h3>Dữ liệu bài Quiz đã chấm</h3>
  <div class="row">
    <div style="flex:1"><label for="qr-course-id">Mã môn</label><input id="qr-course-id" value="${e(state.courseId || draft.course_id)}" required></div>
    <div style="flex:1"><label for="qr-ext-id">Mã Quiz</label><input id="qr-ext-id" value="${e(draft.external_quiz_id)}" required></div>
  </div>
  <label for="qr-title">Tên bài Quiz</label>
  <input id="qr-title" value="${e(draft.quiz_title)}" required>
  <div class="row">
    <div style="flex:1"><label for="qr-source">Nguồn dữ liệu</label><select id="qr-source"><option value="MANUAL" ${draft.data_source === 'MANUAL' ? 'selected' : ''}>Tự nhập (MANUAL)</option><option value="PORTAL" ${draft.data_source === 'PORTAL' ? 'selected' : ''}>Portal (PORTAL)</option></select></div>
    <div style="flex:1"><label class="doc-row spaced" style="border:0"><input type="checkbox" id="qr-complete" ${draft.is_complete_attempt ? 'checked' : ''}><span>Đủ toàn bộ câu hỏi</span></label></div>
  </div>
  <div class="row between spaced"><h3>Danh sách câu hỏi</h3><button type="button" data-action="add-quiz-item">+ Thêm câu</button></div>
  ${draft.items.map((item, idx) => `<div class="subcard">
    <div class="row between"><strong>Câu ${e(item.question_number)}</strong><button type="button" class="text-button" data-remove-quiz-item="${idx}">Xoá</button></div>
    <div class="row">
      <div style="width:76px"><label>Số câu</label><input type="number" min="1" data-qi-field="question_number" data-qi-idx="${idx}" value="${e(item.question_number)}" required></div>
      <div style="flex:1"><label>Loại</label><select data-qi-field="question_type" data-qi-idx="${idx}"><option value="ESSAY" ${item.question_type === 'ESSAY' ? 'selected' : ''}>Tự luận</option><option value="MULTIPLE_CHOICE" ${item.question_type === 'MULTIPLE_CHOICE' ? 'selected' : ''}>Trắc nghiệm</option></select></div>
    </div>
    <label>Nội dung câu hỏi</label>
    <textarea rows="2" data-qi-field="question_text" data-qi-idx="${idx}" required>${e(item.question_text)}</textarea>
    <label>Câu trả lời của bạn</label>
    <textarea rows="2" data-qi-field="student_answer" data-qi-idx="${idx}">${e(item.student_answer)}</textarea>
    <label>Đáp án chuẩn / Rubric (để trống nếu chưa có)</label>
    <textarea rows="2" data-qi-field="correct_answer_or_rubric" data-qi-idx="${idx}">${e(item.correct_answer_or_rubric ?? '')}</textarea>
    <div class="row">
      <div style="flex:1"><label>Điểm chính thức</label><input type="number" step="0.01" min="0" data-qi-field="official_points" data-qi-idx="${idx}" value="${e(item.official_points)}" required></div>
      <div style="flex:1"><label>Điểm tối đa</label><input type="number" step="0.01" min="0.1" data-qi-field="max_points" data-qi-idx="${idx}" value="${e(item.max_points)}" required></div>
    </div>
  </div>`).join('')}
  <button type="submit" class="primary spaced" ${state.busy ? 'disabled' : ''}>${state.busy ? 'Đang phân tích…' : 'Đánh giá tham khảo'}</button>
</form>

${state.quizReviews.length ? `<div class="card"><h3>Lượt review đã lưu</h3>${state.quizReviews.map(r => `<button type="button" class="history-row" data-open-quiz-review="${e(r.id)}" aria-current="${review?.id === r.id}"><strong>${e(r.quiz_title)} (${e(r.course_id)})</strong><small>${e(r.assessment_status)} · ${e(r.data_source)}</small></button>`).join('')}</div>` : ''}

${review ? `<section class="card">
  <h3>Kết quả đánh giá: ${e(review.quiz_title)}</h3>
  <p class="scope">${e(review.disclaimer)}</p>
  <p class="small"><strong>Trạng thái:</strong> ${e(review.assessment_status)} · <strong>Điểm chính thức:</strong> ${review.official_total_score !== null ? e(review.official_total_score) : 'Chưa đủ dữ liệu'} · <strong>AI tham khảo:</strong> ${review.ai_estimated_total_score !== null ? e(review.ai_estimated_total_score) : 'Chỉ định tính / thiếu rubric'}</p>
  ${review.assessment_limitations ? `<p class="small muted">${e(review.assessment_limitations)}</p>` : ''}
  ${review.items.map(it => `<div class="subcard">
    <div class="row between"><strong>Câu ${e(it.question_number)}</strong>${it.is_discrepant ? '<span class="tag">Có chênh lệch điểm</span>' : ''}</div>
    <p class="small">Chính thức: ${e(it.official_points)}/${e(it.max_points)} · AI tham khảo: ${it.ai_estimated_points !== null ? e(it.ai_estimated_points) : 'N/A'}</p>
    <p class="message-content small">${e(it.explanation)}</p>
    ${it.assessment_limitations ? `<p class="small muted">${e(it.assessment_limitations)}</p>` : ''}
  </div>`).join('')}

  <form id="comment-suggest-form" class="spaced">
    <h3>Soạn gợi ý comment gửi giảng viên (UC07)</h3>
    <div class="row">
      <div style="flex:1"><label for="cm-purpose">Mục đích</label><select id="cm-purpose"><option value="ASK_EXPLANATION">Hỏi giải thích</option><option value="REQUEST_REGRADE">Đề nghị xem lại điểm</option></select></div>
      <div style="flex:1"><label for="cm-tone">Văn phong</label><select id="cm-tone"><option value="FORMAL">Trang trọng</option><option value="CONCISE">Ngắn gọn</option><option value="DETAILED">Chi tiết</option></select></div>
    </div>
    <label for="cm-questions">Các câu cần trao đổi (cách nhau dấu phẩy, để trống = tất cả)</label>
    <input id="cm-questions" placeholder="Ví dụ: 1, 4">
    <label for="cm-note">Ghi chú thêm của bạn (tuỳ chọn)</label>
    <textarea id="cm-note" rows="2" maxlength="2000" placeholder="Ý chính bạn muốn nhờ thầy/cô xem lại…"></textarea>
    <button type="submit" class="primary spaced" ${state.busy ? 'disabled' : ''}>${state.busy ? 'Đang soạn…' : 'Tạo gợi ý comment'}</button>
  </form>
  ${comment ? `<div class="spaced"><label for="cm-output">Nội dung gợi ý (bạn tự kiểm tra & gửi trên Portal)</label><textarea id="cm-output" rows="5">${e(comment.suggested_content)}</textarea><p class="small muted">${e(comment.note)}</p><button type="button" class="spaced" data-action="copy-comment">Sao chép comment</button></div>` : ''}
</section>` : ''}`;
}
