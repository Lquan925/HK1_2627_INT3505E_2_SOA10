import {DEFAULT_BASE_URL} from '../api-client.js';

export const SETTINGS_KEY = 'studymate.settings.v1';
const defaults = () => ({baseUrl: DEFAULT_BASE_URL, token: null, accessToken: null, ownerId: null, expiresAt: null, selectedSessionId: null});

export function createSettingsStore(chromeApi) {
  let queue = Promise.resolve();
  async function read() {
    const stored = (await chromeApi.storage.local.get(SETTINGS_KEY))[SETTINGS_KEY];
    return {...defaults(), ...(stored && typeof stored === 'object' ? stored : {})};
  }
  async function update(change) {
    const pending = queue.then(async () => {
      const previous = await read();
      const next = {...previous, ...(typeof change === 'function' ? await change(previous) : change)};
      await chromeApi.storage.local.set({[SETTINGS_KEY]: next});
      return next;
    });
    queue = pending.catch(() => {});
    return pending;
  }
  async function restrictAccess() {
    if (chromeApi.storage.local.setAccessLevel) await chromeApi.storage.local.setAccessLevel({accessLevel: 'TRUSTED_CONTEXTS'});
    if (chromeApi.storage.session?.setAccessLevel) await chromeApi.storage.session.setAccessLevel({accessLevel: 'TRUSTED_CONTEXTS'});
  }
  return {read, update, restrictAccess};
}

export function publicState(settings) {
  return {
    baseUrl: settings.baseUrl,
    hasToken: Boolean(settings.token),
    ownerId: settings.ownerId || null,
    selectedSessionId: settings.selectedSessionId || null,
    expiresAt: settings.expiresAt || null,
  };
}
