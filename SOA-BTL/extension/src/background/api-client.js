/** Backend transport. Only fixed local API origins and explicit routes are accepted. */
export const DEFAULT_BASE_URL = 'http://127.0.0.1:8000/api/v1';
export const DEFAULT_TIMEOUT_MS = 180_000;
const UUID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
const ROUTES = [
  ['GET', /^\/chat\/sessions$/], ['POST', /^\/chat\/sessions$/],
  ['GET', new RegExp(`^/chat/sessions/${UUID}/messages$`, 'i')],
  ['POST', new RegExp(`^/chat/sessions/${UUID}/messages$`, 'i')],
  ['GET', /^\/documents$/], ['GET', /^\/documents\/search$/],
  ['GET', new RegExp(`^/documents/${UUID}/chunks/${UUID}$`, 'i')],
  ['POST', /^\/documents\/sync$/], ['POST', /^\/documents\/summarize$/],
  ['GET', /^\/consents$/], ['PUT', /^\/consents$/],
  ['GET', /^\/grade-goals$/], ['POST', /^\/grade-goals$/],
  ['PATCH', new RegExp(`^/grade-goals/${UUID}$`, 'i')],
  ['POST', new RegExp(`^/grade-goals/${UUID}/calculate$`, 'i')],
  ['GET', /^\/quiz-reviews$/], ['POST', /^\/quiz-reviews$/],
  ['GET', new RegExp(`^/quiz-reviews/${UUID}$`, 'i')],
  ['POST', new RegExp(`^/quiz-reviews/${UUID}/comment-suggestions$`, 'i')],
  ['GET', /^\/learning-analyses$/], ['POST', /^\/learning-analyses$/],
  ['GET', new RegExp(`^/learning-analyses/${UUID}$`, 'i')],
];

export class ApiClientError extends Error {
  constructor(status, errorCode, message, {uncertain = false} = {}) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.error_code = errorCode;
    this.uncertain = uncertain;
  }
}

export function normalizeBaseUrl(value = DEFAULT_BASE_URL) {
  let url;
  try { url = new URL(value); } catch { throw new ApiClientError(400, 'BACKEND_URL_INVALID', 'Địa chỉ backend không hợp lệ.'); }
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(url.hostname)
      || !['8000', '8001'].includes(url.port) || url.username || url.password || url.search || url.hash
      || !['/api/v1', '/api/v1/'].includes(url.pathname)) {
    throw new ApiClientError(400, 'BACKEND_URL_INVALID', 'Chỉ dùng backend localhost hoặc 127.0.0.1, cổng 8000/8001, đường dẫn /api/v1.');
  }
  return `${url.origin}/api/v1`;
}

export function validSessionId(value) {
  return typeof value === 'string' && new RegExp(`^${UUID}$`, 'i').test(value);
}

export function isJwtToken(value) {
  return typeof value === 'string' && value.length <= 2048
    && /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(value);
}

export function jwtExpiresAtMs(token) {
  if (!isJwtToken(token)) return null;
  try {
    const part = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = part + '='.repeat((4 - (part.length % 4)) % 4);
    const payload = JSON.parse(atob(padded));
    return typeof payload?.exp === 'number' && Number.isFinite(payload.exp) ? payload.exp * 1000 : null;
  } catch {
    return null;
  }
}

export function validateApplicationToken(value) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9._~-]{16,1024}$/.test(value)) {
    throw new ApiClientError(400, 'APP_TOKEN_INVALID', 'Token phiên ứng dụng không hợp lệ. Không nhập mật khẩu hoặc cookie Portal.');
  }
  return value;
}

export function buildApiRequest(baseUrl, request, {allowIdentity = false, allowTokenRefresh = false} = {}) {
  const base = normalizeBaseUrl(baseUrl);
  if (!request || typeof request !== 'object' || Array.isArray(request)) {
    throw new ApiClientError(400, 'REQUEST_INVALID', 'Yêu cầu API không hợp lệ.');
  }
  const method = typeof request.method === 'string' ? request.method.toUpperCase() : 'GET';
  const path = request.path;
  const identity = allowIdentity && method === 'POST' && path === '/client-sessions';
  const tokenRefresh = allowTokenRefresh && method === 'POST' && path === '/client-sessions/current/token';
  if (typeof path !== 'string' || (!identity && !tokenRefresh && !ROUTES.some(([verb, pattern]) => verb === method && pattern.test(path)))) {
    throw new ApiClientError(400, 'API_ROUTE_NOT_ALLOWED', 'Đường dẫn hoặc phương thức API không được hỗ trợ.');
  }
  const url = new URL(base + path);
  if (request.query !== undefined) {
    if (method !== 'GET' || !request.query || typeof request.query !== 'object' || Array.isArray(request.query)) {
      throw new ApiClientError(400, 'QUERY_INVALID', 'Tham số truy vấn không hợp lệ.');
    }
    const allowed = path === '/chat/sessions' ? ['course_id', 'mode', 'limit', 'offset']
      : path.endsWith('/messages') ? ['limit', 'offset']
      : path === '/documents' ? ['course_id', 'limit', 'offset']
      : ['/grade-goals', '/quiz-reviews', '/learning-analyses'].includes(path) ? ['course_id', 'limit', 'offset']
      : path === '/documents/search' ? ['query', 'course_id', 'document_id', 'document_ids', 'limit'] : [];
    for (const [key, value] of Object.entries(request.query)) {
      if (!allowed.includes(key)) throw new ApiClientError(400, 'QUERY_INVALID', 'Tham số truy vấn không được hỗ trợ.');
      if (value === undefined || value === null) continue;
      const values = Array.isArray(value) ? value : [value];
      if (values.length > 100 || (Array.isArray(value) && key !== 'document_ids')) throw new ApiClientError(400, 'QUERY_INVALID', 'Danh sách truy vấn không hợp lệ.');
      for (const item of values) {
        if (!['string', 'number', 'boolean'].includes(typeof item) || String(item).length > 4000) throw new ApiClientError(400, 'QUERY_INVALID', 'Giá trị truy vấn không hợp lệ.');
        url.searchParams.append(key, String(item));
      }
    }
  }
  if (method === 'GET' && request.body !== undefined) throw new ApiClientError(400, 'REQUEST_INVALID', 'GET không nhận nội dung gửi lên.');
  return {url: url.href, method, body: request.body, identity, tokenRefresh};
}

