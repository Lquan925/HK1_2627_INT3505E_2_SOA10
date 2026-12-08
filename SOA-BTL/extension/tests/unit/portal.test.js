import test from 'node:test';
import assert from 'node:assert/strict';
import { coursePage, quizPage, gradePage, detectPortalPage, portalFile, MAX_PDF_BYTES } from '../../src/content/portal-policy.js';
import { handlePortalMessage } from '../../src/background/portal.js';
import { extractPortalPage, resolvePortalModuleFiles, extractPortalQuiz, extractPortalGrades, fetchPortalPdf, abortPortalPdfRequests } from '../../src/content/portal-extractor.js';

const origin = 'https://portal.uet.vnu.edu.vn';
const makeRead = () => ({ courseId: '7040', courseName: 'SOA', pageTitle: 'SOA', sections: [{ content: 'Bài giảng', heading: 'SOA', location_label: 'Trang môn' }], documents: [{ externalDocId: '123', title: 'Bài 3.pdf', url: `${origin}/courses/7040/files/123?verifier=secret` }], isPartialContent: false });
function mockChrome() {
  const storage = {};
  const instance = {
    tab: { id: 4, url: `${origin}/courses/7040` }, calls: [], injection: makeRead(),
    tabs: { query: async () => [instance.tab] },
    storage: { session: {
      get: async key => structuredClone({ [key]: storage[key] }),
      set: async values => Object.assign(storage, structuredClone(values)),
      remove: async key => { delete storage[key]; },
    } },
    scripting: { executeScript: async request => { instance.calls.push(request); return [{ result: structuredClone(instance.injection) }]; } },
  };
  return instance;
}
const read = chromeApi => handlePortalMessage({ type: 'PORTAL_READ', consent: true }, { chromeApi });
const syncRequest = { type: 'PORTAL_SYNC', consent: true, courseId: '7040', document: { externalDocId: '123', url: 'https://evil.example/stolen.pdf' }, purpose: 'KNOWLEDGE_QA' };

test('Portal URL policy rejects credentials, alternate hosts and non-content course pages', () => {
  assert.equal(coursePage(`${origin}/courses/7040?token=secret`).url, `${origin}/courses/7040`);
  assert.equal(coursePage(`${origin}/courses/7040/modules/25`).courseId, '7040');
  for (const raw of ['http://portal.uet.vnu.edu.vn/courses/7040', 'https://portal.uet.vnu.edu.vn.evil.test/courses/7040', 'https://user:password@portal.uet.vnu.edu.vn/courses/7040', `${origin}/courses/7040/grades`, `${origin}/courses/7040/quizzes/1`, `${origin}/login`]) assert.equal(coursePage(raw), null, raw);
});

test('File policy canonicalizes preview/download links and strips signed queries', () => {
  const expected = { externalDocId: '123', url: `${origin}/courses/7040/files/123`, downloadUrl: `${origin}/courses/7040/files/123/download` };
  assert.deepEqual(portalFile('/files/123/download?verifier=secret', '7040'), expected);
  assert.deepEqual(portalFile('/courses/7040/files/123/preview#page=5', '7040'), expected);
  assert.equal(portalFile('/courses/999/files/123', '7040'), null);
  assert.equal(portalFile('https://files.evil.test/files/123', '7040'), null);
  assert.equal(portalFile('javascript:alert(1)', '7040'), null);
  assert.equal(MAX_PDF_BYTES, 8388608);
});

test('No script injection or tab access happens before explicit local consent', async () => {
  const chromeApi = mockChrome(); let queried = false;
  chromeApi.tabs.query = async () => { queried = true; return [chromeApi.tab]; };
  await assert.rejects(handlePortalMessage({ type: 'PORTAL_READ' }, { chromeApi }), { error_code: 'PORTAL_CONSENT_REQUIRED', status: 403 });
  assert.equal(queried, false); assert.equal(chromeApi.calls.length, 0);
});

