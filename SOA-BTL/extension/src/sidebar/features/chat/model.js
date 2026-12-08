/** Pure chat helpers shared by the sidebar and its tests. */
export const PAGE_SIZE = 100;
export function escapeHtml(value = '') {
  return String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
}
export function safeSourceUrl(value) {
  try {
    const url = new URL(value);
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return null;
    url.search = ''; url.hash = '';
    return url.href;
  } catch { return null; }
}
export function validateQuestion(content, mode, documents) {
  if (!content.trim()) return 'Hãy nhập câu hỏi.';
  if (content.trim().length > 4000) return 'Câu hỏi tối đa 4.000 ký tự.';
  if (mode === 'MULTI_COURSE_SUMMARY') return 'Phiên này chỉ dành cho tóm tắt. Hãy tạo hội thoại mới để hỏi đáp.';
  if (mode === 'COURSE_CONTEXT' && !documents.length) return 'Chọn ít nhất một tài liệu đã lập chỉ mục thuộc môn của hội thoại.';
  return null;
}
export function messageBody(content, mode, documents) {
  return mode === 'COURSE_CONTEXT' ? { content: content.trim(), document_ids: [...new Set(documents)] } : { content: content.trim() };
}
export function consentUpdate(consents, purpose, courseId, granted, category = 'COURSE_DOCUMENTS', allCourses = false) {
  const current = consents.find(c => c.data_category === category && c.purpose === purpose);
  const all = current?.is_granted && current.scope?.type === 'ALL_AUTHORIZED_COURSES';
  if (granted && all) return null;
  if (granted && allCourses) {
    return { data_category: category, purpose, is_granted: true, scope: { type: 'ALL_AUTHORIZED_COURSES' } };
  }
  const courses = current?.is_granted && current.scope?.type === 'SELECTED_COURSES' ? current.scope.course_ids ?? [] : [];
  const ids = granted ? [...new Set([...courses, courseId])] : courses.filter(id => id !== courseId);
  // Revoking an ALL scope revokes that purpose entirely; the UI explains this explicitly.
  return { data_category: category, purpose, is_granted: granted || (!all && ids.length > 0), scope: { type: 'SELECTED_COURSES', course_ids: ids.length ? ids : [courseId] } };
}
export async function fetchHistory(request, sessionId, isCurrent = () => true) {
  const messages = [];
  for (let offset = 0; ; offset += PAGE_SIZE) {
    const page = await request({ path: `/chat/sessions/${sessionId}/messages`, query: { limit: PAGE_SIZE, offset } });
    if (!isCurrent()) return null;
    if (!Array.isArray(page)) throw new Error('Phản hồi lịch sử không hợp lệ.');
    messages.push(...page);
    if (page.length < PAGE_SIZE) return messages;
  }
}
export function displayError(error) {
  if (error.error_code?.startsWith('PORTAL_')) return error.message || 'Chưa đọc được tài liệu Portal. Hãy tải lại trang môn học rồi bấm Đọc trang.';
  if (error.status === 401) return 'Phiên ứng dụng đã hết hạn hoặc không hợp lệ. Mở Cài đặt để nhập token hợp lệ hoặc tạo phiên mới.';
  if (error.status === 403) return 'Bạn không còn quyền xem nguồn hoặc chưa cấp consent đúng mục đích. Nội dung hội thoại đã được ẩn; kiểm tra quyền trong Tài liệu.';
  if (error.error_code === 'SERVICE_UNAVAILABLE') return `${error.message || 'Dịch vụ chưa sẵn sàng.'} Nếu dùng Portal thật, cần cấu hình bộ xác minh PORTAL_ACCESS trên backend.`;
  if (error.status === 409) return 'Lịch sử hoặc tài liệu vừa thay đổi. Tải lại hội thoại trước khi gửi lại.';
  if (error.uncertain) return `${error.message ? error.message + ' ' : ''}Chưa xác định yêu cầu đã được lưu hay chưa. Hãy tải lại lịch sử và kiểm tra trước khi tự gửi lại; hệ thống không tự gửi lại câu hỏi.`;
  return error.message || 'Không thực hiện được yêu cầu. Hãy thử kiểm tra kết nối backend.';
}
