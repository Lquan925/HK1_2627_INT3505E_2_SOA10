import test from 'node:test';
import assert from 'node:assert/strict';
import {downloadPortalPdf, validPdfDestination} from '../../src/background/pdf-download.js';

const storageUrl = 'https://s3.evgcloud.net/uet/account_1/attachments/123/slides.pdf?X-Amz-Signature=private';
const chromeApi = {permissions:{contains:async()=>true}};
const args = {courseId:'7040',fileId:'123',maximumBytes:20,chromeApi};
function response(body, url=storageUrl) {
  const result = new Response(body,{headers:{'content-type':'application/pdf'}});
  Object.defineProperty(result,'url',{value:url});return result;
}
test('PDF destination is bound to the actual Portal storage host and selected file',()=>{
  assert.equal(validPdfDestination(storageUrl,'7040','123'),true);
  assert.equal(validPdfDestination('https://s3.evgcloud.net/uet/account_1/attachments/456/shared.pdf','6870','123'),true);
  assert.equal(validPdfDestination('https://portal.uet.vnu.edu.vn/courses/999/files/123/download','6870','123'),false);
  for (const url of ['https://evil.test/uet/account_1/attachments/123/a.pdf','https://s3.evgcloud.net/other/attachments/123/a.pdf','https://user:pass@s3.evgcloud.net/uet/account_1/attachments/123/a.pdf','http://s3.evgcloud.net/uet/account_1/attachments/123/a.pdf']) {
    assert.equal(validPdfDestination(url,'7040','123'),false,url);
  }
});
test('shared storage attachment still starts at the selected course and logical file',async()=>{
  const file=await downloadPortalPdf({...args,courseId:'6870',fetchImpl:async(url)=>{
    assert.equal(url,'https://portal.uet.vnu.edu.vn/courses/6870/files/123/download');
    return response('%PDF- shared','https://s3.evgcloud.net/uet/account_1/attachments/456/shared.pdf');
  }});
  assert.equal(atob(file.base64),'%PDF- shared');
});
test('CDN download requires optional permission and never transmits application auth',async()=>{
  let called=false;
  await assert.rejects(downloadPortalPdf({...args,chromeApi:{permissions:{contains:async()=>false}},fetchImpl:async()=>{called=true;}}),{error_code:'PORTAL_FILE_HOST_PERMISSION_REQUIRED'});
  assert.equal(called,false);
  const file=await downloadPortalPdf({...args,fetchImpl:async(url,options)=>{
    assert.equal(url,'https://portal.uet.vnu.edu.vn/courses/7040/files/123/download');
    assert.deepEqual(options.headers,{Accept:'application/pdf'});
    return response('%PDF- sample');
  }});
  assert.equal(atob(file.base64),'%PDF- sample');
  assert.equal(JSON.stringify(file).includes('private'),false);
});
test('CDN response validates final identity, size and PDF bytes before upload',async()=>{
  await assert.rejects(downloadPortalPdf({...args,fetchImpl:async()=>response('%PDF-','https://evil.test/a.pdf')}),{error_code:'PORTAL_FILE_INVALID'});
  await assert.rejects(downloadPortalPdf({...args,fetchImpl:async()=>response('%PDF-'+'x'.repeat(21))}),{error_code:'DOCUMENT_TOO_LARGE'});
  await assert.rejects(downloadPortalPdf({...args,fetchImpl:async()=>response('not a pdf')}),{error_code:'PORTAL_NOT_PDF'});
});