test('Read returns sanitized discovered documents and only top-frame extraction', async () => {
  const chromeApi = mockChrome();
  chromeApi.injection.documents.push({ externalDocId: '999', title: 'other', url: `${origin}/courses/999/files/999` });
  const data = await read(chromeApi);
  assert.equal(data.courseId, '7040'); assert.equal(data.documents.length, 1);
  assert.equal(data.documents[0].url.includes('secret'), false);
  assert.deepEqual(chromeApi.calls[0].target, { tabId: 4 });
  assert.equal(chromeApi.calls[0].func, extractPortalPage);
});

test('Sync requires prior read, recognized purpose and a discovered file ID', async () => {
  const chromeApi = mockChrome();
  await assert.rejects(handlePortalMessage(syncRequest, { chromeApi }), { error_code: 'PORTAL_READ_REQUIRED' });
  await read(chromeApi);
  await assert.rejects(handlePortalMessage({ ...syncRequest, purpose: 'OTHER' }, { chromeApi }), { error_code: 'PORTAL_SCOPE_INVALID' });
  await assert.rejects(handlePortalMessage({ ...syncRequest, document: { externalDocId: '456' } }, { chromeApi }), { error_code: 'PORTAL_SOURCE_NOT_SELECTED' });
});

test('Sync ignores UI-supplied URLs and sends bounded PDF multipart using trusted cached identity', async () => {
  const chromeApi = mockChrome(); await read(chromeApi);
  chromeApi.injection = { base64: btoa('%PDF-1.7 sample'), size: 15 };
  let request;
  const result = await handlePortalMessage(syncRequest, { chromeApi, apiRequest: async value => { request = value; return { id: 'backend-id', index_status: 'INDEXED' }; } });
  assert.equal(chromeApi.calls.at(-1).func, fetchPortalPdf);
  assert.equal(chromeApi.calls.at(-1).args[0].url, `${origin}/courses/7040/files/123/download`);
  assert.equal(request.path, '/documents/sync'); assert.equal(request.body instanceof FormData, true);
  assert.equal(request.body.get('course_id'), '7040'); assert.equal(request.body.get('external_doc_id'), '123');
  assert.equal(request.body.get('source_url'), `${origin}/courses/7040/files/123`);
  assert.equal(request.body.get('file').name, 'portal-123.pdf');
  assert.equal(result.id, 'backend-id');
});

test('Switching active tab after file fetch prevents backend upload', async () => {
  const chromeApi = mockChrome(); await read(chromeApi);
  let uploaded = false;
  chromeApi.scripting.executeScript = async () => { chromeApi.tab = { id: 8, url: `${origin}/courses/7040` }; return [{ result: { base64: btoa('%PDF-1.7 sample'), size: 15 } }]; };
  await assert.rejects(handlePortalMessage(syncRequest, { chromeApi, apiRequest: () => { uploaded = true; } }), { error_code: 'PORTAL_ACCESS_REVOKED' });
  assert.equal(uploaded, false);
});

test('Separate PDF reads use distinct abort-controller IDs while retaining one authorized cache', async () => {
  const chromeApi = mockChrome(); await read(chromeApi);
  chromeApi.injection = { base64: btoa('%PDF-1.7 sample'), size: 15 };
  const context = { chromeApi, apiRequest: async () => ({ id: 'backend-id' }) };
  await Promise.all([handlePortalMessage(syncRequest, context), handlePortalMessage(syncRequest, context)]);
  const ids = chromeApi.calls.filter(call => call.func === fetchPortalPdf).map(call => call.args[0].requestId);
  assert.equal(ids.length, 2); assert.notEqual(ids[0], ids[1]);
});

test('Expired cached page authorization cannot be reused for upload', async () => {
  const chromeApi = mockChrome(); await read(chromeApi);
  const { uetPortalRead } = await chromeApi.storage.session.get('uetPortalRead');
  uetPortalRead.readAt = Date.now() - 16 * 60 * 1000;
  await chromeApi.storage.session.set({ uetPortalRead });
  await assert.rejects(handlePortalMessage(syncRequest, { chromeApi }), { error_code: 'PORTAL_READ_REQUIRED' });
  assert.equal(chromeApi.calls.length, 1);
});

