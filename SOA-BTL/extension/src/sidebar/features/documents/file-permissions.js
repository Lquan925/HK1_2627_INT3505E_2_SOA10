const FILE_HOST = 'https://s3.evgcloud.net/*';
const reloadError = () => ({error_code:'EXTENSION_RELOAD_REQUIRED', message:'Chrome chưa nạp quyền tải PDF của bản mới. Vào chrome://extensions, bấm Tải lại UET StudyMate, mở lại sidebar rồi đồng bộ file.'});

// Invoke directly during the confirm button's click, before any await, so Chrome
// retains the user gesture required for an optional permission prompt.
export function requestPortalFileAccess(chromeApi) {
  if (!chromeApi?.permissions) return Promise.resolve(true);
  const manifest = chromeApi.runtime?.getManifest?.();
  if (manifest && ![...(manifest.optional_host_permissions || []), ...(manifest.host_permissions || [])].includes(FILE_HOST)) {
    return Promise.reject(reloadError());
  }
  try {
    return Promise.resolve(chromeApi.permissions.request({origins:[FILE_HOST]})).catch(error => {
      if (/Only permissions|manifest/i.test(String(error?.message || error))) throw reloadError();
      throw {error_code:'PORTAL_FILE_PERMISSION_FAILED', message:'Chrome chưa cấp được quyền tải PDF. Hãy thử lại và chọn Cho phép trong hộp thoại của Chrome.'};
    });
  } catch (error) {
    return Promise.reject(/Only permissions|manifest/i.test(String(error?.message || error)) ? reloadError() : error);
  }
}
