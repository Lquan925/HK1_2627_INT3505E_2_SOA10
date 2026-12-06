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

  const scopeLabel = s => ({ COURSE_FINAL: 'Tổng kết môn', QUIZ_AVERAGE: 'Trung bình quiz' }[s] || s);
  const sourceLabel = s => ({ MANUAL: 'Tự nhập', PORTAL: 'Từ Portal' }[s] || s);

  return `<h2>Mục tiêu & dự tính điểm</h2>
<p class="subtitle" title="Quy tắc tính trung bình có trọng số (WEIGHTED_AVERAGE)">Tính điểm cần đạt theo trọng số thực tế, không tự sửa điểm trên Portal.</p>
<div class="card">
  <form id="grade-course-form" class="inline-form">
    <div class="field"><label for="grade-course-id">Mã môn học</label><input id="grade-course-id" required maxlength="255" value="${e(course)}" placeholder="VD: 7040 hoặc INT3306"></div>
    <button type="submit">Tải</button>
    <button type="button" data-action="read-portal-grades" ${state.busy ? 'disabled' : ''}>Đọc bảng điểm</button>
  </form>
  <div class="toggle-list">
    <label class="toggle-item" title="GRADE_BOOK · GRADE_PLANNING"><span class="toggle-label">Dùng dữ liệu bảng điểm Portal<small>Cho phép đọc điểm thành phần của môn học này</small></span><span class="toggle-switch"><input type="checkbox" id="grade-portal-consent" ${hasGradeConsent ? 'checked' : ''}></span></label>
  </div>
</div>

<form id="grade-goal-form" class="card">
  <h3>Tạo mục tiêu mới</h3>
  <div class="grid-2">
    <div><label for="goal-scope">Phạm vi</label><select id="goal-scope"><option value="COURSE_FINAL">Tổng kết môn</option><option value="QUIZ_AVERAGE">TB nhóm quiz</option></select></div>
    <div><label for="goal-source">Nguồn</label><select id="goal-source"><option value="MANUAL">Tự nhập</option><option value="PORTAL">Từ Portal (cần quyền)</option></select></div>
  </div>
  <div class="grid-3">
    <div><label for="goal-target">Mục tiêu</label><input id="goal-target" type="number" step="0.01" min="0" value="8" required></div>
    <div><label for="goal-scale">Thang điểm</label><input id="goal-scale" type="number" step="0.1" min="1" value="10" required></div>
    <div><label for="goal-quiz-group">Nhóm quiz</label><input id="goal-quiz-group" maxlength="120" placeholder="Tuỳ chọn"></div>
  </div>
  <div class="sticky-actions"><button type="submit" class="primary" ${state.busy ? 'disabled' : ''}>Lưu mục tiêu</button></div>
</form>

<div class="card">
  <h3>Mục tiêu đã lưu</h3>
  ${state.gradeGoals.length ? state.gradeGoals.map(g => `<button type="button" class="history-row" data-select-goal="${e(g.id)}" aria-current="${selectedGoal?.id === g.id}">
    <strong title="${e(g.scope_type)}">${e(g.course_id)} · ${e(scopeLabel(g.scope_type))}${g.quiz_group_id ? ' (' + e(g.quiz_group_id) + ')' : ''}</strong>
    <small title="${e(g.data_source)}">Mục tiêu: ${e(g.target_score)} / ${e(g.max_scale)} · ${e(sourceLabel(g.data_source))}</small>
  </button>`).join('') : '<p class="small muted">Chưa có mục tiêu cho môn này.</p>'}
  ${selectedGoal ? `<form id="grade-update-form" class="inline-form spaced">
    <div class="field"><label for="goal-edit-target">Cập nhật mục tiêu (${e(scopeLabel(selectedGoal.scope_type))})</label><input id="goal-edit-target" type="number" step="0.01" min="0" max="${e(selectedGoal.max_scale)}" value="${e(selectedGoal.target_score)}" required></div>
    <button type="submit" ${state.busy ? 'disabled' : ''}>Cập nhật</button>
  </form>` : ''}
</div>

<form id="grade-calc-form" class="card">
  <div class="row between"><h3>Thành phần điểm (tổng = 100%)</h3><button type="button" data-action="add-grade-comp">+ Thêm</button></div>
  ${components.map((comp, idx) => `<div class="subcard" data-grade-comp="${idx}">
    <div class="row between"><strong title="${e(comp.data_source)}">Cột điểm #${idx + 1} · ${e(sourceLabel(comp.data_source))}</strong><button type="button" class="text-button" data-remove-grade-comp="${idx}">Xoá</button></div>
    <div class="grid-2">
      <div><label>Tên bài / cột điểm</label><input data-gc-field="name" data-gc-idx="${idx}" value="${e(comp.name)}" placeholder="VD: Giữa kỳ" required></div>
      <div style="display:flex;align-items:flex-end"><label class="toggle-item compact" style="width:100%"><span class="toggle-label">Đã có điểm</span><span class="toggle-switch"><input type="checkbox" data-gc-field="is_completed" data-gc-idx="${idx}" ${comp.is_completed ? 'checked' : ''}></span></label></div>
    </div>
    <div class="grid-3">
      <div><label>Trọng số (%)</label><input type="number" step="0.1" min="0" max="100" data-gc-field="weight_percent" data-gc-idx="${idx}" value="${e(comp.weight_percent)}" required></div>
      <div><label>Điểm tối đa</label><input type="number" step="0.1" min="0.1" data-gc-field="max_score" data-gc-idx="${idx}" value="${e(comp.max_score)}" required></div>
      <div><label>Điểm đạt</label><input type="number" step="0.01" min="0" data-gc-field="earned_score" data-gc-idx="${idx}" value="${e(comp.earned_score ?? '')}" placeholder="—" ${comp.is_completed ? '' : 'disabled'}></div>
    </div>
  </div>`).join('')}
  <div class="sticky-actions"><button type="submit" class="primary" ${!selectedGoal || state.busy ? 'disabled' : ''}>${state.busy ? 'Đang tính…' : 'Tính điểm cần đạt'}</button></div>
</form>

${calc ? `<section class="answer card">
  <h3>Kết quả dự tính</h3>
  <p><strong>Tính khả thi:</strong> ${calc.is_feasible ? 'Khả thi' : 'Không khả thi với điểm còn lại'}</p>
  <p><strong>Điểm TB cần đạt phần còn lại:</strong> ${calc.required_avg_remaining_score !== null ? e(calc.required_avg_remaining_score) : 'Đã hoàn thành hết'}</p>
  <p><strong>Điểm tối đa có thể đạt:</strong> ${e(calc.max_possible_final_score)}</p>
  <p class="small muted">${e(calc.explanation)}</p>
</section>` : ''}`;
}