test('Forget removes cached grant and aborts page fetch without reading credentials', async () => {
  const chromeApi = mockChrome(); await read(chromeApi);
  assert.deepEqual(await handlePortalMessage({ type: 'PORTAL_FORGET' }, { chromeApi }), { forgotten: true });
  assert.equal(chromeApi.calls.at(-1).func, abortPortalPdfRequests);
  await assert.rejects(handlePortalMessage(syncRequest, { chromeApi }), { error_code: 'PORTAL_READ_REQUIRED' });
});

test('Revocation during file reading prevents backend upload', async () => {
  const chromeApi = mockChrome(); await read(chromeApi);
  let uploaded = false;
  chromeApi.scripting.executeScript = async request => {
    if (request.func === fetchPortalPdf) await handlePortalMessage({ type: 'PORTAL_FORGET' }, { chromeApi });
    return [{ result: { base64: btoa('%PDF-1.7 sample'), size: 15 } }];
  };
  await assert.rejects(handlePortalMessage(syncRequest, { chromeApi, apiRequest: () => { uploaded = true; } }), { error_code: 'PORTAL_ACCESS_REVOKED' });
  assert.equal(uploaded, false);
});

test('Injected PDF reader rejects wrong MIME, over-limit streaming and external redirects', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });
  const args = { url: `${origin}/courses/7040/files/123/download`, expectedCourseId: '7040', maximumBytes: 20, requestId: 'test' };
  globalThis.fetch = async (_url, options) => { assert.equal(options.credentials, 'same-origin'); assert.equal(options.mode, 'same-origin'); assert.equal(options.redirect, 'follow'); return new Response('<html>login</html>', { headers: { 'content-type': 'text/html' } }); };
  assert.equal((await fetchPortalPdf(args)).error_code, 'PORTAL_NOT_PDF');
  globalThis.fetch = async () => new Response('%PDF-' + 'x'.repeat(30), { headers: { 'content-type': 'application/pdf' } });
  assert.equal((await fetchPortalPdf(args)).error_code, 'DOCUMENT_TOO_LARGE');
  globalThis.fetch = async () => { throw new TypeError('redirect'); };
  assert.equal((await fetchPortalPdf(args)).error_code, 'PORTAL_DOWNLOAD_BLOCKED');
  let fetched = false; globalThis.fetch = async () => { fetched = true; };
  assert.equal((await fetchPortalPdf({ ...args, url: 'https://evil.test/file.pdf' })).error_code, 'PORTAL_FILE_INVALID');
  assert.equal(fetched, false);
});

test('Quiz and grade page policies and PAGE_TEXT sync work with explicit consent', async () => {
  assert.equal(quizPage(`${origin}/courses/7040/quizzes/55/history`).quizId, '55');
  assert.equal(quizPage(`${origin}/courses/7040/grades`), null);
  assert.equal(gradePage(`${origin}/courses/7040/grades`).courseId, '7040');
  assert.equal(gradePage(`${origin}/courses/7040/quizzes/55`), null);

  const chromeApi = mockChrome();
  await read(chromeApi);
  let sent;
  const result = await handlePortalMessage(
    { type: 'PORTAL_SYNC', consent: true, courseId: '7040', syncKind: 'PAGE_TEXT', purpose: 'KNOWLEDGE_QA' },
    { chromeApi, apiRequest: async req => { sent = req; return { id: 'doc-page-1', index_status: 'INDEXED' }; } },
  );
  assert.equal(result.id, 'doc-page-1');
  assert.equal(sent.path, '/documents/sync');
  assert.equal(sent.body.course_id, '7040');
  assert.equal(sent.body.sections[0].text, 'Bài giảng');

  chromeApi.tab = { id: 4, url: `${origin}/courses/7040/quizzes/55` };
  chromeApi.injection = { courseId: '7040', externalQuizId: '55', quizTitle: 'Quiz 1', items: [] };
  const quizResult = await handlePortalMessage({ type: 'PORTAL_READ_QUIZ', consent: true }, { chromeApi });
  assert.equal(quizResult.externalQuizId, '55');
  assert.equal(chromeApi.calls.at(-1).func, extractPortalQuiz);

  chromeApi.tab = { id: 4, url: `${origin}/courses/7040/grades` };
  chromeApi.injection = { courseId: '7040', components: [{ name: 'Quiz 1', weight_percent: 0, max_score: 10, earned_score: 8, is_completed: true, data_source: 'PORTAL' }] };
  const gradeResult = await handlePortalMessage({ type: 'PORTAL_READ_GRADES', consent: true }, { chromeApi });
  assert.equal(gradeResult.components.length, 1);
  assert.equal(chromeApi.calls.at(-1).func, extractPortalGrades);
});

