import { escapeHtml as e } from '../chat/model.js';

export function defaultGradeComponent(dataSource = 'MANUAL') {
  return {
    name: '',
    weight_percent: 20,
    max_score: 10,
    earned_score: '',
    is_completed: false,
    data_source: dataSource,
  };
}

export function buildCalculateBody(components) {
  return {
    components: components.map(comp => {
      const completed = Boolean(comp.is_completed);
      const earnedRaw = String(comp.earned_score ?? '').trim();
      return {
        name: String(comp.name || '').trim(),
        weight_percent: Number(comp.weight_percent),
        max_score: Number(comp.max_score),
        is_completed: completed,
        earned_score: completed ? (earnedRaw === '' ? null : Number(earnedRaw)) : null,
        data_source: comp.data_source === 'PORTAL' ? 'PORTAL' : 'MANUAL',
      };
    }),
  };
}

export function renderGradePlanning(state, hasGradeConsent) {
  const course = state.courseId || '';
  const selectedGoal = state.gradeGoals.find(g => g.id === state.selectedGoalId) || state.gradeGoals[0] || null;
  const components = state.gradeComponents;
  const calc = state.gradeCalculation;

  return `<h2>Mục tiêu & dự tính điểm (UC08–09)</h2>
<p class="subtitle">Tính theo trọng số thực tế (WEIGHTED_AVERAGE), không tự sửa điểm Portal.</p>
<div class="card">
  <form id="grade-course-form">
    <label for="grade-course-id">Mã môn học</label>
    <input id="grade-course-id" required maxlength="255" value="${e(course)}" placeholder="Ví dụ: 7040 hoặc INT3306">
    <div class="actions">
      <button type="submit">Tải mục tiêu</button>
      <button type="button" data-action="read-portal-grades" ${state.busy ? 'disabled' : ''}>Đọc bảng điểm Portal</button>
    </div>
  </form>
  <label class="doc-row spaced">
    <input type="checkbox" id="grade-portal-consent" ${hasGradeConsent ? 'checked' : ''}>
    <span>Cho phép dùng dữ liệu bảng điểm Portal (GRADE_BOOK · GRADE_PLANNING) cho môn này</span>
  </label>
</div>

<form id="grade-goal-form" class="card">
  <h3>Tạo mục tiêu mới</h3>
  <label for="goal-scope">Phạm vi</label>
  <select id="goal-scope">
    <option value="COURSE_FINAL">Điểm tổng kết môn (COURSE_FINAL)</option>
    <option value="QUIZ_AVERAGE">Trung bình nhóm quiz (QUIZ_AVERAGE)</option>
  </select>
  <label for="goal-quiz-group">Mã nhóm quiz (chỉ dùng cho QUIZ_AVERAGE)</label>
  <input id="goal-quiz-group" maxlength="120" placeholder="Ví dụ: quizzes-semester-1">
  <div class="row">
    <div style="flex:1"><label for="goal-target">Điểm mục tiêu</label><input id="goal-target" type="number" step="0.01" min="0" value="8" required></div>
    <div style="flex:1"><label for="goal-scale">Thang điểm</label><input id="goal-scale" type="number" step="0.1" min="1" value="10" required></div>
  </div>
  <label for="goal-source">Nguồn dữ liệu</label>
  <select id="goal-source">
    <option value="MANUAL">Tự nhập (MANUAL)</option>
    <option value="PORTAL">Từ Portal (PORTAL - cần consent)</option>
  </select>
  <button type="submit" class="primary spaced" ${state.busy ? 'disabled' : ''}>Lưu mục tiêu</button>
</form>

<div class="card">
  <h3>Mục tiêu đã lưu</h3>
  ${state.gradeGoals.length ? state.gradeGoals.map(g => `<button type="button" class="history-row" data-select-goal="${e(g.id)}" aria-current="${selectedGoal?.id === g.id}">
    <strong>${e(g.course_id)} · ${e(g.scope_type)}${g.quiz_group_id ? ' (' + e(g.quiz_group_id) + ')' : ''}</strong>
    <small>Mục tiêu: ${e(g.target_score)} / ${e(g.max_scale)} · ${e(g.data_source)}</small>
  </button>`).join('') : '<p class="small muted">Chưa có mục tiêu cho môn này.</p>'}
  ${selectedGoal ? `<form id="grade-update-form" class="spaced">
    <label for="goal-edit-target">Cập nhật điểm mục tiêu (${e(selectedGoal.scope_type)})</label>
    <div class="row">
      <input id="goal-edit-target" type="number" step="0.01" min="0" max="${e(selectedGoal.max_scale)}" value="${e(selectedGoal.target_score)}" style="flex:1" required>
      <button type="submit" ${state.busy ? 'disabled' : ''}>Cập nhật</button>
    </div>
  </form>` : ''}
</div>

<form id="grade-calc-form" class="card">
  <div class="row between"><h3>Thành phần điểm (tổng trọng số = 100%)</h3><button type="button" data-action="add-grade-comp">+ Thêm</button></div>
  ${components.map((comp, idx) => `<div class="subcard" data-grade-comp="${idx}">
    <div class="row between"><strong>Thành phần #${idx + 1} (${e(comp.data_source)})</strong><button type="button" class="text-button" data-remove-grade-comp="${idx}">Xoá</button></div>
    <label>Tên bài / cột điểm</label>
    <input data-gc-field="name" data-gc-idx="${idx}" value="${e(comp.name)}" placeholder="Ví dụ: Quiz 1" required>
    <div class="row">
      <div style="flex:1"><label>Trọng số (%)</label><input type="number" step="0.1" min="0" max="100" data-gc-field="weight_percent" data-gc-idx="${idx}" value="${e(comp.weight_percent)}" required></div>
      <div style="flex:1"><label>Điểm tối đa</label><input type="number" step="0.1" min="0.1" data-gc-field="max_score" data-gc-idx="${idx}" value="${e(comp.max_score)}" required></div>
    </div>
    <div class="row spaced">
      <label class="doc-row" style="border:0;padding:0;flex:1"><input type="checkbox" data-gc-field="is_completed" data-gc-idx="${idx}" ${comp.is_completed ? 'checked' : ''}><span>Đã có điểm</span></label>
      <input type="number" step="0.01" min="0" data-gc-field="earned_score" data-gc-idx="${idx}" value="${e(comp.earned_score ?? '')}" placeholder="Điểm đạt" style="flex:1" ${comp.is_completed ? '' : 'disabled'}>
    </div>
  </div>`).join('')}
  <button type="submit" class="primary spaced" ${!selectedGoal || state.busy ? 'disabled' : ''}>${state.busy ? 'Đang tính…' : 'Tính điểm cần đạt'}</button>
</form>

${calc ? `<section class="answer card">
  <h3>Kết quả dự tính</h3>
  <p><strong>Tính khả thi:</strong> ${calc.is_feasible ? 'Khả thi' : 'Không khả thi với điểm còn lại'}</p>
  <p><strong>Điểm TB cần đạt ở phần còn lại:</strong> ${calc.required_avg_remaining_score !== null ? e(calc.required_avg_remaining_score) : 'Không còn thành phần chưa chấm'}</p>
  <p><strong>Điểm tối đa có thể đạt:</strong> ${e(calc.max_possible_final_score)}</p>
  <p class="small muted">${e(calc.explanation)}</p>
</section>` : ''}`;
}
