import { test } from 'node:test';
import assert from 'node:assert/strict';
import { escapeHtml, safeSourceUrl, validateQuestion, messageBody, consentUpdate, fetchHistory, displayError } from '../../src/sidebar/features/chat/model.js';

test('untrusted text and attributes stay inert', () => {
  assert.equal(escapeHtml('<img src=x onerror="bad()">'), '&lt;img src=x onerror=&quot;bad()&quot;&gt;');
  assert.equal(escapeHtml("'&"), '&#39;&amp;');
});
test('source links reject active content and credentials and remove query secrets', () => {
  assert.equal(safeSourceUrl('javascript:alert(1)'), null);
  assert.equal(safeSourceUrl('https://user:pass@portal.uet.vnu.edu.vn/files/1'), null);
  assert.equal(safeSourceUrl('https://portal.uet.vnu.edu.vn/files/1?token=secret#x'), 'https://portal.uet.vnu.edu.vn/files/1');
});
test('GENERAL never transmits document IDs and course mode requires documents', () => {
  assert.deepEqual(messageBody(' hi ', 'GENERAL', ['a']), { content: 'hi' });
  assert.deepEqual(messageBody(' hi ', 'COURSE_CONTEXT', ['a', 'a']), { content: 'hi', document_ids: ['a'] });
  assert.match(validateQuestion('question', 'COURSE_CONTEXT', []), /tài liệu/);
  assert.match(validateQuestion('x'.repeat(4001), 'GENERAL', []), /4.000/);
  assert.ok(validateQuestion('x', 'MULTI_COURSE_SUMMARY', []));
});
test('granting a selected course preserves existing consent scope', () => {
  const consents = [{ data_category: 'COURSE_DOCUMENTS', purpose: 'KNOWLEDGE_QA', is_granted: true, scope: { type: 'SELECTED_COURSES', course_ids: ['A'] } }];
  assert.deepEqual(consentUpdate(consents, 'KNOWLEDGE_QA', 'B', true).scope.course_ids, ['A', 'B']);
  assert.equal(consentUpdate(consents, 'KNOWLEDGE_QA', 'A', false).is_granted, false);
});
test('revoking one course preserves other selected courses; ALL revocation is explicit', () => {
  const base = { data_category: 'COURSE_DOCUMENTS', purpose: 'KNOWLEDGE_QA', is_granted: true };
  const selected = [{ ...base, scope: { type: 'SELECTED_COURSES', course_ids: ['A', 'B'] } }];
  assert.deepEqual(consentUpdate(selected, 'KNOWLEDGE_QA', 'A', false).scope.course_ids, ['B']);
  const all = [{ ...base, scope: { type: 'ALL_AUTHORIZED_COURSES', course_ids: [] } }];
  assert.equal(consentUpdate(all, 'KNOWLEDGE_QA', 'A', true), null);
  assert.equal(consentUpdate(all, 'KNOWLEDGE_QA', 'A', false).is_granted, false);
  assert.deepEqual(consentUpdate(selected, 'KNOWLEDGE_QA', 'A', true, 'COURSE_DOCUMENTS', true), {
    data_category: 'COURSE_DOCUMENTS',
    purpose: 'KNOWLEDGE_QA',
    is_granted: true,
    scope: { type: 'ALL_AUTHORIZED_COURSES' },
  });
});
test('history follows backend oldest-first pagination without losing or duplicating messages', async () => {
  const calls = [], source = Array.from({ length: 201 }, (_, i) => ({ id: i }));
  const result = await fetchHistory(async request => { calls.push(request.query.offset); return source.slice(request.query.offset, request.query.offset + request.query.limit); }, 'id');
  assert.deepEqual(calls, [0, 100, 200]); assert.deepEqual(result, source);
});
test('stale or forbidden history never returns a partial restricted transcript', async () => {
  assert.equal(await fetchHistory(async () => [{ id: 1 }], 'id', () => false), null);
  let calls = 0;
  await assert.rejects(fetchHistory(async () => { if (calls++) throw Object.assign(new Error('denied'), { status: 403 }); return Array(100).fill({}); }, 'id'), /denied/);
});
test('mutation uncertainty warns against automatic duplicate submission', () => {
  assert.match(displayError({ uncertain: true }), /không tự gửi lại/);
  assert.match(displayError({ status: 401 }), /hết hạn/);
  assert.match(displayError({ status: 403 }), /đã được ẩn/);
});
test('Portal login errors and backend transport failures retain their actual cause', () => {
  assert.equal(displayError({ status: 401, error_code: 'PORTAL_LOGIN_REQUIRED', message: 'Hãy đăng nhập lại Portal.' }), 'Hãy đăng nhập lại Portal.');
  assert.equal(displayError({ status: 403, error_code: 'PORTAL_API_DENIED', message: 'Portal từ chối danh sách file.' }), 'Portal từ chối danh sách file.');
  const error = displayError({ uncertain: true, error_code: 'API_RESPONSE_INVALID', message: 'Backend trả phản hồi không đúng JSON.' });
  assert.match(error, /không đúng JSON/);
  assert.match(error, /không tự gửi lại/);
});