test('detectPortalPage identifies course, quiz and grade Portal URLs automatically', () => {
  assert.deepEqual(detectPortalPage(`${origin}/courses/7040/modules/12`), { kind: 'course', courseId: '7040', url: `${origin}/courses/7040/modules/12` });
  assert.deepEqual(detectPortalPage(`${origin}/courses/7040/quizzes/55`), { kind: 'quiz', courseId: '7040', quizId: '55', url: `${origin}/courses/7040/quizzes/55` });
  assert.deepEqual(detectPortalPage(`${origin}/courses/7040/grades`), { kind: 'grades', courseId: '7040', url: `${origin}/courses/7040/grades` });
  assert.equal(detectPortalPage('https://example.com/courses/7040'), null);
  assert.equal(detectPortalPage(`${origin}/login`), null);
  assert.equal(coursePage(`${origin}/courses/7040/modules/items/55`).courseId, '7040');
  assert.equal(coursePage(`${origin}/courses/7040/files`).courseId, '7040');
  assert.equal(coursePage(`${origin}/courses/7040/files/folder/Lectures`).courseId, '7040');
  assert.deepEqual(coursePage(`${origin}/courses/7040/files/123?verifier=secret`), { courseId: '7040', fileId: '123', url: `${origin}/courses/7040/files/123` });
  assert.deepEqual(coursePage(`${origin}/courses/7040/files?preview=123&verifier=secret`), { courseId: '7040', fileId: '123', url: `${origin}/courses/7040/files?preview=123` });
  assert.equal(coursePage(`${origin}/courses/7040/files/123/preview`).fileId, '123');
  assert.equal(coursePage(`${origin}/courses/7040/modules/items/55`).moduleItemId, '55');
  assert.equal(coursePage(`${origin}/courses/7040/files?preview=evil`), null);
  assert.equal(coursePage(`${origin}/courses/7040/files?preview=123&preview=456`), null);
  assert.equal(coursePage(`${origin}/courses/7040/files/123/download`), null);
});

test('resolvePortalModuleFiles resolves Canvas module attachments and course files', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });

  globalThis.fetch = async (url, options) => {
    assert.equal(options.credentials, 'same-origin');
    if (String(url).includes('/api/v1/courses/7040/modules?')) {
      return new Response('while(1);' + JSON.stringify([
        { id: 1, items: [{ id: 501, type: 'File', content_id: 9001, title: 'B1.pdf' }] },
        { id: 2, items_count: 1, items: [], items_url: `${origin}/api/v1/courses/7040/modules/2/items` },
      ]), { status: 200 });
    }
    if (String(url).includes('/api/v1/courses/7040/modules/2/items')) {
      return new Response(JSON.stringify([{ id: 502, type: 'File', content_id: 9002, title: 'B2.pdf' }]), { status: 200 });
    }
    if (String(url).endsWith('/courses/7040/modules/items/503')) {
      return new Response('<a href="/courses/7040/files/9003/download">Download</a>', { status: 200 });
    }
    if (String(url).includes('/api/v1/courses/7040/files?')) {
      return new Response(JSON.stringify([
        { id: 9004, display_name: 'Slides.pdf', 'content-type': 'application/pdf' },
        { id: 9005, display_name: 'Notes.txt', 'content-type': 'text/plain' },
      ]), { status: 200 });
    }
    return new Response('', { status: 404 });
  };

  const fromModules = await resolvePortalModuleFiles({
    expectedCourseId: '7040',
    moduleItems: [
      { itemId: '501', title: 'B1.pdf' },
      { itemId: '502', title: 'B2.pdf' },
      { itemId: '503', title: 'B3.pdf' },
    ],
  });
  assert.deepEqual(fromModules.documents.map(d => d.externalDocId), ['9001', '9002', '9003']);

  const fromFiles = await resolvePortalModuleFiles({ expectedCourseId: '7040', isFilesPage: true });
  assert.deepEqual(fromFiles.documents.map(d => d.externalDocId), ['9004']);

  const fromEmptyModuleItems = await resolvePortalModuleFiles({ expectedCourseId: '7040', moduleItems: [] });
  assert.deepEqual(fromEmptyModuleItems.documents.map(d => d.externalDocId), ['9001', '9002']);
});

