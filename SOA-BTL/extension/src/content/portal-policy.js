export const PORTAL_ORIGIN = 'https://portal.uet.vnu.edu.vn';
export const MAX_PDF_BYTES = 8 * 1024 * 1024;

export function coursePage(raw) {
  try {
    const url = new URL(raw);
    if (url.origin !== PORTAL_ORIGIN || url.username || url.password) return null;
    const match = url.pathname.match(/^\/courses\/(\d+)(?:\/(?:modules(?:\/(?:items\/)?\d+)?|pages\/[^/]+|assignments\/syllabus|files(?:\/(?:folder\/.*|\d+(?:\/preview)?))?))?\/?$/);
    if (!match) return null;
    const fileId = url.pathname.match(/\/files\/(\d+)(?:\/preview)?\/?$/)?.[1];
    const moduleItemId = url.pathname.match(/\/modules\/items\/(\d+)\/?$/)?.[1];
    let previewId = null;
    if (/\/files\/?$/.test(url.pathname) && url.searchParams.has('preview')) {
      previewId = url.searchParams.get('preview');
      if (!/^\d+$/.test(previewId) || url.searchParams.getAll('preview').length !== 1) return null;
    }
    return {
      courseId: match[1], url: `${url.origin}${url.pathname}${previewId ? `?preview=${previewId}` : ''}`,
      ...(fileId || previewId ? { fileId: fileId || previewId } : {}),
      ...(moduleItemId ? { moduleItemId } : {}),
    };
  } catch { return null; }
}

export function quizPage(raw) {
  try {
    const url = new URL(raw);
    if (url.origin !== PORTAL_ORIGIN || url.username || url.password) return null;
    const match = url.pathname.match(/^\/courses\/(\d+)\/(?:quizzes\/(\d+)(?:\/(?:history|submissions\/\d+))?|assignments\/(\d+)\/submissions\/\d+)\/?$/);
    if (!match) return null;
    return { courseId: match[1], quizId: match[2] || match[3], url: `${url.origin}${url.pathname}` };
  } catch { return null; }
}

export function gradePage(raw) {
  try {
    const url = new URL(raw);
    if (url.origin !== PORTAL_ORIGIN || url.username || url.password) return null;
    const match = url.pathname.match(/^\/courses\/(\d+)\/grades\/?$/);
    if (!match) return null;
    return { courseId: match[1], url: `${url.origin}${url.pathname}` };
  } catch { return null; }
}

export function detectPortalPage(raw) {
  const course = coursePage(raw);
  if (course) return { kind: 'course', ...course };
  const quiz = quizPage(raw);
  if (quiz) return { kind: 'quiz', ...quiz };
  const grade = gradePage(raw);
  if (grade) return { kind: 'grades', ...grade };
  return null;
}

export function portalFile(raw, courseId, base = PORTAL_ORIGIN) {
  try {
    const url = new URL(raw, base);
    if (url.origin !== PORTAL_ORIGIN || url.username || url.password) return null;
    const match = url.pathname.match(/^\/(?:courses\/(\d+)\/)?files\/(\d+)(?:\/(?:download|preview))?\/?$/);
    if (!match || (match[1] && match[1] !== String(courseId))) return null;
    const fileId = match[2];
    return {
      externalDocId: fileId,
      url: `${PORTAL_ORIGIN}/courses/${courseId}/files/${fileId}`,
      downloadUrl: `${PORTAL_ORIGIN}/courses/${courseId}/files/${fileId}/download`,
    };
  } catch { return null; }
}
