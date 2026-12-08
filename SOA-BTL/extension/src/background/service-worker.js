import {ApiClientError, isJwtToken, jwtExpiresAtMs, normalizeBaseUrl, requestApi, publicError, validSessionId, validateApplicationToken} from './api-client.js';
import {createSettingsStore, publicState} from './storage/settings.js';
import {handlePortalMessage} from './portal.js';

export function isTrustedSidebar(sender, runtimeId) {
  if (sender?.id !== runtimeId || typeof sender.url !== 'string') return false;
  try {
    const url = new URL(sender.url);
    return url.protocol === 'chrome-extension:' && url.hostname === runtimeId
      && url.pathname === '/src/sidebar/index.html';
  } catch { return false; }
}

export function createMessageHandler({chromeApi, fetchImpl = globalThis.fetch, portalHandler, timeoutMs} = {}) {
  const store = createSettingsStore(chromeApi);
  const ready = store.restrictAccess();
  let connecting = null;
  let refreshing = null;
  let revision = 0;
  const pendingPortalSyncs = new Set();
  async function resolveCredentials(settings, {signal} = {}) {
    if (!settings.accessToken) return {token: settings.token, accessToken: null};
    const expMs = jwtExpiresAtMs(settings.accessToken);
    if (expMs !== null && expMs > Date.now() + 15_000) {
      return {token: settings.token, accessToken: settings.accessToken};
    }
    if (!settings.token || isJwtToken(settings.token)) {
      return {token: settings.token, accessToken: settings.accessToken};
    }
    if (!refreshing) {
      const snapshotRevision = revision;
      const baseUrl = settings.baseUrl;
      const sessionToken = settings.token;
      refreshing = (async () => {
        try {
          const refreshed = await requestApi(
            {path: '/client-sessions/current/token', method: 'POST'},
            {baseUrl, token: sessionToken, fetchImpl, timeoutMs, allowTokenRefresh: true, signal},
          );
          const nextJwt = typeof refreshed?.access_token === 'string' && isJwtToken(refreshed.access_token)
            ? validateApplicationToken(refreshed.access_token)
            : null;
          if (!nextJwt) throw new ApiClientError(502, 'APP_SESSION_INVALID', 'Backend không trả Bearer JWT hợp lệ.');
          await store.update(current => (
            revision === snapshotRevision && current.baseUrl === baseUrl && current.token === sessionToken
              ? {accessToken: nextJwt}
              : {}
          ));
          return {token: sessionToken, accessToken: nextJwt};
        } catch (error) {
          if (error instanceof ApiClientError && [404, 503].includes(error.status)) {
            await store.update(current => (
              revision === snapshotRevision && current.baseUrl === baseUrl && current.token === sessionToken
                ? {accessToken: null}
                : {}
            ));
            return {token: sessionToken, accessToken: null};
          }
          throw error;
        }
      })().finally(() => { refreshing = null; });
    }
    return refreshing;
  }
  const apiRequest = async (request, {signal} = {}) => {
    const settings = await store.read();
    const {token, accessToken} = await resolveCredentials(settings, {signal});
    return requestApi(request, {baseUrl: settings.baseUrl, token, accessToken, fetchImpl, timeoutMs, signal});
  };
  async function connect() {
    if (connecting) return connecting;
    connecting = (async () => {
      const before = await store.read();
      if (before.token) return publicState(before);
      const snapshotRevision = revision;
      const created = await requestApi({path: '/client-sessions', method: 'POST'}, {baseUrl: before.baseUrl, fetchImpl, timeoutMs, allowIdentity: true});
      if (!created || !validSessionId(created.client_session_id) || typeof created.expires_at !== 'string') throw new ApiClientError(502, 'APP_SESSION_INVALID', 'Backend không trả đủ thông tin phiên ứng dụng.');
      validateApplicationToken(created.session_token);
      const accessToken = typeof created.access_token === 'string' && isJwtToken(created.access_token)
        ? validateApplicationToken(created.access_token)
        : null;
      const next = await store.update(current => {
        if (revision !== snapshotRevision || current.baseUrl !== before.baseUrl || current.token) throw new ApiClientError(409, 'SETTINGS_CHANGED', 'Cấu hình đã thay đổi trong lúc kết nối. Hãy kiểm tra lại trạng thái.');
        return {token: created.session_token, accessToken, ownerId: created.client_session_id, expiresAt: created.expires_at, selectedSessionId: null};
      });
      return publicState(next);
    })();
    try { return await connecting; } finally { connecting = null; }
  }
  return async function handleMessage(message, sender) {
    if (!isTrustedSidebar(sender, chromeApi.runtime.id)) return {ok: false, error: {status: 403, error_code: 'EXTENSION_SENDER_DENIED', message: 'Yêu cầu phải đến từ sidebar của extension.', uncertain: false}};
    // An AI request can outlast MV3's idle window. Keep only this bounded,
    // user-triggered task alive; no timer remains after its response.
    const keepAlive = setInterval(() => {
      const ping = chromeApi.runtime.getPlatformInfo
        ? chromeApi.runtime.getPlatformInfo()
        : chromeApi.storage.local.get([]);
      Promise.resolve(ping).catch(() => {});
    }, 20_000);
    try {
      await ready;
      if (!message || typeof message !== 'object' || Array.isArray(message)) throw new ApiClientError(400, 'MESSAGE_INVALID', 'Message không hợp lệ.');
      let data;
      switch (message.type) {
        case 'GET_STATE': data = publicState(await store.read()); break;
        case 'CONNECT': data = await connect(); break;
        case 'CONFIGURE': {
          const baseUrl = normalizeBaseUrl(message.baseUrl);
          const tokenProvided = Object.hasOwn(message, 'token');
          const hasToken = tokenProvided && message.token !== '' && message.token !== null;
          const suppliedToken = hasToken ? validateApplicationToken(message.token) : null;
          revision += 1;
          data = publicState(await store.update(current => {
            const changed = current.baseUrl !== baseUrl || (tokenProvided && current.token !== suppliedToken);
            return {baseUrl, token: tokenProvided ? suppliedToken : changed ? null : current.token,
              accessToken: changed || tokenProvided ? null : current.accessToken,
              ownerId: changed ? null : current.ownerId, expiresAt: changed ? null : current.expiresAt,
              selectedSessionId: changed ? null : current.selectedSessionId};
          }));
          break;
        }
        case 'SELECT_SESSION': {
          if (message.sessionId !== null && !validSessionId(message.sessionId)) throw new ApiClientError(400, 'SESSION_ID_INVALID', 'Mã hội thoại không hợp lệ.');
          data = publicState(await store.update({selectedSessionId: message.sessionId})); break;
        }
        case 'API_REQUEST': data = await apiRequest(message.request); break;
        case 'PORTAL_READ': case 'PORTAL_SYNC': case 'PORTAL_FORGET': case 'PORTAL_READ_QUIZ': case 'PORTAL_READ_GRADES': {
          if (message.type === 'PORTAL_FORGET') for (const controller of pendingPortalSyncs) controller.abort();
          const handler = portalHandler || handlePortalMessage;
          const controller = message.type === 'PORTAL_SYNC' ? new AbortController() : null;
          if (controller) pendingPortalSyncs.add(controller);
          try {
            data = await handler(message, {apiRequest: controller ? request => apiRequest(request, {signal: controller.signal}) : apiRequest, chromeApi, signal:controller?.signal, fetchImpl});
          } finally { if (controller) pendingPortalSyncs.delete(controller); }
          break;
        }
        default: throw new ApiClientError(400, 'MESSAGE_UNSUPPORTED', 'Chức năng này chưa được hỗ trợ.');
      }
      return {ok: true, data};
    } catch (error) { return {ok: false, error: publicError(error)}; }
    finally { clearInterval(keepAlive); }
  };
}

export function installWorker(chromeApi = globalThis.chrome) {
  const handler = createMessageHandler({chromeApi});
  chromeApi.runtime.onMessage.addListener((message, sender, sendResponse) => {
    handler(message, sender).then(sendResponse, () => sendResponse({ok: false, error: publicError(null)}));
    return true;
  });
  const configurePanel = () => chromeApi.sidePanel.setPanelBehavior({openPanelOnActionClick: true}).catch(() => {});
  chromeApi.runtime.onInstalled.addListener(configurePanel);
  chromeApi.runtime.onStartup.addListener(configurePanel);
  configurePanel();
}

if (globalThis.chrome?.runtime?.onMessage && globalThis.chrome?.sidePanel) installWorker();