test('PORTAL_READ merges resolved Canvas module files into canonical documents', async () => {
  const chromeApi = mockChrome();
  chromeApi.scripting.executeScript = async request => {
    chromeApi.calls.push(request);
    if (request.func === extractPortalPage) {
      return [{ result: { courseId: '7040', courseName: 'SOA', pageTitle: 'Modules', sections: [], documents: [], moduleItems: [{ itemId: '501', title: 'B1.pdf' }], isPartialContent: false } }];
    }
    if (request.func === resolvePortalModuleFiles) {
      return [{ result: { documents: [{ externalDocId: '9001', title: 'B1.pdf', url: `${origin}/courses/7040/files/9001` }], isPartialContent: false } }];
    }
    return [{ result: null }];
  };
  const data = await read(chromeApi);
  assert.equal(chromeApi.calls.length, 2);
  assert.equal(data.documents.length, 1);
  assert.equal(data.documents[0].externalDocId, '9001');
  assert.equal(data.documents[0].url, `${origin}/courses/7040/files/9001`);
});

test('Reading a file viewer retains the current file identity and isolates preview grants', async () => {
  const chromeApi = mockChrome();
  chromeApi.tab.url = `${origin}/courses/7040/files/321?verifier=secret`;
  chromeApi.injection = { ...makeRead(), documents: [] };
  const direct = await read(chromeApi);
  assert.equal(direct.documents[0].externalDocId, '321');
  assert.equal(direct.documents[0].url, `${origin}/courses/7040/files/321`);
  assert.equal(chromeApi.calls.length, 1);

  chromeApi.tab.url = `${origin}/courses/7040/files?preview=123&verifier=secret`;
  const preview = await read(chromeApi);
  assert.equal(preview.url, `${origin}/courses/7040/files?preview=123`);
  assert.equal(preview.documents[0].externalDocId, '123');
  chromeApi.tab.url = `${origin}/courses/7040/files?preview=456`;
  await assert.rejects(handlePortalMessage(syncRequest, { chromeApi }), { error_code: 'PORTAL_READ_REQUIRED' });
});

test('Reading a module item resolves the item in the current URL even without DOM links', async () => {
  const chromeApi = mockChrome();
  chromeApi.tab.url = `${origin}/courses/7040/modules/items/501`;
  chromeApi.scripting.executeScript = async request => {
    chromeApi.calls.push(request);
    if (request.func === extractPortalPage) return [{ result: { ...makeRead(), documents: [], moduleItems: [] } }];
    assert.equal(request.func, resolvePortalModuleFiles);
    assert.equal(request.args[0].moduleItems[0].itemId, '501');
    return [{ result: { documents: [{ externalDocId: '9001', title: 'Slides', url: `${origin}/courses/7040/files/9001` }], warnings: [] } }];
  };
  assert.equal((await read(chromeApi)).documents[0].externalDocId, '9001');
});

test('Failed module resolution keeps visible documents and caches a diagnostic', async () => {
  const chromeApi = mockChrome();
  chromeApi.scripting.executeScript = async request => {
    if (request.func === extractPortalPage) return [{ result: { ...makeRead(), moduleItems: [{ itemId: '501', title: 'Slides' }] } }];
    throw new Error('The frame was removed');
  };
  const result = await read(chromeApi);
  assert.equal(result.documents[0].externalDocId, '123');
  assert.equal(result.sections[0].content, 'Bài giảng');
  assert.equal(result.isPartialContent, true);
  assert.ok(result.warnings[0].includes('Chưa tìm được'));
  assert.deepEqual((await chromeApi.storage.session.get('uetPortalRead')).uetPortalRead.page.warnings, result.warnings);
});

