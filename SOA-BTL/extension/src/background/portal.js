import { coursePage, quizPage, gradePage, portalFile, MAX_PDF_BYTES } from '../content/portal-policy.js';
import {downloadPortalPdf} from './pdf-download.js';
import {
  extractPortalPage, resolvePortalModuleFiles, extractPortalQuiz, extractPortalGrades,
  fetchPortalPdf, abortPortalPdfRequests,
} from '../content/portal-extractor.js';

const CACHE_KEY = 'uetPortalRead';
const MAX_AGE_MS = 15 * 60 * 1000;
const PURPOSES = new Set(['KNOWLEDGE_QA', 'KNOWLEDGE_SEARCH', 'DOCUMENT_SUMMARY', 'LEARNING_ANALYSIS']);
let revocationVersion = 0;
const pendingReads = new Set();

function failure(code, message, status = 400) { return Object.assign(new Error(message), { error_code: code, status }); }
function requireConsent(message) { if (message.consent !== true) throw failure('PORTAL_CONSENT_REQUIRED', 'Bạn cần xác nhận phạm vi trước khi đọc dữ liệu Portal.', 403); }
async function activeTab(chromeApi, matcher = coursePage, unsupportedMessage = 'Hãy mở trang môn học, Modules hoặc nội dung bài học trên portal.uet.vnu.edu.vn. Trang quiz và điểm chưa thuộc phạm vi đọc này.') {
  const [tab] = await chromeApi.tabs.query({ active: true, currentWindow: true });
  const page = matcher(tab?.url);
  if (!tab?.id || !page) throw failure('PORTAL_PAGE_UNSUPPORTED', unsupportedMessage);
  return { tab, page };
}
async function cachedRead(chromeApi) { return (await chromeApi.storage.session.get(CACHE_KEY))[CACHE_KEY]; }
function validCache(cache, tab, page) {
  return cache && cache.tabId === tab.id && cache.page.url === page.url && cache.page.courseId === page.courseId && Date.now() - cache.readAt <= MAX_AGE_MS;
}
function unwrapInjection(result) {
  const value = result?.[0]?.result;
  if (!value) throw failure('PORTAL_READ_FAILED', 'Không nhận được nội dung trang. Hãy tải lại Portal và thử lại.');
  if (value.error_code) throw failure(value.error_code, value.message);
  return value;
}
function pageExternalDocId(url) {
  try {
    const parsed = new URL(url);
    const pathname = parsed.pathname.replace(/^\/+|\/+$/g, '').replace(/[^a-zA-Z0-9_-]+/g, '-');
    const preview = parsed.searchParams.get('preview');
    return `page-${pathname || 'course'}${/^\d+$/.test(preview || '') ? `-preview-${preview}` : ''}`.slice(0, 200);
  } catch {
    return 'page-content';
  }
}

