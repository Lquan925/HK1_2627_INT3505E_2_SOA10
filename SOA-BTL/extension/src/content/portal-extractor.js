// These functions are injected by chrome.scripting. Keep them self-contained:
// no extension credentials, outer variables, DOM writes, or page JavaScript access.
export function extractPortalPage({ expectedCourseId }) {
  const origin = 'https://portal.uet.vnu.edu.vn';
  const match = location.pathname.match(/^\/courses\/(\d+)(?:\/(?:modules(?:\/(?:items\/)?\d+)?|pages\/[^/]+|assignments\/syllabus|files(?:\/(?:folder\/.*|\d+(?:\/preview)?))?))?\/?$/);
  if (location.origin !== origin || !match || match[1] !== expectedCourseId) {
    return { error_code: 'PORTAL_PAGE_CHANGED', message: 'Trang môn học đã thay đổi. Hãy đọc lại trang hiện tại.' };
  }
  const clean = value => String(value || '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '').replace(/\s+/g, ' ').trim();
  const content = document.querySelector('#content') || document.querySelector('main[role="main"]') || document.querySelector('main');
  if (!content) return { error_code: 'PORTAL_CONTENT_NOT_FOUND', message: 'Chưa tìm thấy vùng nội dung môn học được hỗ trợ.' };
  if (content.querySelector('input[type="password"], form[action*="login"]')) {
    return { error_code: 'PORTAL_LOGIN_REQUIRED', message: 'Hãy đăng nhập Portal và mở lại trang môn học.' };
  }
  const excluded = 'nav, aside, header, footer, form, input, textarea, select, button, script, style, noscript, iframe, [hidden], [aria-hidden="true"], .ic-app-nav, #left-side, #right-side, .quiz-submission, #quiz-submission, #grades_summary';
  const clone = content.cloneNode(true);
  clone.querySelectorAll(excluded).forEach(node => node.remove());
  const headingNode = [...document.querySelectorAll('#breadcrumbs a')].find(a => {
    try { return new URL(a.href, location.href).pathname.replace(/\/$/, '') === `/courses/${expectedCourseId}`; } catch { return false; }
  });
  const courseName = clean(headingNode?.textContent || document.title).slice(0, 255) || `Môn ${expectedCourseId}`;
  const documents = [];
  const seen = new Set();
  const moduleItems = [];
  const seenItems = new Set();
  let partial = false;
  for (const anchor of clone.querySelectorAll('a[href], a[data-api-endpoint]')) {
    const candidates = [anchor.getAttribute('href'), anchor.getAttribute('data-api-endpoint')].filter(Boolean);
    let matchedDirect = false;
    for (const rawTarget of candidates) {
      let url;
      try { url = new URL(rawTarget, location.href); } catch { continue; }
      if (url.origin !== origin || url.username || url.password) continue;
      const file = url.pathname.match(/^\/(?:api\/v1\/)?(?:courses\/(\d+)\/)?files\/(\d+)(?:\/(?:download|preview))?\/?$/);
      if (file && (!file[1] || file[1] === expectedCourseId)) {
        if (documents.length >= 100) { partial = true; break; }
        if (seen.has(file[2])) { matchedDirect = true; break; }
        // The browser source can include signed query parameters. Only canonical
        // file identity leaves the content script; query values are never returned.
        seen.add(file[2]);
        documents.push({ externalDocId: file[2], title: clean(anchor.textContent).slice(0, 512) || `Tài liệu ${file[2]}`, url: `${origin}/courses/${expectedCourseId}/files/${file[2]}` });
        matchedDirect = true;
        break;
      }
    }
    if (matchedDirect || !anchor.hasAttribute('href')) continue;
    let url;
    try { url = new URL(anchor.getAttribute('href'), location.href); } catch { continue; }
    if (url.origin !== origin || url.username || url.password) continue;
    const moduleItem = url.pathname.match(/^\/courses\/(\d+)\/modules\/items\/(\d+)\/?$/);
    if (moduleItem && moduleItem[1] === expectedCourseId && !seenItems.has(moduleItem[2])) {
      const row = anchor.closest('.context_module_item') || anchor.closest('.ig-row');
      const itemTitle = clean(anchor.getAttribute('title') || anchor.textContent).slice(0, 512);
      const isAttachment = Boolean(row?.classList?.contains('attachment') || /\.pdf\b/i.test(itemTitle) || row?.querySelector('.icon-paperclip, [class*="paperclip"], [class*="attachment"]'));
      if (moduleItems.length >= 100) { partial = true; continue; }
      seenItems.add(moduleItem[2]);
      // Canvas themes differ in their Attachment markup. Resolve every visible
      // module link through its API type; only hinted attachments use HTML fallback.
      moduleItems.push({ itemId: moduleItem[2], title: itemTitle || `Tài liệu ${moduleItem[2]}`, isAttachment });
    }
  }
  const text = clean(clone.textContent);
  if (text.length > 50000) partial = true;
  const title = clean(document.title).slice(0, 255);
  let currentUrl;
  try { currentUrl = new URL(location.href || `${origin}${location.pathname}`); } catch { currentUrl = new URL(`${origin}${location.pathname}`); }
  const directFileId = location.pathname.match(/\/files\/(\d+)(?:\/preview)?\/?$/)?.[1];
  const previewId = /\/files\/?$/.test(location.pathname) && /^\d+$/.test(currentUrl.searchParams.get('preview') || '')
    && currentUrl.searchParams.getAll('preview').length === 1 ? currentUrl.searchParams.get('preview') : null;
  const fileId = directFileId || previewId;
  if (fileId && !seen.has(fileId)) {
    documents.unshift({ externalDocId: fileId, title: clean(clone.querySelector('h1, h2')?.textContent) || title || `Tài liệu ${fileId}`, url: `${origin}/courses/${expectedCourseId}/files/${fileId}` });
    if (documents.length > 100) { documents.pop(); partial = true; }
  }
  const currentItemId = location.pathname.match(/\/modules\/items\/(\d+)\/?$/)?.[1];
  if (currentItemId && !seenItems.has(currentItemId)) moduleItems.unshift({ itemId: currentItemId, title, isAttachment: false });
  return {
    courseId: expectedCourseId, courseName, pageTitle: title,
    url: `${origin}${location.pathname}${previewId ? `?preview=${previewId}` : ''}`,
    sections: text ? [{ heading: clean(clone.querySelector('h1, h2')?.textContent).slice(0, 200) || title, content: text.slice(0, 50000), location_label: 'Nội dung chữ trên trang' }] : [],
    documents, isPartialContent: partial,
    ...(moduleItems.length ? { moduleItems } : {}),
  };
}

export async function resolvePortalModuleFiles({ expectedCourseId, moduleItems = [], isFilesPage = false, requestId }) {
  const origin = 'https://portal.uet.vnu.edu.vn';
  const currentCourse = location.pathname.match(/^\/courses\/(\d+)(?:\/|$)/)?.[1];
  if (location.origin !== origin || currentCourse !== expectedCourseId) {
    return { error_code: 'PORTAL_PAGE_CHANGED', message: 'Trang môn học đã thay đổi.' };
  }
  const clean = value => String(value || '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '').replace(/\s+/g, ' ').trim();
  const diagnostics = new Set();
  const controller = new AbortController();
  const requests = globalThis.__uetStudyMatePortalReads ||= new Map();
  const key = requestId || crypto.randomUUID();
  requests.set(key, controller);
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, 25000);
  let requestCount = 0;
  let isPartialContent = false;
  const fileIdentity = url => {
    const direct = url.pathname.match(new RegExp(`^/(?:api/v1/)?(?:courses/${expectedCourseId}/)?files/(\\d+)(?:/(?:preview|download))?/?$`));
    if (direct) return direct[1];
    const preview = url.searchParams.get('preview');
    return new RegExp(`^/courses/${expectedCourseId}/files/?$`).test(url.pathname)
      && /^\d+$/.test(preview || '') && url.searchParams.getAll('preview').length === 1 ? preview : null;
  };
  const fetchMetadata = async (rawUrl, json = false) => {
    if (controller.signal.aborted) return null;
    if (requestCount >= 30) {
      isPartialContent = true;
      diagnostics.add('Đã đạt giới hạn tìm liên kết trong một lần đọc. Hãy mở trang tài liệu cụ thể rồi đọc lại.');
      return null;
    }
    requestCount += 1;
    const requestController = new AbortController();
    const abortRequest = () => requestController.abort();
    controller.signal.addEventListener('abort', abortRequest, { once: true });
    if (controller.signal.aborted) abortRequest();
    const requestTimer = setTimeout(abortRequest, 5000);
    try {
      const target = new URL(rawUrl, origin);
      if (target.origin !== origin || target.username || target.password) return null;
      const response = await fetch(target.href, { credentials: 'same-origin', headers: { Accept: json ? 'application/json' : 'text/html' }, signal: requestController.signal, ...(json ? { redirect: 'error' } : {}) });
      const finalUrl = new URL(response.url || target.href, origin);
      if (finalUrl.origin !== origin) {
        diagnostics.add('Portal chuyển liên kết tài liệu sang máy chủ khác; chưa xác định được file trong phạm vi môn học.');
        await response.body?.cancel();
        return null;
      }
      if (!response.ok) {
        diagnostics.add([401, 403].includes(response.status)
          ? `Portal từ chối đọc danh sách tài liệu (HTTP ${response.status}). Hãy kiểm tra phiên đăng nhập và quyền xem môn học.`
          : `Portal chưa trả được danh sách tài liệu (HTTP ${response.status}). Hãy thử đọc lại trang.`);
        await response.body?.cancel();
        return null;
      }
      if (response.headers.get('link')?.includes('rel="next"')) isPartialContent = true;
      if (!json && fileIdentity(finalUrl)) {
        await response.body?.cancel();
        return { raw: '', finalUrl };
      }
      const maximumBytes = 2 * 1024 * 1024;
      if (Number(response.headers.get('content-length') || 0) > maximumBytes) throw new Error('METADATA_TOO_LARGE');
      const reader = response.body?.getReader();
      if (!reader) throw new Error('METADATA_INVALID');
      const decoder = new TextDecoder();
      let raw = '', bytes = 0;
      try {
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          bytes += value.byteLength;
          if (bytes > maximumBytes) throw new Error('METADATA_TOO_LARGE');
          raw += decoder.decode(value, { stream: true });
        }
        raw += decoder.decode();
      } finally { await reader.cancel().catch(() => {}); }
      return { raw, finalUrl };
    } catch (error) {
      if (controller.signal.aborted && !timedOut) return null;
      if (error.message === 'METADATA_TOO_LARGE') isPartialContent = true;
      diagnostics.add(requestController.signal.aborted || timedOut
        ? 'Hết thời gian tìm liên kết tài liệu trên Portal. Hãy thử đọc lại trang.'
        : error.message === 'METADATA_TOO_LARGE'
          ? 'Danh sách tài liệu quá lớn cho một lần đọc. Hãy mở từng module hoặc trang file rồi đọc lại.'
          : 'Không lấy được danh sách tài liệu từ Portal. Hãy kiểm tra kết nối và phiên đăng nhập rồi đọc lại.');
      return null;
    } finally {
      clearTimeout(requestTimer);
      controller.signal.removeEventListener('abort', abortRequest);
      requestController.abort();
    }
  };
  const fetchJson = async rawUrl => {
    const result = await fetchMetadata(rawUrl, true);
    if (!result) return null;
    try {
      const data = JSON.parse(result.raw.replace(/^while\(1\);\s*/, ''));
      if (!Array.isArray(data)) throw new Error('Not a collection');
      return data;
    } catch {
      diagnostics.add(/^\s*</.test(result.raw)
        ? 'Portal trả về trang HTML thay vì danh sách tài liệu. Hãy đăng nhập lại Portal rồi đọc lại trang.'
        : 'Portal trả về danh sách tài liệu không đúng định dạng. Hãy thử đọc lại trang.');
      return null;
    }
  };
  const documents = [];
  const seen = new Set();
  const addFile = (id, title) => {
    const fileId = String(id || '');
    if (!/^\d+$/.test(fileId) || seen.has(fileId)) return;
    if (documents.length >= 100) { isPartialContent = true; return; }
    seen.add(fileId);
    documents.push({
      externalDocId: fileId,
      title: clean(title).slice(0, 512) || `Tài liệu ${fileId}`,
      url: `${origin}/courses/${expectedCourseId}/files/${fileId}`,
    });
  };
  const itemMap = new Map();
  const itemTypes = new Map();
  const unresolvedItems = new Set();
  let modulesData = null;
  let hydrated = false;
  const recordItems = items => {
    if (!Array.isArray(items)) return;
    for (const item of items) {
      if (item?.id && item?.type) itemTypes.set(String(item.id), item.type);
      if (item?.type === 'File' && item.content_id) {
        itemMap.set(String(item.id), { externalDocId: String(item.content_id), title: item.title });
      }
    }
  };
  const loadModules = async (hydrateMissing = false) => {
    if (modulesData === null) {
      const modules = await fetchJson(`${origin}/api/v1/courses/${expectedCourseId}/modules?include[]=items&per_page=100`);
      modulesData = Array.isArray(modules) ? modules : [];
      for (const mod of modulesData) recordItems(mod?.items);
    }
    if (hydrateMissing && !hydrated) {
      hydrated = true;
      for (const mod of modulesData) {
        if (controller.signal.aborted) break;
        if (!mod?.items_url || (Array.isArray(mod.items) && (!mod.items_count || mod.items.length >= mod.items_count))) continue;
        let itemsUrl;
        try { itemsUrl = new URL(mod.items_url, origin); } catch { continue; }
        if (itemsUrl.origin !== origin || !new RegExp(`^/api/v1/courses/${expectedCourseId}/modules/\\d+/items/?$`).test(itemsUrl.pathname)) continue;
        itemsUrl.searchParams.set('per_page', '100');
        const items = await fetchJson(itemsUrl.href);
        if (!Array.isArray(items)) isPartialContent = true;
        recordItems(items);
      }
    }
    return modulesData;
  };
  try {
    if (Array.isArray(moduleItems) && moduleItems.length) {
      await loadModules(false);
      if (moduleItems.some(item => !itemMap.has(String(item.itemId)))) {
        await loadModules(true);
      }
      let htmlFallbacks = 0;
      for (const item of moduleItems.slice(0, 100)) {
        if (controller.signal.aborted) break;
        const itemId = String(item?.itemId || '');
        if (!/^\d+$/.test(itemId)) continue;
        const mapped = itemMap.get(itemId);
        if (mapped) {
          addFile(mapped.externalDocId, item.title || mapped.title);
          continue;
        }
        if (itemTypes.has(itemId) && itemTypes.get(itemId) !== 'File') continue;
        unresolvedItems.add(itemId);
        if (item.isAttachment === false || htmlFallbacks >= 20) continue;
        htmlFallbacks += 1;
        const result = await fetchMetadata(`${origin}/courses/${expectedCourseId}/modules/items/${itemId}`);
        if (!result) continue;
        let fileId = fileIdentity(result.finalUrl);
        if (!fileId) {
          for (const attribute of result.raw.matchAll(/\b(?:href|data-api-endpoint)\s*=\s*(["'])([\s\S]*?)\1/gi)) {
            let target;
            try { target = new URL(attribute[2].replace(/&amp;/gi, '&'), origin); } catch { continue; }
            if (target.origin !== origin || target.username || target.password) continue;
            fileId = fileIdentity(target);
            if (fileId) break;
          }
        }
        if (fileId) {
          addFile(fileId, item.title);
          unresolvedItems.delete(itemId);
        }
      }
    }
    if (documents.length === 0 && !isFilesPage) {
      await loadModules(true);
      for (const mapped of itemMap.values()) {
        if (/\.pdf$/i.test(String(mapped.title || ''))) addFile(mapped.externalDocId, mapped.title);
      }
      if (documents.length === 0) {
        for (const mapped of itemMap.values()) addFile(mapped.externalDocId, mapped.title);
      }
    }
    if ((isFilesPage || documents.length === 0) && documents.length < 100) {
      const files = await fetchJson(`${origin}/api/v1/courses/${expectedCourseId}/files?per_page=100`);
      if (Array.isArray(files)) {
        for (const file of files) {
          const name = String(file?.display_name || file?.filename || '');
          if (file?.id && (file['content-type'] === 'application/pdf' || /\.pdf$/i.test(name))) {
            addFile(file.id, name);
          }
        }
      }
    }
    if (controller.signal.aborted && !timedOut) return { error_code: 'PORTAL_READ_ABORTED', message: 'Đã dừng tìm tài liệu trên Portal.' };
    if (timedOut) diagnostics.add('Hết thời gian tìm liên kết tài liệu trên Portal. Hãy thử đọc lại trang.');
    const incomplete = unresolvedItems.size > 0 || timedOut;
    if (incomplete) isPartialContent = true;
    const warnings = documents.length === 0 || incomplete || isPartialContent ? [...diagnostics] : [];
    if (unresolvedItems.size && warnings.length === 0) warnings.push('Chưa xác định được file của một số liên kết module. Hãy mở trực tiếp tài liệu rồi đọc lại trang.');
    return { documents, isPartialContent, warnings };
  } finally { clearTimeout(timer); controller.abort(); requests.delete(key); }
}

export function extractPortalQuiz({ expectedCourseId, expectedQuizId }) {
  const origin = 'https://portal.uet.vnu.edu.vn';
  const match = location.pathname.match(/^\/courses\/(\d+)\/(?:quizzes\/(\d+)(?:\/(?:history|submissions\/\d+))?|assignments\/(\d+)\/submissions\/\d+)\/?$/);
  const actualQuizId = match?.[2] || match?.[3];
  if (location.origin !== origin || !match || match[1] !== expectedCourseId || actualQuizId !== expectedQuizId) {
    return { error_code: 'PORTAL_PAGE_CHANGED', message: 'Trang quiz đã thay đổi. Hãy đọc lại trang quiz hiện tại.' };
  }
  const clean = value => String(value || '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '').replace(/\s+/g, ' ').trim();
  const root = document.querySelector('#questions, #quiz_submissions_wrapper, #content');
  if (!root) return { error_code: 'PORTAL_CONTENT_NOT_FOUND', message: 'Không tìm thấy vùng câu hỏi quiz trên trang.' };
  if (root.querySelector('input[type="password"], form[action*="login"]')) {
    return { error_code: 'PORTAL_LOGIN_REQUIRED', message: 'Hãy đăng nhập Portal và mở lại trang kết quả quiz.' };
  }
  const questionNodes = [...root.querySelectorAll('.display_question, .question_holder, .quiz_question')];
  const items = [];
  const numPattern = /(\d+(?:[.,]\d+)?)\s*\/\s*(\d+(?:[.,]\d+)?)/;
  questionNodes.slice(0, 100).forEach((node, index) => {
    const qText = clean(node.querySelector('.question_text, .text')?.textContent);
    if (!qText) return;
    const scoreText = clean(node.querySelector('.user_points, .question_points_holder, .points')?.textContent);
    const scoreMatch = scoreText.match(numPattern);
    const officialPoints = scoreMatch ? Number(scoreMatch[1].replace(',', '.')) : 0;
    const maxPoints = scoreMatch ? Math.max(Number(scoreMatch[2].replace(',', '.')), 0.01) : 1;
    const checked = node.querySelector('input:checked, .selected_answer .answer_text');
    const essayText = node.querySelector('.quiz_response_text, textarea')?.textContent || node.querySelector('textarea')?.value;
    const studentAnswer = clean(checked ? (checked.closest('.answer')?.textContent || checked.value) : essayText);
    const rubric = clean(node.querySelector('.correct_answer .answer_text, .question_comment, .grading_rubric')?.textContent) || null;
    items.push({
      question_number: index + 1,
      question_type: node.querySelector('textarea, .essay_question') ? 'ESSAY' : 'MULTIPLE_CHOICE',
      question_text: qText.slice(0, 4000),
      student_answer: studentAnswer.slice(0, 4000),
      correct_answer_or_rubric: rubric ? rubric.slice(0, 4000) : null,
      official_points: Number.isFinite(officialPoints) ? officialPoints : 0,
      max_points: Number.isFinite(maxPoints) && maxPoints > 0 ? maxPoints : 1,
    });
  });
  const quizTitle = clean(document.querySelector('#quiz_title, h1, h2')?.textContent || document.title).slice(0, 255) || `Quiz ${expectedQuizId}`;
  return {
    courseId: expectedCourseId,
    externalQuizId: expectedQuizId,
    quizTitle,
    url: `${origin}${location.pathname}`,
    items,
  };
}

export function extractPortalGrades({ expectedCourseId }) {
  const origin = 'https://portal.uet.vnu.edu.vn';
  const match = location.pathname.match(/^\/courses\/(\d+)\/grades\/?$/);
  if (location.origin !== origin || !match || match[1] !== expectedCourseId) {
    return { error_code: 'PORTAL_PAGE_CHANGED', message: 'Trang bảng điểm đã thay đổi. Hãy đọc lại trang hiện tại.' };
  }
  const clean = value => String(value || '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '').replace(/\s+/g, ' ').trim();
  const table = document.querySelector('#grades_summary, table.student_grades, #content');
  if (!table) return { error_code: 'PORTAL_CONTENT_NOT_FOUND', message: 'Không tìm thấy bảng điểm trên trang.' };
  if (table.querySelector('input[type="password"], form[action*="login"]')) {
    return { error_code: 'PORTAL_LOGIN_REQUIRED', message: 'Hãy đăng nhập Portal và mở lại trang bảng điểm.' };
  }
  const components = [];
  for (const row of table.querySelectorAll('tr.student_assignment')) {
    if (components.length >= 100) break;
    const name = clean(row.querySelector('th.title a, th.title, .title')?.textContent);
    if (!name) continue;
    const scoreText = clean(row.querySelector('.assignment_score .grade, .grade')?.textContent);
    const possibleText = clean(row.querySelector('.points_possible')?.textContent);
    const earned = Number(scoreText.replace(/[^0-9.,-]/g, '').replace(',', '.'));
    const maxScore = Number(possibleText.replace(/[^0-9.,]/g, '').replace(',', '.'));
    const completed = Number.isFinite(earned) && scoreText !== '' && scoreText !== '-';
    components.push({
      name: name.slice(0, 120),
      weight_percent: 0,
      max_score: Number.isFinite(maxScore) && maxScore > 0 ? maxScore : 10,
      earned_score: completed ? Math.max(0, earned) : null,
      is_completed: completed,
      data_source: 'PORTAL',
    });
  }
  return { courseId: expectedCourseId, url: `${origin}${location.pathname}`, components };
}

export async function fetchPortalPdf({ url, expectedCourseId, maximumBytes = 8388608, requestId }) {
  const origin = 'https://portal.uet.vnu.edu.vn';
  const currentCourse = location.pathname.match(/^\/courses\/(\d+)(?:\/|$)/)?.[1];
  let target;
  try { target = new URL(url); } catch { return { error_code: 'PORTAL_FILE_INVALID', message: 'Liên kết tài liệu không hợp lệ.' }; }
  if (location.origin !== origin || currentCourse !== expectedCourseId || target.origin !== origin || target.username || target.password || target.search || target.hash || !new RegExp(`^/courses/${expectedCourseId}/files/[0-9]+/download$`).test(target.pathname)) {
    return { error_code: 'PORTAL_FILE_INVALID', message: 'Chỉ đọc file thuộc môn học vừa được cho phép.' };
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  const controllers = globalThis.__uetStudyMatePdfRequests ||= new Map();
  controllers.set(requestId, controller);
  try {
    // Canvas redirects its course download URL to a signed file URL. The
    // browser's same-origin mode allows that hop while rejecting external hosts.
    const response = await fetch(target.href, { credentials: 'same-origin', mode: 'same-origin', redirect: 'follow', signal: controller.signal });
    const finalUrl = new URL(response.url || target.href);
    if (finalUrl.origin !== origin || finalUrl.username || finalUrl.password) {
      await response.body?.cancel();
      return { error_code: 'PORTAL_DOWNLOAD_BLOCKED', message: 'Địa chỉ tải PDF nằm ngoài Portal được cấp quyền.' };
    }
    if (!response.ok) return { error_code: 'PORTAL_FILE_UNAVAILABLE', message: 'Portal chưa cho phép tải file này. Hãy kiểm tra quyền và phiên đăng nhập.' };
    const declared = Number(response.headers.get('content-length') || 0);
    if (declared > maximumBytes) return { error_code: 'DOCUMENT_TOO_LARGE', message: 'File vượt giới hạn 8 MiB.' };
    const mime = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
    if (!['application/pdf', 'application/octet-stream', 'binary/octet-stream'].includes(mime)) return { error_code: 'PORTAL_NOT_PDF', message: 'Liên kết không trả về file PDF. Có thể đây là trang xem trước hoặc trang đăng nhập.' };
    const reader = response.body?.getReader();
    if (!reader) return { error_code: 'PORTAL_FILE_UNAVAILABLE', message: 'Không đọc được dữ liệu file.' };
    const chunks = []; let total = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maximumBytes) { await reader.cancel(); return { error_code: 'DOCUMENT_TOO_LARGE', message: 'File vượt giới hạn 8 MiB.' }; }
      chunks.push(value);
    }
    const payload = new Uint8Array(total); let offset = 0;
    for (const chunk of chunks) { payload.set(chunk, offset); offset += chunk.byteLength; }
    if (String.fromCharCode(...payload.subarray(0, 5)) !== '%PDF-') return { error_code: 'PORTAL_NOT_PDF', message: 'Dữ liệu tải về không phải PDF hợp lệ.' };
    let binary = '';
    for (let i = 0; i < payload.length; i += 32768) binary += String.fromCharCode(...payload.subarray(i, i + 32768));
    return { base64: btoa(binary), size: payload.byteLength };
  } catch (error) {
    return { error_code: error.name === 'AbortError' ? 'PORTAL_READ_ABORTED' : 'PORTAL_DOWNLOAD_BLOCKED', message: error.name === 'AbortError' ? 'Đã dừng đọc file hoặc thời gian đọc đã hết.' : 'Không tải được PDF trực tiếp. Portal có thể chuyển hướng file sang máy chủ khác; extension không tự theo liên kết ngoài phạm vi được cấp.' };
  } finally { controller.abort(); clearTimeout(timer); controllers.delete(requestId); }
}

export function abortPortalPdfRequests() {
  for (const controller of globalThis.__uetStudyMatePdfRequests?.values() || []) controller.abort();
  globalThis.__uetStudyMatePdfRequests?.clear();
  for (const controller of globalThis.__uetStudyMatePortalReads?.values() || []) controller.abort();
  globalThis.__uetStudyMatePortalReads?.clear();
}