test('Portal metadata permission, HTML and network failures return useful warnings', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040/files' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });
  for (const status of [401, 403]) {
    globalThis.fetch = async () => new Response('Denied', { status });
    const result = await resolvePortalModuleFiles({ expectedCourseId: '7040', isFilesPage: true });
    assert.equal(result.documents.length, 0);
    assert.ok(result.warnings.some(warning => warning.includes(`HTTP ${status}`)));
  }
  globalThis.fetch = async () => new Response('<html>Sign in</html>', { headers: { 'content-type': 'text/html' } });
  assert.ok((await resolvePortalModuleFiles({ expectedCourseId: '7040', isFilesPage: true })).warnings[0].includes('HTML'));
  globalThis.fetch = async () => { throw new TypeError('Network failed'); };
  assert.ok((await resolvePortalModuleFiles({ expectedCourseId: '7040', isFilesPage: true })).warnings[0].includes('kết nối'));
});

test('Successful attachment fallback suppresses an earlier API warning and skips known non-files', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040/modules' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });
  globalThis.fetch = async url => String(url).includes('/api/v1/')
    ? new Response('Denied', { status: 403 })
    : new Response('<a href="/courses/7040/files/9001/download">Download</a>');
  const fallback = await resolvePortalModuleFiles({ expectedCourseId: '7040', moduleItems: [{ itemId: '501', title: 'Slides', isAttachment: true }] });
  assert.equal(fallback.documents[0].externalDocId, '9001');
  assert.deepEqual(fallback.warnings, []);

  globalThis.fetch = async url => {
    assert.ok(String(url).includes('/api/v1/'), 'A known quiz/page should never be fetched as attachment HTML');
    return new Response(JSON.stringify(String(url).includes('/modules?')
      ? [{ id: 1, items: [{ id: 502, type: 'Quiz', content_id: 99, title: 'Quiz' }] }]
      : []));
  };
  const quiz = await resolvePortalModuleFiles({ expectedCourseId: '7040', moduleItems: [{ itemId: '502', title: 'Quiz' }] });
  assert.deepEqual(quiz.documents, []);
  assert.deepEqual(quiz.warnings, []);
});

test('Portal metadata reads are bounded and can be cancelled without exposing partial results', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040/files' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });
  globalThis.fetch = async () => new Response('x'.repeat(2 * 1024 * 1024 + 1));
  const large = await resolvePortalModuleFiles({ expectedCourseId: '7040', isFilesPage: true });
  assert.ok(large.warnings[0].includes('quá lớn'));

  let started;
  const fetching = new Promise(resolve => { started = resolve; });
  globalThis.fetch = (_url, options) => new Promise((_resolve, reject) => {
    options.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
    started();
  });
  const pending = resolvePortalModuleFiles({ expectedCourseId: '7040', isFilesPage: true, requestId: 'cancel-test' });
  await fetching;
  abortPortalPdfRequests();
  assert.equal((await pending).error_code, 'PORTAL_READ_ABORTED');
  assert.equal(globalThis.__uetStudyMatePortalReads.size, 0);
});

test('Forgetting a page cancels metadata discovery before a cached grant exists', async () => {
  const chromeApi = mockChrome();
  let started, finish;
  const resolving = new Promise(resolve => { started = resolve; });
  const pendingInjection = new Promise(resolve => { finish = resolve; });
  let cancelled = false;
  chromeApi.scripting.executeScript = async request => {
    if (request.func === extractPortalPage) return [{ result: { ...makeRead(), documents: [], moduleItems: [{ itemId: '501' }] } }];
    if (request.func === abortPortalPdfRequests) { cancelled = true; return [{ result: null }]; }
    started();
    return pendingInjection;
  };
  const pending = read(chromeApi);
  await resolving;
  await handlePortalMessage({ type: 'PORTAL_FORGET' }, { chromeApi });
  assert.equal(cancelled, true);
  finish([{ result: { documents: [], warnings: [] } }]);
  await assert.rejects(pending, { error_code: 'PORTAL_PAGE_CHANGED' });
  assert.equal((await chromeApi.storage.session.get('uetPortalRead')).uetPortalRead, undefined);
});

