const PORTAL = 'https://portal.uet.vnu.edu.vn';
export const FILE_HOST = 'https://s3.evgcloud.net/*';
const fail = (code, message) => Object.assign(new Error(message), {status: 400, error_code: code});

export function validPdfDestination(raw, courseId, fileId) {
  try {
    const url = new URL(raw);
    if (url.protocol !== 'https:' || url.username || url.password || url.port) return false;
    if (url.origin === PORTAL) return new RegExp(`^/(?:courses/${courseId}/)?files/${fileId}/download/?$`).test(url.pathname);
    // Canvas can reference a shared attachment with a different storage-object
    // ID. The authority is the authenticated canonical Portal download request
    // below; never accept a storage URL supplied by the sidebar.
    return url.hostname === 's3.evgcloud.net'
      && /^\/uet\/account_[0-9]+\/attachments\/[0-9]+\/[^/]+$/.test(url.pathname);
  } catch { return false; }
}

// Runs in the extension worker, where explicitly granted host permissions allow
// reading the Portal's storage response. Signed URLs never enter the sidebar.
export async function downloadPortalPdf({courseId, fileId, chromeApi, maximumBytes, signal, fetchImpl = globalThis.fetch}) {
  if (!/^\d+$/.test(courseId) || !/^\d+$/.test(fileId)) throw fail('PORTAL_FILE_INVALID', 'Mã file hoặc môn học không hợp lệ.');
  if (!await chromeApi.permissions?.contains({origins: [FILE_HOST]})) {
    throw fail('PORTAL_FILE_HOST_PERMISSION_REQUIRED', 'Portal lưu PDF tại s3.evgcloud.net. Bấm Đồng bộ lại và cho phép quyền tải file từ máy chủ này.');
  }
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal?.addEventListener('abort', abort, {once:true});
  if (signal?.aborted) abort();
  const timer = setTimeout(abort, 30000);
  try {
    const response = await fetchImpl(`${PORTAL}/courses/${courseId}/files/${fileId}/download`, {
      credentials:'include', redirect:'follow', signal:controller.signal,
      headers:{Accept:'application/pdf'}, cache:'no-store', referrerPolicy:'no-referrer',
    });
    if (!validPdfDestination(response.url, courseId, fileId)) {
      await response.body?.cancel();
      const destination = new URL(response.url);
      throw fail('PORTAL_FILE_INVALID', destination.origin === PORTAL
        ? 'Portal không trả đường tải PDF. Hãy đăng nhập lại Portal và mở file để kiểm tra quyền.'
        : `Chưa hỗ trợ địa chỉ lưu file từ Portal tại ${destination.hostname}.`);
    }
    if (!response.ok) throw fail('PORTAL_FILE_UNAVAILABLE', `Không tải được PDF (HTTP ${response.status}). Kiểm tra đăng nhập Portal.`);
    const mime = (response.headers.get('content-type') || '').split(';')[0].toLowerCase().trim();
    if (!['application/pdf','application/octet-stream','binary/octet-stream'].includes(mime)) throw fail('PORTAL_NOT_PDF', 'Máy chủ không trả file PDF; hãy kiểm tra phiên Portal.');
    if (Number(response.headers.get('content-length') || 0) > maximumBytes) throw fail('DOCUMENT_TOO_LARGE', 'File vượt giới hạn 8 MiB.');
    const reader = response.body?.getReader();
    if (!reader) throw fail('PORTAL_FILE_UNAVAILABLE', 'File không có dữ liệu.');
    let size = 0; const chunks = [];
    try {
      for (;;) {
        const {done,value} = await reader.read(); if (done) break;
        size += value.length;
        if (size > maximumBytes) throw fail('DOCUMENT_TOO_LARGE', 'File vượt giới hạn 8 MiB.');
        chunks.push(value);
      }
    } finally { await reader.cancel().catch(() => {}); }
    const bytes = new Uint8Array(size); let offset = 0;
    for (const chunk of chunks) {bytes.set(chunk,offset); offset += chunk.length;}
    if (String.fromCharCode(...bytes.subarray(0,5)) !== '%PDF-') throw fail('PORTAL_NOT_PDF', 'Dữ liệu tải về không phải PDF.');
    let binary = '';
    for (let i=0;i<size;i+=32768) binary += String.fromCharCode(...bytes.subarray(i,i+32768));
    return {base64:btoa(binary),size};
  } catch (error) {
    if (error.error_code) throw error;
    throw fail('PORTAL_DOWNLOAD_BLOCKED', controller.signal.aborted ? 'Đã dừng hoặc hết thời gian tải PDF.' : 'Không tải được file từ máy chủ Portal. Kiểm tra quyền extension và phiên đăng nhập.');
  } finally {clearTimeout(timer);controller.abort();signal?.removeEventListener('abort',abort);}
}