export async function requestApi(request, {
  baseUrl = DEFAULT_BASE_URL, token = null, accessToken = null, fetchImpl = globalThis.fetch,
  timeoutMs = DEFAULT_TIMEOUT_MS, allowIdentity = false, allowTokenRefresh = false, signal: externalSignal,
} = {}) {
  const prepared = buildApiRequest(baseUrl, request, {allowIdentity, allowTokenRefresh});
  const bearerToken = !prepared.identity ? (accessToken || (isJwtToken(token) ? token : null)) : null;
  const opaqueToken = !prepared.identity && !bearerToken ? token : null;
  if (!prepared.identity && !bearerToken && !opaqueToken) throw new ApiClientError(401, 'APP_SESSION_REQUIRED', 'Hãy kết nối hoặc nhập token phiên ứng dụng trước.');
  const headers = {Accept: 'application/json'};
  if (bearerToken) headers['Authorization'] = `Bearer ${bearerToken}`;
  else if (opaqueToken) headers['X-Session-Token'] = opaqueToken;
  let body;
  if (prepared.body !== undefined) {
    if (typeof FormData !== 'undefined' && prepared.body instanceof FormData) {
      if (request.path !== '/documents/sync' || prepared.method !== 'POST') throw new ApiClientError(400, 'REQUEST_INVALID', 'Chỉ đồng bộ tài liệu nhận file.');
      body = prepared.body;
    } else {
      if (!prepared.body || typeof prepared.body !== 'object' || Array.isArray(prepared.body)) throw new ApiClientError(400, 'REQUEST_INVALID', 'Nội dung gửi phải là JSON object.');
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(prepared.body);
    }
  }
  const controller = new AbortController();
  if (externalSignal?.aborted) throw new ApiClientError(0, 'API_CANCELLED', 'Đã dừng yêu cầu theo thao tác thu hồi quyền.');
  const abortExternal = () => controller.abort();
  externalSignal?.addEventListener('abort', abortExternal, {once: true});
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const mutation = prepared.method !== 'GET';
  try {
    const response = await fetchImpl(prepared.url, {
      method: prepared.method, headers, body, signal: controller.signal,
      credentials: 'omit', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer',
    });
    let data;
    try {
      if (response.status === 204) data = null;
      else if (!(response.headers.get('content-type') || '').toLowerCase().includes('application/json')) throw new Error('Not JSON');
      else data = await response.json();
    } catch {
      throw new ApiClientError(response.status, 'API_RESPONSE_INVALID', 'Backend trả phản hồi không đúng JSON. Kiểm tra địa chỉ API và trạng thái server.', {uncertain: mutation});
    }
    if (!response.ok) {
      const code = typeof data?.error_code === 'string' && /^[A-Z0-9_]{1,100}$/.test(data.error_code) ? data.error_code : 'API_ERROR';
      let message = typeof data?.message === 'string' ? data.message.slice(0, 1500) : 'Yêu cầu backend không thành công.';
      if (token) message = message.split(token).join('[đã ẩn]');
      if (accessToken) message = message.split(accessToken).join('[đã ẩn]');
      throw new ApiClientError(response.status, code, message);
    }
    return data;
  } catch (error) {
    if (error instanceof ApiClientError) throw error;
    if (externalSignal?.aborted) throw new ApiClientError(0, 'API_CANCELLED', 'Đã dừng chờ đồng bộ theo thao tác thu hồi quyền. Dữ liệu đã gửi trước đó không thể thu hồi bằng cách huỷ request.', {uncertain: mutation});
    if (controller.signal.aborted) throw new ApiClientError(0, 'API_TIMEOUT', 'Hết thời gian chờ backend. Hãy tải lại lịch sử trước khi gửi lại câu hỏi.', {uncertain: mutation});
    throw new ApiClientError(0, 'API_NETWORK_ERROR', 'Không kết nối được backend. Kiểm tra server đang chạy và cổng đã chọn.', {uncertain: mutation});
  } finally { clearTimeout(timer); externalSignal?.removeEventListener('abort', abortExternal); }
}

export function publicError(error) {
  if (error && Number.isInteger(error.status) && typeof error.error_code === 'string') {
    return {status: error.status, error_code: error.error_code, message: String(error.message || 'Yêu cầu không thành công.'), uncertain: Boolean(error.uncertain)};
  }
  return {status: 0, error_code: 'EXTENSION_ERROR', message: 'Extension chưa xử lý được yêu cầu. Hãy đóng và mở lại sidebar.', uncertain: false};
}
