import { escapeHtml as e, safeSourceUrl, validateQuestion, messageBody, consentUpdate, fetchHistory, displayError } from './features/chat/model.js';
import { detectPortalPage } from '../content/portal-policy.js';
import { requestPortalFileAccess } from './features/documents/file-permissions.js';
import { defaultGradeComponent, buildCalculateBody, renderGradePlanning } from './features/grade-planning/model.js';
import { defaultQuizItem, buildQuizReviewBody, renderQuizReview } from './features/quiz-review/model.js';
import { defaultEvidenceItem, buildAnalysisBody, renderRecommendations } from './features/recommendations/model.js';

const $ = selector => document.querySelector(selector);
const state = {
  config: {}, feature: location.hash === '#settings' ? 'settings' : 'chat', mode: 'GENERAL', courseId: '', courseName: '', portal: null,
  documents: [], selected: [], sessions: [], moreSessions: false, session: null, messages: [],
  consents: [], busy: false, loading: false, sending: false, readingPortal: false, uncertain: false, epoch: 0, account: 0, summary: null,
  gradeGoals: [], selectedGoalId: null, gradeComponents: [defaultGradeComponent()], gradeCalculation: null,
  quizDraft: { course_id: '', external_quiz_id: 'quiz-01', quiz_title: 'Bài kiểm tra', data_source: 'MANUAL', is_complete_attempt: true, portal_official_score: '', portal_max_score: '', items: [defaultQuizItem(1)] },
  quizReviews: [], quizReview: null, commentSuggestion: null,
  analysisDraft: { course_id: '', focus_topic: '', useStoredOnly: false, evidence: [defaultEvidenceItem(1)] },
  learningAnalyses: [], learningAnalysis: null,
};
const purposes = {
  KNOWLEDGE_QA: 'Hỏi đáp theo tài liệu',
  KNOWLEDGE_SEARCH: 'Tìm kiếm và xem toàn bộ đoạn nguồn',
  DOCUMENT_SUMMARY: 'Tóm tắt tài liệu',
  LEARNING_ANALYSIS: 'Phân tích & gợi ý ôn tập từ tài liệu',
};
let lastFocus = null;
let modalVersion = 0;
let configuring = false;
let autoReadSeq = 0;
let lastAutoReadUrl = null;
let suppressedAutoReadUrl = null;
const inlineNotice = (text, type = 'notice') => { const el = $(`#${type}`); el.hidden = !text; el.textContent = text || ''; };
const announce = text => { $('#announce').textContent = text; };
const selectedDocuments = () => state.documents.filter(d => state.selected.includes(d.id) && d.course_id === activeCourse() && d.index_status === 'INDEXED');
const activeCourse = () => state.session?.mode === 'COURSE_CONTEXT' ? state.session.course_id : state.courseId;
function errorHandler(error) {
  if ((error.status === 403 || error.status === 401) && !error.error_code?.startsWith('PORTAL_')) {
    state.epoch++; state.account++; state.loading = false; state.messages = []; state.documents = []; state.selected = []; state.summary = null;
    if ($('#modal').open) $('#modal').close();
    render();
  }
  inlineNotice(displayError(error), 'error');
}
async function message(type, fields = {}) {
  if (!globalThis.chrome?.runtime?.sendMessage) throw { message: 'Hãy mở sidebar từ extension đã cài bằng Load unpacked; file HTML mở trực tiếp không có kết nối extension.' };
  const result = await chrome.runtime.sendMessage({ type, ...fields });
  if (!result?.ok) throw result?.error || { message: 'Không nhận được phản hồi từ service worker.' };
  return result.data;
}
const api = request => message('API_REQUEST', { request });
function dialog(title, html) {
  modalVersion++;
  lastFocus = document.activeElement;
  $('#modal-title').textContent = title; $('#modal-body').innerHTML = html;
  if (!$('#modal').open) $('#modal').showModal();
}
function mode() { return state.session?.mode || state.mode; }
function formatTime(date) {
  const value = new Date(date); return Number.isNaN(value.getTime()) ? '' : value.toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' });
}
function link(url, label = 'Mở tài liệu gốc') { const safe = safeSourceUrl(url); return safe ? `<a href="${e(safe)}" target="_blank" rel="noopener noreferrer">${label} ↗</a>` : ''; }
function citations(items) {
  if (!Array.isArray(items) || !items.length) return '';
  return `<section class="citations" aria-label="Nguồn trích dẫn">${items.map((c, i) => `<details class="citation"><summary>[${i + 1}] ${e(c.document_title)}${c.location_label ? ' · ' + e(c.location_label) : ''}</summary><blockquote>${e(c.quoted_snippet)}</blockquote><div class="row"><button type="button" data-chunk="${e(c.chunk_id)}" data-document="${e(c.document_id)}">Xem đoạn nguồn</button>${link(state.documents.find(d => d.id === c.document_id)?.source_url)}</div></details>`).join('')}</section>`;
}
function renderChat() {
  const current = mode();
  let html = `<div class="segmented" role="group" aria-label="Chế độ hỏi đáp"><button type="button" data-mode="GENERAL" aria-pressed="${current === 'GENERAL'}" ${state.sending ? 'disabled' : ''}>Kiến thức chung</button><button type="button" data-mode="COURSE_CONTEXT" aria-pressed="${current === 'COURSE_CONTEXT'}" ${state.sending ? 'disabled' : ''}>Từ tài liệu</button></div>`;
  if (!state.config.hasToken) return html + '<div class="empty"><h2>Bắt đầu học cùng StudyMate</h2><p>Kết nối backend để tạo phiên và lưu hội thoại của bạn.</p><button type="button" class="primary" data-action="settings">Thiết lập kết nối</button></div>';
  if (state.loading) return html + '<p class="loading" role="status">Đang tải lịch sử từ backend…</p>';
  if (state.session) html += `<p class="small muted spaced">${e(state.session.course_name || state.session.course_id || 'Hỏi đáp chung')} · ${e(formatTime(state.session.created_at))}</p>`;
  if (!state.messages.length) html += `<div class="empty"><h2>Hôm nay mình học gì?</h2><p>${current === 'GENERAL' ? 'Đặt câu hỏi để bắt đầu một hội thoại mới.' : 'Chọn môn và tài liệu đã lập chỉ mục để hỏi có căn cứ.'}</p>${current === 'COURSE_CONTEXT' ? '<button type="button" data-action="documents">Chọn tài liệu</button>' : ''}</div>`;
  html += state.messages.map((m, i) => m.role === 'USER' ? `<div class="bubble">${e(m.content)}</div>` : `<article class="answer"><div class="answer-head"><strong>StudyMate${m.message_type === 'SUMMARY' ? ' · Tóm tắt' : ''}</strong><span class="muted small">${e(formatTime(m.created_at))}</span></div><div class="message-content">${e(m.content)}</div>${m.answer_status === 'INSUFFICIENT_CONTEXT' ? '<p class="scope">Chưa đủ căn cứ từ các tài liệu đã chọn.</p>' : ''}${m.has_external_knowledge ? `<p class="small muted">${e(m.external_knowledge_note || 'Có sử dụng kiến thức ngoài tài liệu.')}</p>` : ''}${m.is_partial_content ? '<p class="scope">Nội dung chỉ được đọc một phần.</p>' : ''}${m.coverage_note ? `<p class="small muted">${e(m.coverage_note)}</p>` : ''}${citations(m.citations)}<button type="button" class="text-button" data-copy="${i}">Sao chép câu trả lời</button></article>`).join('');
  if (state.sending) html += '<p class="loading" role="status">Đang chờ AI trả lời. Hãy chờ hoàn tất trước khi chuyển hội thoại hoặc gửi thêm câu hỏi.</p>';
  if (state.uncertain) html += '<p class="scope">Cần kiểm tra lại lịch sử trước khi gửi tiếp.</p><button type="button" data-action="reload">Tải lại lịch sử</button>';
  if (state.session) html += '<p><button type="button" class="text-button" data-action="reload">Tải lại hội thoại</button></p>';
  return html;
}
function hasConsent(purpose, category = 'COURSE_DOCUMENTS', courseId = state.courseId) {
  return state.consents.some(c => c.data_category === category && c.purpose === purpose && c.is_granted && (c.scope?.type === 'ALL_AUTHORIZED_COURSES' || (courseId && c.scope?.course_ids?.includes(courseId))));
}
function hasAllCourseConsent(category = 'COURSE_DOCUMENTS') {
  const items = state.consents.filter(c => c.data_category === category && c.is_granted);
  return !items.length || items.some(c => c.scope?.type === 'ALL_AUTHORIZED_COURSES');
}
function renderDocuments() {
  const course = activeCourse();
  const hasPageText = Boolean(state.portal?.sections?.length);
  return `<h2>Tài liệu & quyền sử dụng</h2><p class="subtitle">Tài liệu của phiên ứng dụng, được lọc theo môn.</p><form id="course-form"><label for="course-id">Mã môn trên backend / Portal</label><input id="course-id" required maxlength="255" value="${e(state.courseId)}" placeholder="Ví dụ: 7040 hoặc SOA trong demo"><button class="spaced" type="submit">Tải danh sách tài liệu</button></form>${state.session?.mode === 'COURSE_CONTEXT' && course !== state.courseId ? `<p class="scope">Hội thoại hiện tại thuộc môn ${e(course)}. Tạo chat mới để dùng môn khác.</p>` : ''}${state.portal ? `<h3 class="spaced">Dữ liệu đọc từ trang Portal</h3>${hasPageText ? `<div class="doc-row"><span><strong>Nội dung chữ trên trang: ${e(state.portal.pageTitle || state.portal.courseName)}</strong><span class="small muted">~${e(state.portal.sections[0].content.length)} ký tự${state.portal.isPartialContent ? ' · Một phần' : ''}</span></span><button type="button" data-action="sync-page" ${state.busy ? 'disabled' : ''}>Đồng bộ trang</button></div>` : ''}${(state.portal.warnings || []).map(warning => `<p class="scope">${e(warning)}</p>`).join('')}${!state.portal.documents.length ? '<p class="scope">Chưa tìm thấy file trên trang này. Thử mở Modules hoặc Files của môn, chờ trang tải xong rồi bấm Đọc trang.</p>' : ''}<p class="small muted spaced">${state.portal.documents.length} liên kết tài liệu. Tên file không chứng minh đã đọc được PDF. Đồng bộ chỉ gửi file bạn chọn, tối đa 8 MiB.</p>${state.portal.documents.map((d, i) => `<div class="doc-row"><span><strong>${e(d.title)}</strong><span class="small muted">Nguồn Portal · ${e(state.documents.find(source => source.external_doc_id === d.externalDocId && source.course_id === state.portal.courseId)?.index_status || 'Chưa đồng bộ')}</span></span><button type="button" data-sync="${i}" ${state.busy ? 'disabled' : ''}>Đồng bộ</button></div>`).join('')}<button type="button" class="text-button spaced" data-action="forget">Ngừng đọc / quên dữ liệu trang</button>` : ''}<h3 class="spaced">Tài liệu trên backend</h3>${state.documents.length ? state.documents.map(d => `<label class="doc-row"><input type="checkbox" data-select-document="${e(d.id)}" ${state.selected.includes(d.id) ? 'checked' : ''} ${d.index_status !== 'INDEXED' ? 'disabled' : ''}><span><strong>${e(d.title)}</strong><span class="small muted">${e(d.course_id)} · ${e(d.index_status)}${d.is_partial_content ? ' · Đọc một phần' : ''}</span>${d.source_url ? '<br>' + link(d.source_url) : ''}</span></label>`).join('') : '<p class="small muted">Chưa có tài liệu cho môn này. Đọc trang Portal để tìm file hoặc nội dung chữ, rồi đồng bộ.</p>'}<div class="actions"><button type="button" class="primary" data-action="ask-documents">Hỏi từ nguồn đã chọn</button><button type="button" data-action="summary">Tóm tắt</button></div><form id="consent-form" class="card"><h3>Quyền dữ liệu theo mục đích</h3><p class="small muted">Chỉ thay đổi khi bạn bấm Lưu quyền. Nếu quyền hiện tại áp dụng mọi môn, bỏ chọn sẽ thu hồi toàn bộ mục đích đó.</p><label class="doc-row"><input type="checkbox" id="consent-all-courses" ${hasAllCourseConsent() ? 'checked' : ''}><span><strong>Áp dụng cho tất cả môn học</strong></span></label>${Object.entries(purposes).map(([key, label]) => `<label class="doc-row"><input type="checkbox" name="purpose" value="${key}" ${hasConsent(key) ? 'checked' : ''}><span>${label}</span></label>`).join('')}<button type="submit" class="spaced">Lưu quyền</button></form><p class="scope">Consent không thay thế quyền truy cập nguồn. Backend cần bộ xác minh Portal thật để xử lý môn ${e(state.courseId || 'đang chọn')}.</p>`;
}
function renderSummary() {
  return `<h2>Tóm tắt tài liệu</h2><p class="subtitle">Dùng nguồn đã chọn trong Tài liệu. Kết quả được lưu vào lịch sử hội thoại.</p><p>${selectedDocuments().length} tài liệu đã lập chỉ mục được chọn.</p><button type="button" data-action="documents">Chọn nguồn</button><form id="summary-form"><label for="summary-topic">Chủ đề (bắt buộc nếu chọn nhiều tài liệu)</label><input id="summary-topic" maxlength="1000" placeholder="Ví dụ: Thiết kế hợp đồng API"><label for="summary-detail">Mức độ</label><select id="summary-detail"><option value="SHORT">Ngắn gọn</option><option value="DETAILED">Chi tiết</option></select><button type="submit" class="primary spaced" ${state.busy ? 'disabled' : ''}>${state.busy ? 'Đang xử lý…' : 'Tóm tắt'}</button></form>${state.summary ? `<section class="answer"><h3>Bản tóm tắt</h3><p class="message-content">${e(state.summary.summary)}</p>${state.summary.is_partial_content ? '<p class="scope">Chỉ đọc được một phần nội dung.</p>' : ''}<p class="small muted">${e(state.summary.coverage_note)}</p>${citations(state.summary.citations)}<button type="button" data-action="open-summary">Mở trong lịch sử</button></section>` : ''}`;
}
function renderSettings() {
  return `<h2>Kết nối backend</h2><p class="subtitle">Token bên dưới là token phiên ứng dụng do backend cấp, không phải token đăng nhập Portal.</p><form id="settings-form"><label for="base-url">Địa chỉ API</label><input type="url" id="base-url" value="${e(state.config.baseUrl || 'http://127.0.0.1:8000/api/v1')}" required><p class="small muted">Hỗ trợ localhost hoặc 127.0.0.1 tại cổng 8000/8001.</p><label for="session-token">Token phiên có sẵn (tuỳ chọn)</label><input type="password" id="session-token" autocomplete="off" placeholder="Để trống để giữ token đã lưu"><p class="small muted">${state.config.hasToken ? 'Đã lưu token trong extension.' : 'Chưa có token. Lưu & kết nối sẽ tạo phiên ứng dụng mới.'}</p><button type="submit" class="primary spaced">Lưu & kết nối</button></form><div class="card"><h3>Phiên ứng dụng</h3><p class="small muted">Mã phiên ứng dụng: ${e(state.config.ownerId || 'Token nhập lại chưa kèm mã phiên')}</p><p class="small muted">${state.config.expiresAt ? 'Hết hạn: ' + e(formatTime(state.config.expiresAt)) : 'Token nhập lại có thể không kèm ngày hết hạn.'}</p><p class="small muted">Đổi token hoặc tạo phiên mới sẽ chuyển sang lịch sử của phiên đó. Token cũ không được tự thay thế khi hết hạn.</p><button type="button" data-action="reset-identity">Tạo phiên ứng dụng mới</button></div><p class="small muted">API key AI được cấu hình trên backend. Extension không cần mật khẩu hoặc token Portal.</p>`;
}
function renderContextBar() {
  const readButton = $('[data-action="read"]');
  readButton.disabled = state.readingPortal;
  readButton.textContent = state.readingPortal ? 'Đang đọc…' : 'Đọc trang';
  $('#course-label').textContent = state.courseName || (state.courseId ? `Môn ${state.courseId}` : 'Chưa đọc trang Portal');
  $('#page-label').textContent = state.portal ? state.portal.pageTitle : (state.courseId ? `Mã môn: ${state.courseId}` : 'Tự động đọc khi mở trang môn học trên Portal.');
}
function renderAfterAutoRead(silent) {
  const focused = document.activeElement;
  const editingViewInput = silent && focused && $('#view')?.contains(focused) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(focused.tagName);
  if (editingViewInput) {
    renderContextBar();
    syncComposer();
    return;
  }
  render();
}
function render() {
  $('#feature').value = state.feature;
  renderContextBar();
  $('#connection').textContent = state.config.hasToken ? 'Đã có phiên' : 'Chưa kết nối';
  $('#chat-footer').hidden = state.feature !== 'chat';
  $('#view').setAttribute('aria-label', $('#feature').selectedOptions[0].textContent);
  const views = {
    chat: renderChat,
    documents: renderDocuments,
    summary: renderSummary,
    quiz: () => renderQuizReview(state, hasConsent('QUIZ_REVIEW', 'QUIZ_SUBMISSIONS'), hasConsent('COMMENT_SUGGESTION', 'QUIZ_SUBMISSIONS')),
    grades: () => renderGradePlanning(state, hasConsent('GRADE_PLANNING', 'GRADE_BOOK')),
    revision: () => renderRecommendations(state, hasConsent('LEARNING_ANALYSIS', 'QUIZ_SUBMISSIONS'), hasConsent('LEARNING_ANALYSIS', 'COURSE_DOCUMENTS'), selectedDocuments()),
    settings: renderSettings,
  };
  $('#view').innerHTML = (views[state.feature] || renderChat)();
  syncComposer();
}
function syncComposer() {
  $('#character-count').textContent = `${$('#question').value.length}/4000`;
  $('#source-button').textContent = mode() === 'GENERAL' ? 'Kiến thức chung' : `${selectedDocuments().length} nguồn · ${activeCourse() || 'Chưa chọn môn'}`;
  $('#send').disabled = !state.config.hasToken || state.sending || state.loading || state.uncertain || !$('#question').value.trim() || mode() === 'MULTI_COURSE_SUMMARY';
  $('#question').disabled = state.sending;
}
async function loadSessions(append = false) {
  const account = state.account;
  const page = await api({ path: '/chat/sessions', query: { limit: 50, offset: append ? state.sessions.length : 0 } });
  if (account !== state.account) return;
  state.sessions = append ? [...state.sessions, ...page] : page;
  state.moreSessions = page.length === 50;
}
async function loadDocuments(course = state.courseId) {
  const account = state.account;
  if (!course) { state.documents = []; state.selected = []; return; }
  const documents = [];
  for (let offset = 0; ; offset += 100) {
    const page = await api({ path: '/documents', query: { course_id: course, limit: 100, offset } });
    if (account !== state.account) return;
    documents.push(...page); if (page.length < 100) break;
  }
  if (course !== state.courseId && course !== activeCourse()) return;
  state.documents = documents;
  state.selected = state.selected.filter(id => documents.some(d => d.id === id && d.index_status === 'INDEXED'));
}
async function loadGradeGoals(course = state.courseId) {
  if (!state.config.hasToken) return;
  const query = course ? { course_id: course, limit: 50, offset: 0 } : { limit: 50, offset: 0 };
  const goals = await api({ path: '/grade-goals', query });
  state.gradeGoals = goals;
  if (!goals.some(g => g.id === state.selectedGoalId)) state.selectedGoalId = goals[0]?.id || null;
}
async function loadQuizReviews(course = state.courseId) {
  if (!state.config.hasToken) return;
  const query = course ? { course_id: course, limit: 50, offset: 0 } : { limit: 50, offset: 0 };
  state.quizReviews = await api({ path: '/quiz-reviews', query });
}
async function loadAnalyses(course = state.courseId) {
  if (!state.config.hasToken) return;
  const query = course ? { course_id: course, limit: 50, offset: 0 } : { limit: 50, offset: 0 };
  state.learningAnalyses = await api({ path: '/learning-analyses', query });
}
async function toggleSingleConsent(category, purpose, courseId, granted) {
  if (!courseId) throw { message: 'Hãy nhập mã môn trước khi cập nhật quyền.' };
  await loadConsent();
  const body = consentUpdate(state.consents, purpose, courseId, granted, category, granted);
  if (body) await api({ path: '/consents', method: 'PUT', body });
  await loadConsent();
  render();
  inlineNotice('Đã cập nhật quyền dữ liệu.');
}
async function selectSession(id) {
  if (state.sending) { inlineNotice('Hãy chờ câu hỏi đang gửi hoàn tất trước khi chuyển hội thoại.'); return; }
  const found = state.sessions.find(s => s.id === id); if (!found) return;
  const epoch = ++state.epoch;
  state.session = found; state.mode = found.mode; state.messages = []; state.uncertain = false;
  if (found.course_id) { state.courseId = found.course_id; state.courseName = found.course_name || ''; }
  state.feature = 'chat'; state.loading = true; render();
  try {
    await message('SELECT_SESSION', { sessionId: id });
    const messages = await fetchHistory(api, id, () => state.epoch === epoch);
    if (messages === null) return;
    state.messages = messages;
    try { await loadDocuments(activeCourse()); } catch { /* Sources still show their saved snippets. */ }
  } catch (error) { if (state.epoch === epoch) { state.messages = []; errorHandler(error); } }
  finally { if (state.epoch === epoch) { state.loading = false; render(); } }
}
async function newChat(nextMode = state.mode) {
  if (state.sending) { inlineNotice('Hãy chờ câu hỏi đang gửi hoàn tất.'); return; }
  state.epoch++; state.session = null; state.messages = []; state.mode = nextMode; state.loading = false; state.uncertain = false; state.feature = 'chat';
  $('#question').value = ''; await message('SELECT_SESSION', { sessionId: null }); render(); $('#question').focus();
}
async function sendQuestion() {
  const text = $('#question').value;
  const selected = selectedDocuments().map(d => d.id);
  const validation = validateQuestion(text, mode(), selected);
  if (validation) { inlineNotice(validation, 'error'); return; }
  if (state.sending || state.uncertain) return;
  state.sending = true; inlineNotice('', 'error'); render();
  let target = state.session;
  try {
    if (!target) {
      target = await api({ path: '/chat/sessions', method: 'POST', body: mode() === 'GENERAL' ? { mode: 'GENERAL' } : { mode: 'COURSE_CONTEXT', course_id: state.courseId, ...(state.courseName ? { course_name: state.courseName } : {}) } });
      state.session = target; state.sessions.unshift(target); await message('SELECT_SESSION', { sessionId: target.id });
    }
    const targetId = target.id;
    await api({ path: `/chat/sessions/${targetId}/messages`, method: 'POST', body: messageBody(text, target.mode, selected) });
    $('#question').value = '';
    const epoch = state.epoch;
    const messages = await fetchHistory(api, targetId, () => state.epoch === epoch && state.session?.id === targetId);
    if (messages) state.messages = messages;
    announce('Đã nhận câu trả lời và lưu lịch sử.');
  } catch (error) {
    $('#question').value = text;
    if (error.uncertain || error.status === 409) state.uncertain = true;
    errorHandler(error);
  } finally { state.sending = false; render(); }
}
async function showHistory(append = false) {
  await loadSessions(append);
  dialog('Lịch sử hội thoại', state.sessions.map(s => `<button type="button" class="history-row" data-session="${e(s.id)}" aria-current="${state.session?.id === s.id}"><strong>${e(s.course_name || s.course_id || (s.mode === 'GENERAL' ? 'Hỏi đáp chung' : 'Tổng hợp tài liệu'))}</strong><small>${e(s.mode)} · ${e(formatTime(s.created_at))}</small></button>`).join('') + (!state.sessions.length ? '<p class="muted">Chưa có hội thoại. Gửi câu hỏi để bắt đầu.</p>' : '') + (state.moreSessions ? '<button type="button" data-action="more-history">Tải thêm hội thoại</button>' : ''));
}
async function loadConsent() { const account = state.account; const consents = await api({ path: '/consents' }); if (account === state.account) state.consents = consents; }
async function ensureDocumentConsent(courseId) {
  if (!state.config.hasToken || !courseId) return;
  await loadConsent();
  let updated = false;
  for (const purpose of Object.keys(purposes)) {
    if (hasConsent(purpose, 'COURSE_DOCUMENTS', courseId)) continue;
    const body = consentUpdate(state.consents, purpose, courseId, true, 'COURSE_DOCUMENTS', true);
    if (body) {
      await api({ path: '/consents', method: 'PUT', body });
      updated = true;
    }
  }
  if (updated) await loadConsent();
}
async function grantFromForm() {
  const allCourses = Boolean($('#consent-all-courses')?.checked);
  if (!allCourses && !state.courseId) throw { message: 'Nhập mã môn trước khi lưu quyền.' };
  const wanted = new Set([...document.querySelectorAll('#consent-form input[name="purpose"]:checked')].map(el => el.value));
  await loadConsent();
  state.messages = []; state.summary = null; state.epoch++; state.loading = false;
  const revoked = Object.keys(purposes).some(purpose => hasConsent(purpose) && !wanted.has(purpose));
  if (revoked) {
    await message('PORTAL_FORGET');
    suppressedAutoReadUrl = lastAutoReadUrl;
    lastAutoReadUrl = null;
    state.portal = null;
  }
  for (const purpose of Object.keys(purposes)) {
    const currentlyAll = state.consents.some(c => c.data_category === 'COURSE_DOCUMENTS' && c.purpose === purpose && c.is_granted && c.scope?.type === 'ALL_AUTHORIZED_COURSES');
    if (hasConsent(purpose) === wanted.has(purpose) && !(wanted.has(purpose) && allCourses && !currentlyAll)) continue;
    const body = consentUpdate(state.consents, purpose, state.courseId, wanted.has(purpose), 'COURSE_DOCUMENTS', allCourses);
    if (body) await api({ path: '/consents', method: 'PUT', body });
  }
  await loadConsent();
  render(); inlineNotice('Đã cập nhật quyền. Lịch sử sẽ kiểm tra lại quyền khi bạn mở lại.');
}
async function openChunk(documentId, chunkId) {
  dialog('Đoạn nguồn', '<p class="loading">Đang kiểm tra quyền và tải nguồn…</p>');
  const version = modalVersion, account = state.account, epoch = state.epoch;
  const current = () => $('#modal').open && version === modalVersion && account === state.account && epoch === state.epoch;
  try {
    const chunk = await api({ path: `/documents/${documentId}/chunks/${chunkId}` });
    if (!current()) return;
    $('#modal-title').textContent = chunk.document_title;
    $('#modal-body').innerHTML = `<p class="muted small">${e(chunk.location_label || 'Không có nhãn vị trí')}</p><div class="chunk-text">${e(chunk.content)}</div><p>${link(chunk.source_url)}</p>`;
  } catch (error) {
    if (!current()) return;
    if (error.status === 403) { state.messages = []; state.summary = null; render(); }
    $('#modal-body').innerHTML = `<p>${e(error.status === 403 ? 'Để xem toàn bộ đoạn nguồn, cần quyền KNOWLEDGE_SEARCH hoặc DOCUMENT_SUMMARY cho môn này và quyền nguồn hiện hành.' : displayError(error))}</p>`;
  }
}
async function refreshPortalBackendData(courseId, { silent = false, includeDocuments = true, includeGrades = false, includeQuizReviews = false } = {}) {
  if (!state.config.hasToken || !courseId) return;
  try {
    await loadConsent();
    if (includeDocuments) await loadDocuments(courseId);
    if (includeGrades) await loadGradeGoals(courseId);
    if (includeQuizReviews) await loadQuizReviews(courseId);
  } catch (error) {
    if (!silent) throw error;
  }
}
async function readPortal() {
  if (state.readingPortal) return;
  state.readingPortal = true;
  renderContextBar();
  inlineNotice('Đang tìm tài liệu trên trang Portal…');
  try {
    await autoReadPortal({ silent: false, switchFeature: true, force: true });
  } finally {
    state.readingPortal = false;
    renderContextBar();
  }
}
async function confirmRead({ switchFeature = true, silent = false } = {}) {
  if ($('#modal').open) $('#modal').close();
  const readSeq = ++autoReadSeq, account = state.account;
  const portal = await message('PORTAL_READ', { consent: true });
  if (account !== state.account || readSeq !== autoReadSeq) return null;
  suppressedAutoReadUrl = null;
  lastAutoReadUrl = portal.url;
  const previousCourse = state.courseId;
  state.portal = portal; state.courseId = portal.courseId; state.courseName = portal.courseName;
  if (previousCourse !== portal.courseId) { state.documents = []; state.selected = []; }
  if (switchFeature) state.feature = 'documents';
  // Local extraction is useful even when the configured backend is unavailable.
  // Render it before refreshing backend consent/documents, which can fail.
  renderAfterAutoRead(silent);
  if (!silent || switchFeature || state.feature === 'documents') {
    inlineNotice(`Đã đọc trang và tìm thấy ${portal.documents.length} liên kết tài liệu. ${state.config.hasToken ? 'Chọn file rồi bấm Đồng bộ để chatbot sử dụng.' : 'Kết nối backend rồi đồng bộ tài liệu để chatbot sử dụng.'}`);
  }
  const shouldLoadDocs = switchFeature || state.feature === 'documents' || state.feature === 'revision' || state.session?.mode !== 'COURSE_CONTEXT' || state.session.course_id === portal.courseId;
  await refreshPortalBackendData(portal.courseId, { silent, includeDocuments: shouldLoadDocs });
  if (account !== state.account || readSeq !== autoReadSeq) return null;
  renderAfterAutoRead(silent);
  return portal;
}
async function confirmSyncPage() {
  if (!state.portal?.sections?.length) return;
  dialog('Đồng bộ nội dung chữ trên trang', `<p><strong>${e(state.portal.pageTitle || state.portal.courseName)}</strong></p><p>Nội dung chữ đã đọc từ trang này sẽ được gửi tới backend để lập chỉ mục hỏi đáp/tóm tắt.</p><p class="small muted">Cần quyền Hỏi đáp theo tài liệu (KNOWLEDGE_QA) và quyền nguồn từ backend.</p><button type="button" class="primary spaced" data-action="confirm-sync-page">Cho phép gửi nội dung trang</button>`);
}
async function syncPortalPage() {
  if (!state.portal) return;
  if (!state.config.hasToken) throw { message: 'Kết nối backend trong Cài đặt trước khi đồng bộ.' };
  $('#modal').close(); state.busy = true; render(); inlineNotice('Đang đồng bộ nội dung trang lên backend…');
  try {
    await ensureDocumentConsent(state.portal.courseId);
    const result = await message('PORTAL_SYNC', { consent: true, courseId: state.portal.courseId, syncKind: 'PAGE_TEXT', purpose: 'KNOWLEDGE_QA' });
    await loadDocuments();
    if (result.index_status === 'INDEXED') state.selected = [...new Set([...state.selected, result.id])];
    inlineNotice(`Đồng bộ ${result.title}: ${result.index_status}.`);
  } catch (error) { inlineNotice(''); throw error; }
  finally { state.busy = false; render(); }
}
async function confirmSync(index) {
  const document = state.portal?.documents[index]; if (!document) return;
  dialog('Đồng bộ PDF đã chọn', `<p><strong>${e(document.title)}</strong></p><p>File này sẽ được gửi đến backend đã cấu hình để trích xuất chữ và lập chỉ mục.</p><p class="small muted">Bạn cần cấp quyền Hỏi đáp theo tài liệu trong màn hình Tài liệu trước. Quyền Portal vẫn được backend kiểm tra độc lập.</p><button type="button" class="primary spaced" data-confirm-sync="${index}">Cho phép gửi file này</button>`);
}
async function syncPortal(index) {
  if (!state.portal || !state.portal.documents[index]) return;
  if (!state.config.hasToken) throw { message: 'Kết nối backend trong Cài đặt trước khi đồng bộ.' };
  $('#modal').close();
  if (!await requestPortalFileAccess(globalThis.chrome)) {
    throw {message:'Cần quyền tải PDF từ s3.evgcloud.net, máy chủ lưu file của Portal. File chưa được gửi.'};
  }
  $('#modal').close(); state.busy = true; render(); inlineNotice('Đang tải PDF đã chọn và đồng bộ lên backend…');
  try {
    await ensureDocumentConsent(state.portal.courseId);
    const result = await message('PORTAL_SYNC', { consent: true, courseId: state.portal.courseId, document: { externalDocId: state.portal.documents[index].externalDocId }, purpose: 'KNOWLEDGE_QA' });
    await loadDocuments();
    if (result.index_status === 'INDEXED') state.selected = [...new Set([...state.selected, result.id])];
    inlineNotice(`Đồng bộ ${result.title}: ${result.index_status}.`);
  } catch (error) { inlineNotice(''); throw error; }
  finally { state.busy = false; render(); }
}
async function summarize() {
  const docs = selectedDocuments(); if (!docs.length) throw { message: 'Chọn ít nhất một tài liệu đã lập chỉ mục.' };
  const topic = $('#summary-topic').value.trim(), detail = $('#summary-detail').value;
  if (docs.length > 1 && !topic) throw { message: 'Nhập chủ đề khi tóm tắt nhiều tài liệu.' };
  const account = state.account;
  state.busy = true; render();
  try {
    const body = { detail_level: detail, course_id: activeCourse(), ...(docs.length === 1 ? { document_id: docs[0].id, ...(topic ? { topic } : {}) } : { document_ids: docs.map(d => d.id), topic }) };
    const result = await api({ path: '/documents/summarize', method: 'POST', body });
    if (account === state.account) state.summary = result;
  } finally { state.busy = false; render(); }
}
async function readPortalQuiz() {
  await confirmReadQuiz({ switchFeature: false, silent: false });
}
async function confirmReadQuiz({ switchFeature = false, silent = false } = {}) {
  if ($('#modal').open) $('#modal').close();
  const readSeq = ++autoReadSeq, account = state.account;
  const data = await message('PORTAL_READ_QUIZ', { consent: true });
  if (account !== state.account || readSeq !== autoReadSeq) return null;
  suppressedAutoReadUrl = null;
  lastAutoReadUrl = data.url || null;
  const previousCourse = state.courseId;
  state.courseId = data.courseId;
  if (previousCourse !== data.courseId) { state.courseName = ''; state.portal = null; state.documents = []; state.selected = []; }
  if (switchFeature) state.feature = 'quiz';
  state.quizDraft = {
    course_id: data.courseId,
    external_quiz_id: data.externalQuizId,
    quiz_title: data.quizTitle,
    data_source: 'PORTAL',
    is_complete_attempt: true,
    portal_official_score: '',
    portal_max_score: '',
    items: data.items.length ? data.items : [defaultQuizItem(1)],
  };
  await refreshPortalBackendData(data.courseId, { silent, includeDocuments: false, includeQuizReviews: switchFeature || state.feature === 'quiz' });
  if (account !== state.account || readSeq !== autoReadSeq) return null;
  renderAfterAutoRead(silent);
  if (!silent || switchFeature || state.feature === 'quiz') {
    inlineNotice(`Đã đọc ${data.items.length} câu hỏi từ trang Quiz Portal.`);
  }
  return data;
}
async function readPortalGrades() {
  await confirmReadGrades({ switchFeature: false, silent: false });
}
async function confirmReadGrades({ switchFeature = false, silent = false } = {}) {
  if ($('#modal').open) $('#modal').close();
  const readSeq = ++autoReadSeq, account = state.account;
  const data = await message('PORTAL_READ_GRADES', { consent: true });
  if (account !== state.account || readSeq !== autoReadSeq) return null;
  suppressedAutoReadUrl = null;
  lastAutoReadUrl = data.url || null;
  const previousCourse = state.courseId;
  state.courseId = data.courseId;
  if (previousCourse !== data.courseId) { state.courseName = ''; state.portal = null; state.documents = []; state.selected = []; }
  if (switchFeature) state.feature = 'grades';
  if (data.components.length) state.gradeComponents = data.components;
  await refreshPortalBackendData(data.courseId, { silent, includeDocuments: false, includeGrades: true });
  if (account !== state.account || readSeq !== autoReadSeq) return null;
  renderAfterAutoRead(silent);
  if (!silent || switchFeature || state.feature === 'grades') {
    inlineNotice(`Đã đọc ${data.components.length} cột điểm. Hãy điền/kiểm tra trọng số (%) trước khi tính.`);
  }
  return data;
}
async function autoReadPortal({ silent = true, switchFeature = false, force = false } = {}) {
  if (silent && (state.sending || state.busy || state.readingPortal || configuring)) return null;
  let detected = null;
  if (globalThis.chrome?.tabs?.query) {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    detected = detectPortalPage(tab?.url);
    if (!detected) {
      if (!silent) throw { message: 'Hãy mở trang môn học, quiz hoặc bảng điểm trên portal.uet.vnu.edu.vn.' };
      return null;
    }
    if (silent && !force && (detected.url === suppressedAutoReadUrl || detected.url === lastAutoReadUrl)) {
      return null;
    }
  } else if (silent) {
    return null;
  }
  try {
    if (detected?.kind === 'grades') return await confirmReadGrades({ switchFeature, silent });
    if (detected?.kind === 'quiz') return await confirmReadQuiz({ switchFeature, silent });
    return await confirmRead({ switchFeature, silent });
  } catch (error) {
    if (silent) return null;
    throw error;
  }
}
async function createGradeGoal() {
  if (!state.config.hasToken) throw { message: 'Hãy kết nối backend trước.' };
  const courseId = $('#grade-course-id').value.trim();
  state.courseId = courseId;
  const scopeType = $('#goal-scope').value;
  const body = {
    course_id: courseId,
    scope_type: scopeType,
    target_score: Number($('#goal-target').value),
    max_scale: Number($('#goal-scale').value),
    grading_rule: 'WEIGHTED_AVERAGE',
    data_source: $('#goal-source').value,
    ...(scopeType === 'QUIZ_AVERAGE' ? { quiz_group_id: $('#goal-quiz-group').value.trim() } : {}),
  };
  state.busy = true; render();
  try {
    const created = await api({ path: '/grade-goals', method: 'POST', body });
    await loadGradeGoals(courseId);
    state.selectedGoalId = created.id;
    inlineNotice('Đã lưu mục tiêu điểm.');
  } finally { state.busy = false; render(); }
}
async function updateGradeGoal() {
  const goalId = state.selectedGoalId || state.gradeGoals[0]?.id;
  if (!goalId) return;
  state.busy = true; render();
  try {
    const updated = await api({ path: `/grade-goals/${goalId}`, method: 'PATCH', body: { target_score: Number($('#goal-edit-target').value) } });
    state.gradeGoals = state.gradeGoals.map(g => g.id === updated.id ? updated : g);
    inlineNotice('Đã cập nhật mục tiêu điểm.');
  } finally { state.busy = false; render(); }
}
async function calculateGrade() {
  const goalId = state.selectedGoalId || state.gradeGoals[0]?.id;
  if (!goalId) throw { message: 'Hãy chọn hoặc tạo một mục tiêu trước.' };
  state.busy = true; render();
  try {
    state.gradeCalculation = await api({ path: `/grade-goals/${goalId}/calculate`, method: 'POST', body: buildCalculateBody(state.gradeComponents) });
  } finally { state.busy = false; render(); }
}
async function submitQuizReview() {
  if (!state.config.hasToken) throw { message: 'Hãy kết nối backend trước.' };
  state.courseId = $('#qr-course-id').value.trim();
  state.quizDraft.course_id = state.courseId;
  state.quizDraft.external_quiz_id = $('#qr-ext-id').value.trim();
  state.quizDraft.quiz_title = $('#qr-title').value.trim();
  state.quizDraft.data_source = $('#qr-source').value;
  state.quizDraft.is_complete_attempt = $('#qr-complete').checked;
  state.busy = true; render();
  try {
    const review = await api({ path: '/quiz-reviews', method: 'POST', body: buildQuizReviewBody(state.quizDraft, state.courseId) });
    state.quizReview = review;
    state.commentSuggestion = null;
    await loadQuizReviews(state.courseId);
    inlineNotice('Đã hoàn tất đánh giá tham khảo.');
  } finally { state.busy = false; render(); }
}
async function submitCommentSuggestion() {
  if (!state.quizReview) throw { message: 'Hãy chọn hoặc tạo một lượt đánh giá quiz trước.' };
  const rawNums = $('#cm-questions').value.trim();
  const questionNumbers = rawNums ? rawNums.split(',').map(s => Number(s.trim())).filter(n => Number.isInteger(n) && n >= 1) : null;
  const note = $('#cm-note').value.trim();
  const body = {
    purpose: $('#cm-purpose').value,
    tone: $('#cm-tone').value,
    ...(questionNumbers?.length ? { question_numbers: questionNumbers } : {}),
    ...(note ? { student_note: note } : {}),
  };
  state.busy = true; render();
  try {
    state.commentSuggestion = await api({ path: `/quiz-reviews/${state.quizReview.id}/comment-suggestions`, method: 'POST', body });
  } finally { state.busy = false; render(); }
}
async function submitAnalysis() {
  if (!state.config.hasToken) throw { message: 'Hãy kết nối backend trước.' };
  state.courseId = $('#an-course-id').value.trim();
  state.analysisDraft.course_id = state.courseId;
  state.analysisDraft.focus_topic = $('#an-focus').value.trim();
  state.busy = true; render();
  try {
    const docIds = selectedDocuments().map(d => d.id);
    const analysis = await api({ path: '/learning-analyses', method: 'POST', body: buildAnalysisBody(state.analysisDraft, state.courseId, docIds) });
    state.learningAnalysis = analysis;
    await loadAnalyses(state.courseId);
    inlineNotice('Đã hoàn tất phân tích & gợi ý ôn tập.');
  } finally { state.busy = false; render(); }
}
async function settingsSubmit() {
  if (configuring || state.sending || state.busy) throw { message: 'Hãy chờ tác vụ hiện tại hoàn tất trước khi đổi kết nối.' };
  configuring = true;
  try {
  const baseUrl = $('#base-url').value.trim(), token = $('#session-token').value.trim();
  const changed = baseUrl.replace(/\/$/, '') !== state.config.baseUrl || !!token;
  if (changed) resetAccountView();
  state.config = await message('CONFIGURE', { baseUrl, ...(token ? { token } : {}) });
  if (changed) await message('PORTAL_FORGET');
  state.config = await message('CONNECT');
  await loadSessions(); state.feature = 'chat'; render(); inlineNotice('Kết nối thành công. Hội thoại được lưu trên backend theo phiên ứng dụng này.');
  await autoReadPortal({ silent: true, force: true });
  } finally { configuring = false; }
}
function resetAccountView() {
  autoReadSeq++; lastAutoReadUrl = null; suppressedAutoReadUrl = null;
  state.epoch++; state.account++; state.loading = false; state.session = null; state.messages = []; state.documents = []; state.selected = []; state.consents = []; state.sessions = []; state.summary = null; state.portal = null; state.uncertain = false;
  state.gradeGoals = []; state.selectedGoalId = null; state.gradeCalculation = null; state.quizReviews = []; state.quizReview = null; state.commentSuggestion = null; state.learningAnalyses = []; state.learningAnalysis = null;
  if ($('#modal').open) $('#modal').close();
  render();
}
async function run(task) { inlineNotice('', 'error'); try { await task(); } catch (error) { errorHandler(error); } }
$('#feature').addEventListener('change', () => {
  state.feature = $('#feature').value;
  render();
  if (!state.config.hasToken) return;
  if (state.feature === 'documents') run(async () => { await loadConsent(); await loadDocuments(); render(); });
  else if (state.feature === 'grades') run(async () => { await loadConsent(); await loadGradeGoals(); render(); });
  else if (state.feature === 'quiz') run(async () => { await loadConsent(); await loadQuizReviews(); render(); });
  else if (state.feature === 'revision') run(async () => { await loadConsent(); await loadDocuments(); await loadAnalyses(); render(); });
});
$('#question').addEventListener('input', syncComposer);
$('#question').addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!$('#send').disabled) run(sendQuestion); } });
document.addEventListener('submit', event => {
  event.preventDefault();
  const tasks = {
    'chat-form': sendQuestion,
    'course-form': async () => {
      state.courseId = $('#course-id').value.trim();
      state.documents = []; state.selected = [];
      if (!state.portal || state.portal.courseId !== state.courseId || !state.portal.documents.length) {
        await autoReadPortal({ silent: true, force: true });
      }
      await loadConsent();
      await loadDocuments();
      render();
      inlineNotice(state.documents.length
        ? `Đã tải ${state.documents.length} tài liệu của môn ${state.courseId}.`
        : state.portal?.documents?.length
          ? `Chưa có tài liệu đã đồng bộ trên backend cho môn ${state.courseId}; tìm thấy ${state.portal.documents.length} liên kết PDF từ Portal.`
          : `Chưa có tài liệu nào trên backend cho môn ${state.courseId}.`);
    },
    'consent-form': grantFromForm,
    'summary-form': summarize,
    'settings-form': settingsSubmit,
    'grade-course-form': async () => { state.courseId = $('#grade-course-id').value.trim(); await loadConsent(); await loadGradeGoals(state.courseId); render(); },
    'grade-goal-form': createGradeGoal,
    'grade-update-form': updateGradeGoal,
    'grade-calc-form': calculateGrade,
    'quiz-review-form': submitQuizReview,
    'comment-suggest-form': submitCommentSuggestion,
    'analysis-form': submitAnalysis,
  };
  if (tasks[event.target.id]) run(tasks[event.target.id]);
});
document.addEventListener('input', event => {
  const el = event.target;
  if (el.dataset.gcField) {
    const comp = state.gradeComponents[Number(el.dataset.gcIdx)];
    if (comp) comp[el.dataset.gcField] = el.type === 'checkbox' ? el.checked : el.value;
  } else if (el.dataset.qiField) {
    const item = state.quizDraft.items[Number(el.dataset.qiIdx)];
    if (item) item[el.dataset.qiField] = el.value;
  } else if (el.dataset.evField) {
    const ev = state.analysisDraft.evidence[Number(el.dataset.evIdx)];
    if (ev) ev[el.dataset.evField] = el.value;
  } else if (el.id === 'qr-course-id') { state.quizDraft.course_id = el.value; }
  else if (el.id === 'qr-ext-id') { state.quizDraft.external_quiz_id = el.value; }
  else if (el.id === 'qr-title') { state.quizDraft.quiz_title = el.value; }
  else if (el.id === 'an-course-id') { state.analysisDraft.course_id = el.value; }
  else if (el.id === 'an-focus') { state.analysisDraft.focus_topic = el.value; }
});
document.addEventListener('change', event => {
  const el = event.target;
  const id = el.dataset.selectDocument;
  if (id) { state.selected = el.checked ? [...new Set([...state.selected, id])] : state.selected.filter(value => value !== id); syncComposer(); return; }
  if (el.dataset.gcField === 'is_completed') {
    const comp = state.gradeComponents[Number(el.dataset.gcIdx)];
    if (comp) { comp.is_completed = el.checked; if (!el.checked) comp.earned_score = ''; render(); }
    return;
  }
  if (el.id === 'qr-source') { state.quizDraft.data_source = el.value; return; }
  if (el.id === 'qr-complete') { state.quizDraft.is_complete_attempt = el.checked; return; }
  if (el.id === 'an-use-stored') { state.analysisDraft.useStoredOnly = el.checked; render(); return; }
  if (el.id === 'grade-portal-consent') { run(() => toggleSingleConsent('GRADE_BOOK', 'GRADE_PLANNING', $('#grade-course-id')?.value.trim() || state.courseId, el.checked)); return; }
  if (el.id === 'quiz-portal-consent') { run(() => toggleSingleConsent('QUIZ_SUBMISSIONS', 'QUIZ_REVIEW', $('#qr-course-id')?.value.trim() || state.courseId, el.checked)); return; }
  if (el.id === 'comment-portal-consent') { run(() => toggleSingleConsent('QUIZ_SUBMISSIONS', 'COMMENT_SUGGESTION', $('#qr-course-id')?.value.trim() || state.courseId, el.checked)); return; }
  if (el.id === 'analysis-quiz-consent') { run(() => toggleSingleConsent('QUIZ_SUBMISSIONS', 'LEARNING_ANALYSIS', $('#an-course-id')?.value.trim() || state.courseId, el.checked)); return; }
  if (el.id === 'analysis-doc-consent') { run(() => toggleSingleConsent('COURSE_DOCUMENTS', 'LEARNING_ANALYSIS', $('#an-course-id')?.value.trim() || state.courseId, el.checked)); return; }
});
document.addEventListener('click', event => {
  const el = event.target.closest('button'); if (!el || el.disabled) return;
  run(async () => {
    if (el.dataset.mode) { await newChat(el.dataset.mode); return; }
    if (el.dataset.session) { $('#modal').close(); await selectSession(el.dataset.session); return; }
    if (el.dataset.chunk) { await openChunk(el.dataset.document, el.dataset.chunk); return; }
    if (el.hasAttribute('data-copy')) { await navigator.clipboard.writeText(state.messages[Number(el.dataset.copy)].content); announce('Đã sao chép.'); return; }
    if (el.hasAttribute('data-sync')) { await confirmSync(Number(el.dataset.sync)); return; }
    if (el.hasAttribute('data-confirm-sync')) { await syncPortal(Number(el.dataset.confirmSync)); return; }
    if (el.dataset.selectGoal) { state.selectedGoalId = el.dataset.selectGoal; state.gradeCalculation = null; render(); return; }
    if (el.hasAttribute('data-remove-grade-comp')) { if (state.gradeComponents.length > 1) { state.gradeComponents.splice(Number(el.dataset.removeGradeComp), 1); render(); } return; }
    if (el.hasAttribute('data-remove-quiz-item')) { if (state.quizDraft.items.length > 1) { state.quizDraft.items.splice(Number(el.dataset.removeQuizItem), 1); render(); } return; }
    if (el.hasAttribute('data-remove-evidence')) { if (state.analysisDraft.evidence.length > 1) { state.analysisDraft.evidence.splice(Number(el.dataset.removeEvidence), 1); render(); } return; }
    if (el.dataset.openQuizReview) { state.quizReview = await api({ path: `/quiz-reviews/${el.dataset.openQuizReview}` }); state.commentSuggestion = null; render(); return; }
    if (el.dataset.openAnalysis) { state.learningAnalysis = await api({ path: `/learning-analyses/${el.dataset.openAnalysis}` }); render(); return; }
    switch (el.dataset.action) {
      case 'close': $('#modal').close(); break;
      case 'new': await newChat(); break;
      case 'history': await showHistory(); break;
      case 'more-history': await showHistory(true); break;
      case 'reload': if (state.session) await selectSession(state.session.id); break;
      case 'documents': state.feature = 'documents'; if (state.config.hasToken) { await loadConsent(); await loadDocuments(); } render(); break;
      case 'chat': state.feature = 'chat'; render(); break;
      case 'settings': state.feature = 'settings'; render(); break;
      case 'summary': state.feature = 'summary'; render(); break;
      case 'ask-documents': await newChat('COURSE_CONTEXT'); break;
      case 'read': await readPortal(); break;
      case 'confirm-read': await confirmRead(); break;
      case 'sync-page': await confirmSyncPage(); break;
      case 'confirm-sync-page': await syncPortalPage(); break;
      case 'read-portal-quiz': await readPortalQuiz(); break;
      case 'confirm-read-quiz': await confirmReadQuiz(); break;
      case 'read-portal-grades': await readPortalGrades(); break;
      case 'confirm-read-grades': await confirmReadGrades(); break;
      case 'add-grade-comp': state.gradeComponents.push(defaultGradeComponent()); render(); break;
      case 'add-quiz-item': state.quizDraft.items.push(defaultQuizItem(state.quizDraft.items.length + 1)); render(); break;
      case 'add-evidence': state.analysisDraft.evidence.push(defaultEvidenceItem(state.analysisDraft.evidence.length + 1)); render(); break;
      case 'load-quiz-reviews': await loadQuizReviews($('#qr-course-id')?.value.trim() || state.courseId); render(); break;
      case 'load-analyses': await loadAnalyses($('#an-course-id')?.value.trim() || state.courseId); render(); break;
      case 'copy-comment': if (state.commentSuggestion) { await navigator.clipboard.writeText($('#cm-output')?.value || state.commentSuggestion.suggested_content); inlineNotice('Đã sao chép comment.'); } break;
      case 'forget': await message('PORTAL_FORGET'); suppressedAutoReadUrl = lastAutoReadUrl; lastAutoReadUrl = null; state.portal = null; render(); inlineNotice('Đã quên dữ liệu trang và dừng đọc. Quyền trên backend được quản lý riêng trong Tài liệu.'); break;
      case 'reset-identity': if (state.sending || state.busy || configuring) throw { message: 'Hãy chờ tác vụ hiện tại hoàn tất trước khi đổi phiên.' }; if (confirm('Tạo phiên ứng dụng mới? Lịch sử cũ vẫn thuộc token cũ và sẽ không hiện trong phiên mới.')) { resetAccountView(); state.config = await message('CONFIGURE', { baseUrl: state.config.baseUrl, token: '' }); await message('PORTAL_FORGET'); state.config = await message('CONNECT'); state.feature = 'chat'; render(); await autoReadPortal({ silent: true, force: true }); } break;
      case 'open-summary': await loadSessions(); await selectSession(state.summary.session_id); break;
    }
  });
});
$('#modal').addEventListener('close', () => { modalVersion++; if (lastFocus?.isConnected) lastFocus.focus(); });
function bindPortalTabListeners() {
  const tabs = globalThis.chrome?.tabs;
  if (!tabs) return;
  tabs.onActivated?.addListener(() => {
    autoReadPortal({ silent: true }).catch(() => {});
  });
  tabs.onUpdated?.addListener((_tabId, changeInfo, tab) => {
    if (tab?.active && (changeInfo.status === 'complete' || changeInfo.url)) {
      autoReadPortal({ silent: true }).catch(() => {});
    }
  });
}
async function initialize() {
  render();
  try {
    state.config = await message('GET_STATE');
    if (!state.config.hasToken) {
      state.feature = 'settings';
      render();
      await autoReadPortal({ silent: true });
      return;
    }
    await loadSessions();
    if (state.config.selectedSessionId) {
      let saved = state.sessions.find(s => s.id === state.config.selectedSessionId);
      while (!saved && state.moreSessions) { await loadSessions(true); saved = state.sessions.find(s => s.id === state.config.selectedSessionId); }
      if (saved) await selectSession(saved.id); else { await message('SELECT_SESSION', { sessionId: null }); inlineNotice('Hội thoại trước không còn trong danh sách phiên này.'); }
    }
    render();
    await autoReadPortal({ silent: true });
  } catch (error) { state.feature = 'settings'; render(); errorHandler(error); }
}
bindPortalTabListeners();
initialize();