test('Attachment HTML fallback rejects cross-course, external and credentialed file attributes', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040/modules' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });
  const rejectedLinks = [
    '/courses/9999/files/9876/download',
    'https://outside.example/files/9876/download',
    'https://outside.example/courses/7040/files/9876/download',
    'https://user:secret@portal.uet.vnu.edu.vn/files/9876/download',
    '/api/v1/courses/9999/files/9876',
  ];
  for (const validAttribute of [
    'href="/files/9001/download?verifier=secret&amp;download=1"',
    "href='/courses/7040/files/9001/preview'",
    'data-api-endpoint="/api/v1/courses/7040/files/9001"',
  ]) {
    globalThis.fetch = async url => String(url).includes('/api/v1/')
      ? new Response('Denied', { status: 403 })
      : new Response(rejectedLinks.map(href => `<a href="${href}">Other</a>`).join('') + `<a ${validAttribute}>Current file</a>`);
    const result = await resolvePortalModuleFiles({ expectedCourseId: '7040', moduleItems: [{ itemId: '501', title: 'Slides', isAttachment: true }] });
    assert.deepEqual(result.documents.map(document => document.externalDocId), ['9001']);
    assert.deepEqual(result.warnings, []);
    assert.equal(JSON.stringify(result).includes('secret'), false);
  }
  globalThis.fetch = async url => String(url).includes('/api/v1/')
    ? new Response('Denied', { status: 403 })
    : new Response(rejectedLinks.map(href => `<a href="${href}">Other</a>`).join(''));
  const rejected = await resolvePortalModuleFiles({ expectedCourseId: '7040', moduleItems: [{ itemId: '501', title: 'Slides', isAttachment: true }] });
  assert.deepEqual(rejected.documents, []);
  assert.ok(rejected.warnings.length > 0);
});

test('Discovery limits retain warnings alongside documents already resolved', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040/modules' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });
  let requests = 0;
  globalThis.fetch = async url => {
    requests += 1;
    if (String(url).includes('/modules?')) {
      return new Response(JSON.stringify([
        { id: 1, items: [{ id: 501, type: 'File', content_id: 9001, title: 'Slides.pdf' }] },
        ...Array.from({ length: 35 }, (_, index) => ({ id: index + 2, items_count: 1, items: [], items_url: `${origin}/api/v1/courses/7040/modules/${index + 2}/items` })),
      ]));
    }
    return new Response('[]');
  };
  const result = await resolvePortalModuleFiles({ expectedCourseId: '7040' });
  assert.equal(requests, 30);
  assert.equal(result.documents[0].externalDocId, '9001');
  assert.equal(result.isPartialContent, true);
  assert.ok(result.warnings.some(warning => warning.includes('giới hạn')));
});

test('Failed module hydration retains partial results and the permission warning', async t => {
  const oldLocation = globalThis.location, oldFetch = globalThis.fetch;
  globalThis.location = { origin, pathname: '/courses/7040/modules' };
  t.after(() => { globalThis.location = oldLocation; globalThis.fetch = oldFetch; });
  globalThis.fetch = async url => String(url).includes('/modules?')
    ? new Response(JSON.stringify([
      { id: 1, items: [{ id: 501, type: 'File', content_id: 9001, title: 'Slides.pdf' }] },
      { id: 2, items_count: 1, items: [], items_url: `${origin}/api/v1/courses/7040/modules/2/items` },
    ]))
    : new Response('Denied', { status: 403 });
  const result = await resolvePortalModuleFiles({ expectedCourseId: '7040' });
  assert.equal(result.documents[0].externalDocId, '9001');
  assert.equal(result.isPartialContent, true);
  assert.ok(result.warnings.some(warning => warning.includes('HTTP 403')));
});
