import test from 'node:test';
import assert from 'node:assert/strict';
import {requestPortalFileAccess} from '../../src/sidebar/features/documents/file-permissions.js';
const manifest={optional_host_permissions:['https://s3.evgcloud.net/*']};
test('stale manifest reports reload and never requests an undeclared permission',async()=>{
  let requested=false;
  await assert.rejects(requestPortalFileAccess({runtime:{getManifest:()=>({})},permissions:{request:()=>{requested=true;}}}),{error_code:'EXTENSION_RELOAD_REQUIRED'});
  assert.equal(requested,false);
});
test('optional permission is requested synchronously in the original user gesture',async()=>{
  let requested=false;
  const result=requestPortalFileAccess({runtime:{getManifest:()=>manifest},permissions:{request:()=>{requested=true;return Promise.resolve(true);}}});
  assert.equal(requested,true);
  assert.equal(await result,true);
});
test('Chrome manifest errors are actionable and denial stays denied',async()=>{
  await assert.rejects(requestPortalFileAccess({runtime:{getManifest:()=>manifest},permissions:{request:async()=>{throw Error('Only permissions specified in the manifest may be requested.');}}}),{error_code:'EXTENSION_RELOAD_REQUIRED'});
  assert.equal(await requestPortalFileAccess({runtime:{getManifest:()=>manifest},permissions:{request:async()=>false}}),false);
});
