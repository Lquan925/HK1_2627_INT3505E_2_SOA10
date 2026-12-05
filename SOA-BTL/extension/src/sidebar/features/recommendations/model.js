import { escapeHtml as e } from '../chat/model.js';

export function defaultEvidenceItem(number = 1) {
  return {
    external_quiz_id: 'quiz-01',
    question_number: number,
    topic_name: '',
    question_text: '',
    student_answer: '',
    official_points: 0,
    max_points: 1,
    data_source: 'MANUAL',
  };
}

export function buildAnalysisBody(draft, courseId, selectedDocIds) {
  const body = {
    course_id: String(courseId || draft.course_id || '').trim(),
  };
  if (draft.focus_topic && draft.focus_topic.trim()) body.focus_topic = draft.focus_topic.trim();
  if (draft.useStoredOnly !== true && draft.evidence.length) {
    body.evidence = draft.evidence.map((item, idx) => ({
      external_quiz_id: String(item.external_quiz_id || 'quiz-01').trim(),
      question_number: Number(item.question_number || idx + 1),
      ...(String(item.topic_name || '').trim() ? { topic_name: String(item.topic_name).trim() } : {}),
      question_text: String(item.question_text || '').trim(),
      student_answer: String(item.student_answer ?? ''),
      official_points: Number(item.official_points),
      max_points: Number(item.max_points),
      data_source: item.data_source === 'PORTAL' ? 'PORTAL' : 'MANUAL',
    }));
  }
  if (selectedDocIds.length) body.document_ids = selectedDocIds;
  return body;
}

export function renderRecommendations(state, hasQuizAnalysisConsent, hasDocAnalysisConsent, selectedDocs) {
  const draft = state.analysisDraft;
  const analysis = state.learningAnalysis;

  return `<h2>Gợi ý ôn tập (UC10)</h2>
<p class="subtitle">Phân tích từ dữ liệu chi tiết từng câu hỏi; tách bạch bằng chứng quan sát và suy luận AI.</p>
<div class="card">
  <label class="doc-row" style="border-top:0">
    <input type="checkbox" id="analysis-quiz-consent" ${hasQuizAnalysisConsent ? 'checked' : ''}>
    <span>Cho phép dùng bài làm Portal để phân tích (QUIZ_SUBMISSIONS · LEARNING_ANALYSIS)</span>
  </label>
  <label class="doc-row" style="border-bottom:0">
    <input type="checkbox" id="analysis-doc-consent" ${hasDocAnalysisConsent ? 'checked' : ''}>
    <span>Cho phép đối chiếu tài liệu môn (COURSE_DOCUMENTS · LEARNING_ANALYSIS)</span>
  </label>
</div>

<form id="analysis-form" class="card">
  <h3>Thiết lập phân tích</h3>
  <label for="an-course-id">Mã môn</label>
  <input id="an-course-id" value="${e(state.courseId || draft.course_id)}" required>
  <label for="an-focus">Chủ đề muốn tập trung (tuỳ chọn)</label>
  <input id="an-focus" value="${e(draft.focus_topic)}" placeholder="Ví dụ: RESTful API & OpenAPI">
  <p class="small muted">Đang chọn ${selectedDocs.length} tài liệu đã lập chỉ mục để gợi ý nguồn ôn tập.</p>
  <label class="doc-row" style="border:0"><input type="checkbox" id="an-use-stored" ${draft.useStoredOnly ? 'checked' : ''}><span>Tự lấy dữ liệu câu hỏi từ các lượt Review quiz đã lưu cho môn này</span></label>
  ${!draft.useStoredOnly ? `<div class="row between spaced"><h3>Bằng chứng câu hỏi</h3><button type="button" data-action="add-evidence">+ Thêm câu</button></div>
  ${draft.evidence.map((ev, idx) => `<div class="subcard">
    <div class="row between"><strong>Mục #${idx + 1}</strong><button type="button" class="text-button" data-remove-evidence="${idx}">Xoá</button></div>
    <div class="row">
      <div style="flex:1"><label>Mã Quiz</label><input data-ev-field="external_quiz_id" data-ev-idx="${idx}" value="${e(ev.external_quiz_id)}" required></div>
      <div style="width:76px"><label>Số câu</label><input type="number" min="1" data-ev-field="question_number" data-ev-idx="${idx}" value="${e(ev.question_number)}" required></div>
    </div>
    <label>Chủ đề (tuỳ chọn)</label>
    <input data-ev-field="topic_name" data-ev-idx="${idx}" value="${e(ev.topic_name ?? '')}" placeholder="Ví dụ: HTTP Status Codes">
    <label>Câu hỏi</label>
    <textarea rows="2" data-ev-field="question_text" data-ev-idx="${idx}" required>${e(ev.question_text)}</textarea>
    <label>Câu trả lời của bạn</label>
    <textarea rows="2" data-ev-field="student_answer" data-ev-idx="${idx}">${e(ev.student_answer)}</textarea>
    <div class="row">
      <div style="flex:1"><label>Điểm đạt</label><input type="number" step="0.01" min="0" data-ev-field="official_points" data-ev-idx="${idx}" value="${e(ev.official_points)}" required></div>
      <div style="flex:1"><label>Điểm tối đa</label><input type="number" step="0.01" min="0.1" data-ev-field="max_points" data-ev-idx="${idx}" value="${e(ev.max_points)}" required></div>
    </div>
  </div>`).join('')}` : ''}
  <div class="actions">
    <button type="submit" class="primary" ${state.busy ? 'disabled' : ''}>${state.busy ? 'Đang phân tích…' : 'Phân tích & gợi ý ôn tập'}</button>
    <button type="button" data-action="load-analyses" ${state.busy ? 'disabled' : ''}>Tải lịch sử phân tích</button>
  </div>
</form>

${state.learningAnalyses.length ? `<div class="card"><h3>Lịch sử phân tích</h3>${state.learningAnalyses.map(a => `<button type="button" class="history-row" data-open-analysis="${e(a.id)}" aria-current="${analysis?.id === a.id}"><strong>${e(a.course_id)}${a.focus_topic ? ' · ' + e(a.focus_topic) : ''}</strong><small>${a.has_sufficient_data ? 'Đủ căn cứ' : 'Thiếu một phần dữ liệu'}</small></button>`).join('')}</div>` : ''}

${analysis ? `<section class="card">
  <h3>Đề xuất ưu tiên ôn tập (${e(analysis.course_id)})</h3>
  ${!analysis.has_sufficient_data ? `<p class="scope">${e(analysis.data_limitations || 'Chỉ đủ dữ liệu phân tích một phần.')}</p>` : ''}
  ${analysis.recommendations.map(rec => `<div class="subcard">
    <div class="row between"><strong>#${e(rec.priority_rank)} · ${e(rec.topic_name)}</strong></div>
    <p class="small"><strong>Điểm yếu:</strong> ${e(rec.weakness_reason)}</p>
    <p class="small"><strong>Cách ôn:</strong> ${e(rec.study_advice)}</p>
    <p class="small"><strong>Bằng chứng quan sát:</strong></p>
    <ul class="small">${rec.observed_evidence.map(item => `<li>${e(item)}</li>`).join('')}</ul>
    <p class="small muted"><strong>Suy luận AI:</strong> ${e(rec.ai_inference)}</p>
    ${rec.related_document_title ? `<p class="small"><strong>Tài liệu liên quan:</strong> ${e(rec.related_document_title)}</p>` : (rec.related_document_note ? `<p class="small muted">${e(rec.related_document_note)}</p>` : '')}
  </div>`).join('')}
</section>` : ''}`;
}