export async function handlePortalMessage(message, { apiRequest, chromeApi = globalThis.chrome, signal, fetchImpl } = {}) {
  if (message.type === 'PORTAL_FORGET') {
    revocationVersion += 1;
    const cache = await cachedRead(chromeApi);
    await chromeApi.storage.session.remove(CACHE_KEY);
    const tabIds = new Set([...pendingReads].map(read => read.tabId));
    if (cache?.tabId) tabIds.add(cache.tabId);
    for (const tabId of tabIds) {
      try { await chromeApi.scripting.executeScript({ target: { tabId }, func: abortPortalPdfRequests }); } catch { /* Closing/navigating a tab already removes its isolated requests. */ }
    }
    return { forgotten: true };
  }
  if (!['PORTAL_READ', 'PORTAL_SYNC', 'PORTAL_READ_QUIZ', 'PORTAL_READ_GRADES'].includes(message.type)) {
    throw failure('PORTAL_MESSAGE_UNSUPPORTED', 'Thao tác Portal chưa được hỗ trợ.');
  }
  requireConsent(message);
  const version = revocationVersion;

  if (message.type === 'PORTAL_READ_QUIZ') {
    const { tab, page } = await activeTab(chromeApi, quizPage, 'Hãy mở trang kết quả quiz đã chấm trên portal.uet.vnu.edu.vn.');
    const result = unwrapInjection(await chromeApi.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractPortalQuiz,
      args: [{ expectedCourseId: page.courseId, expectedQuizId: page.quizId }],
    }));
    const current = await activeTab(chromeApi, quizPage, 'Trang quiz đã thay đổi.');
    if (version !== revocationVersion || current.tab.id !== tab.id || current.page.url !== page.url) {
      throw failure('PORTAL_PAGE_CHANGED', 'Trang quiz hoặc quyền đọc đã thay đổi. Hãy đọc lại.');
    }
    return result;
  }

  if (message.type === 'PORTAL_READ_GRADES') {
    const { tab, page } = await activeTab(chromeApi, gradePage, 'Hãy mở trang bảng điểm (/courses/<id>/grades) trên portal.uet.vnu.edu.vn.');
    const result = unwrapInjection(await chromeApi.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractPortalGrades,
      args: [{ expectedCourseId: page.courseId }],
    }));
    const current = await activeTab(chromeApi, gradePage, 'Trang bảng điểm đã thay đổi.');
    if (version !== revocationVersion || current.tab.id !== tab.id || current.page.url !== page.url) {
      throw failure('PORTAL_PAGE_CHANGED', 'Trang bảng điểm hoặc quyền đọc đã thay đổi. Hãy đọc lại.');
    }
    return result;
  }

  const { tab, page } = await activeTab(chromeApi);
  if (message.type === 'PORTAL_READ') {
    const pendingRead = { tabId: tab.id };
    pendingReads.add(pendingRead);
    try {
      const result = unwrapInjection(await chromeApi.scripting.executeScript({ target: { tabId: tab.id }, func: extractPortalPage, args: [{ expectedCourseId: page.courseId }] }));
      let rawDocuments = Array.isArray(result.documents) ? [...result.documents] : [];
      const warnings = Array.isArray(result.warnings) ? result.warnings.filter(value => typeof value === 'string').slice(0, 10) : [];
      if (page.fileId && !rawDocuments.some(document => document.externalDocId === page.fileId)) {
        rawDocuments.unshift({ externalDocId: page.fileId, title: result.pageTitle || `Tài liệu ${page.fileId}`, url: `https://portal.uet.vnu.edu.vn/courses/${page.courseId}/files/${page.fileId}` });
      }
      let isPartialContent = result.isPartialContent === true;
      const moduleItems = Array.isArray(result.moduleItems) ? [...result.moduleItems].slice(0, 100) : [];
      if (page.moduleItemId && !moduleItems.some(item => item.itemId === page.moduleItemId)) {
        moduleItems.unshift({ itemId: page.moduleItemId, title: result.pageTitle || `Tài liệu ${page.moduleItemId}`, isAttachment: false });
      }
      const pathname = new URL(page.url).pathname;
      const isFilesPage = /^\/courses\/\d+\/files(?:\/folder\/.*)?\/?$/.test(pathname);
      const isCourseListingPage = /^\/courses\/\d+(?:\/(?:modules(?:\/\d+)?|files(?:\/folder\/.*)?))?\/?$/.test(pathname);
      if ((moduleItems.length > 0 || (isCourseListingPage && rawDocuments.length === 0)) && rawDocuments.length < 100) {
        try {
          const resolved = unwrapInjection(await chromeApi.scripting.executeScript({
            target: { tabId: tab.id },
            func: resolvePortalModuleFiles,
            args: [{ expectedCourseId: page.courseId, moduleItems, isFilesPage, requestId: crypto.randomUUID() }],
          }));
          if (Array.isArray(resolved.documents)) rawDocuments.push(...resolved.documents);
          if (resolved.isPartialContent === true) isPartialContent = true;
          if (Array.isArray(resolved.warnings)) warnings.push(...resolved.warnings.filter(value => typeof value === 'string').slice(0, 10));
        } catch (error) {
          if (version !== revocationVersion) throw failure('PORTAL_ACCESS_REVOKED', 'Quyền đọc vừa được thu hồi.', 403);
          if (error.error_code === 'PORTAL_PAGE_CHANGED') throw error;
          isPartialContent = true;
          warnings.push('Chưa tìm được đầy đủ liên kết file từ Portal. Hãy mở trực tiếp tài liệu rồi đọc lại trang.');
        }
      }
      const current = await activeTab(chromeApi);
      if (version !== revocationVersion || current.tab.id !== tab.id || current.page.url !== page.url) throw failure('PORTAL_PAGE_CHANGED', 'Trang đang mở hoặc quyền đọc đã thay đổi. Hãy xác nhận và đọc lại.');
      const seen = new Set();
      const documents = rawDocuments.flatMap(item => {
        if (seen.size >= 100) { isPartialContent = true; return []; }
        const file = portalFile(item.url, page.courseId);
        if (!file || file.externalDocId !== item.externalDocId || seen.has(file.externalDocId)) return [];
        seen.add(file.externalDocId);
        return [{ ...file, title: String(item.title).slice(0, 512) }];
      });
      const data = { courseId: page.courseId, courseName: String(result.courseName || `Môn ${page.courseId}`).slice(0, 255), pageTitle: String(result.pageTitle || '').slice(0, 255), url: page.url, sections: (result.sections || []).slice(0, 1), documents: documents.map(({ downloadUrl, ...item }) => item), isPartialContent, warnings: [...new Set(warnings)].slice(0, 10).map(value => value.slice(0, 500)) };
      await chromeApi.storage.session.set({ [CACHE_KEY]: { nonce: crypto.randomUUID(), tabId: tab.id, readAt: Date.now(), page: data, documents } });
      if (version !== revocationVersion) { await chromeApi.storage.session.remove(CACHE_KEY); throw failure('PORTAL_ACCESS_REVOKED', 'Quyền đọc vừa được thu hồi.', 403); }
      return data;
    } finally { pendingReads.delete(pendingRead); }
  }
  if (!PURPOSES.has(message.purpose) || message.courseId !== page.courseId) throw failure('PORTAL_SCOPE_INVALID', 'Phạm vi môn học hoặc mục đích sử dụng không hợp lệ.');
  const cache = await cachedRead(chromeApi);
  if (!validCache(cache, tab, page)) throw failure('PORTAL_READ_REQUIRED', 'Hãy đọc lại trang hiện tại trước khi chọn nội dung để đồng bộ.');

  if (message.syncKind === 'PAGE_TEXT') {
    const sections = (cache.page.sections || [])
      .filter(section => typeof section?.content === 'string' && section.content.trim())
      .map(section => ({ text: section.content.trim(), location_label: section.location_label || section.heading || null }));
    if (!sections.length) throw failure('PORTAL_CONTENT_EMPTY', 'Trang hiện tại chưa có nội dung chữ để đồng bộ.');
    return apiRequest({
      path: '/documents/sync',
      method: 'POST',
      body: {
        course_id: page.courseId,
        external_doc_id: pageExternalDocId(page.url),
        title: cache.page.pageTitle || cache.page.courseName || `Trang môn ${page.courseId}`,
        purpose: message.purpose,
        source_url: page.url,
        is_partial_content: cache.page.isPartialContent === true,
        sections,
      },
    });
  }

  const requestedId = String(message.document?.externalDocId || '');
  const document = cache.documents.find(item => item.externalDocId === requestedId);
  if (!document) throw failure('PORTAL_SOURCE_NOT_SELECTED', 'File này không nằm trong danh sách vừa đọc từ trang hiện tại.', 403);
  let file;
  try {
    file = unwrapInjection(await chromeApi.scripting.executeScript({ target: { tabId: tab.id }, func: fetchPortalPdf, args: [{ url: document.downloadUrl, expectedCourseId: page.courseId, maximumBytes: MAX_PDF_BYTES, requestId: crypto.randomUUID() }] }));
  } catch (error) {
    if (error.error_code !== 'PORTAL_DOWNLOAD_BLOCKED') throw error;
    file = await downloadPortalPdf({courseId:page.courseId,fileId:document.externalDocId,chromeApi,maximumBytes:MAX_PDF_BYTES,signal,fetchImpl});
  }
  if (typeof file.base64 !== 'string' || file.base64.length > Math.ceil(MAX_PDF_BYTES / 3) * 4 || !Number.isInteger(file.size) || file.size < 5 || file.size > MAX_PDF_BYTES) throw failure('PORTAL_FILE_INVALID', 'Dữ liệu file không hợp lệ.');
  const current = await activeTab(chromeApi);
  const latest = await cachedRead(chromeApi);
  if (version !== revocationVersion || current.tab.id !== tab.id || !validCache(latest, current.tab, current.page) || latest.nonce !== cache.nonce) throw failure('PORTAL_ACCESS_REVOKED', 'Trang hoặc quyền đọc đã thay đổi; file chưa được gửi lên backend.', 403);
  let bytes;
  try { bytes = Uint8Array.from(atob(file.base64), char => char.charCodeAt(0)); }
  catch { throw failure('PORTAL_FILE_INVALID', 'Dữ liệu file không hợp lệ.'); }
  if (bytes.length !== file.size || String.fromCharCode(...bytes.subarray(0, 5)) !== '%PDF-') throw failure('PORTAL_FILE_INVALID', 'Dữ liệu tải về không phải PDF hợp lệ.');
  const form = new FormData();
  form.append('course_id', page.courseId);
  form.append('external_doc_id', document.externalDocId);
  form.append('title', document.title);
  form.append('purpose', message.purpose);
  form.append('source_url', document.url);
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), `portal-${document.externalDocId}.pdf`);
  // Backend independently verifies identity, current consent and Portal source
  // permission. Local tab access is deliberately not treated as that proof.
  return apiRequest({ path: '/documents/sync', method: 'POST', body: form });
}
