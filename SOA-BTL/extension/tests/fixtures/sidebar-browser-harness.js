/* Exercises the shipped DOM and app module. No production code is changed or
 * exported for testing. The service-worker message boundary is the sole mock. */
(async () => {
  const ids = {
    owner: '10000000-0000-4000-8000-000000000001', course: '20000000-0000-4000-8000-000000000001',
    general: '20000000-0000-4000-8000-000000000002', doc: '30000000-0000-4000-8000-000000000001',
    chunk: '40000000-0000-4000-8000-000000000001',
  };
  const stamp = '2026-12-04T08:00:00Z';
  const unsafeText = '<img src=x onerror="parent.__injected=true"> & nội dung phải hiển thị nguyên văn';
  const citation = {document_id: ids.doc, chunk_id: ids.chunk, document_title: 'Bài giảng <script>không chạy</script>', location_label: 'Mục 2', quoted_snippet: unsafeText};
  const msg = (role, content, citations = []) => ({id: crypto.randomUUID(),role,content,citations,created_at:stamp,has_external_knowledge:false,external_knowledge_note:null,answer_status:role==='ASSISTANT'?'ANSWERED':null,message_type:'CHAT',is_partial_content:false,coverage_note:null});
  const config = {baseUrl:'http://127.0.0.1:8000/api/v1',hasToken:true,ownerId:ids.owner,selectedSessionId:ids.course,expiresAt:'2026-12-31T00:00:00Z'};
  const sessions = [
    {id:ids.course,mode:'COURSE_CONTEXT',course_id:'7040',course_name:'SOA',created_at:stamp},
    {id:ids.general,mode:'GENERAL',course_id:null,course_name:null,created_at:stamp},
  ];
  const histories = new Map([[ids.course,[msg('USER','Câu hỏi đã lưu'),msg('ASSISTANT',unsafeText,[citation])]], [ids.general,[msg('USER','Câu hỏi kiến thức chung'),msg('ASSISTANT','Câu trả lời chung đã lưu')]]]);
  const backend = {calls:[],postCount:0,historyGets:0,nextSendError:null,nextHistoryError:null,nextDocumentsError:null,portalResponse:null,newIdentity:false,rawMessages:histories};
  const consents = ['KNOWLEDGE_QA','KNOWLEDGE_SEARCH'].map(purpose=>({data_category:'COURSE_DOCUMENTS',purpose,is_granted:true,scope:{type:'SELECTED_COURSES',course_ids:['7040']}}));
  const success = data => structuredClone({ok:true,data});
  const failure = (status, error_code, message, uncertain = false) => ({ok:false,error:{status,error_code,message,uncertain}});
  window.__sidebarBackend = backend;
  window.__sidebarChrome = {runtime:{async sendMessage(message){
    backend.calls.push(structuredClone(message));
    switch(message.type){
      case'GET_STATE':return success(config);
      case'SELECT_SESSION':config.selectedSessionId=message.sessionId;return success(config);
      case'PORTAL_FORGET':return success({forgotten:true});
      case'PORTAL_READ':return backend.portalResponse ? success(backend.portalResponse) : failure(400,'PORTAL_READ_FAILED','No Portal fixture configured');
      case'CONFIGURE':
        config.baseUrl=message.baseUrl;
        if(Object.hasOwn(message,'token')){config.hasToken=!!message.token;config.ownerId=null;config.selectedSessionId=null;backend.newIdentity=true;}
        return success(config);
      case'CONNECT':if(!config.hasToken){config.hasToken=true;config.ownerId=crypto.randomUUID();config.selectedSessionId=null;backend.newIdentity=true;}return success(config);
      case'API_REQUEST':{
        const r=message.request,verb=r.method||'GET';
        if(r.path==='/chat/sessions'&&verb==='GET')return success(backend.newIdentity?[]:sessions.slice(r.query?.offset||0,(r.query?.offset||0)+(r.query?.limit||50)));
        if(r.path==='/chat/sessions'&&verb==='POST'){
          const created={id:crypto.randomUUID(),...r.body,course_id:r.body.course_id||null,course_name:r.body.course_name||null,created_at:stamp};sessions.unshift(created);histories.set(created.id,[]);return success(created);
        }
        const route=r.path.match(/^\/chat\/sessions\/([^/]+)\/messages$/);
        if(route&&verb==='GET'){
          backend.historyGets++;
          if(backend.nextHistoryError){const error=backend.nextHistoryError;backend.nextHistoryError=null;return error;}
          const values=histories.get(route[1])||[];return success(values.slice(r.query?.offset||0,(r.query?.offset||0)+(r.query?.limit||100)));
        }
        if(route&&verb==='POST'){
          backend.postCount++;const values=histories.get(route[1]);
          const answer=msg('ASSISTANT','Phản hồi backend cho: '+r.body.content,[citation]);
          values.push(msg('USER',r.body.content),answer);
          if(backend.nextSendError){const error=backend.nextSendError;backend.nextSendError=null;return error;}
          return success(answer);
        }
        if(r.path==='/documents'){
          if(backend.nextDocumentsError){const error=backend.nextDocumentsError;backend.nextDocumentsError=null;return error;}
          return success([{id:ids.doc,course_id:'7040',title:'Bài giảng HTTP',index_status:'INDEXED',is_partial_content:false,source_url:'https://portal.uet.vnu.edu.vn/courses/7040/files/10',created_at:stamp}]);
        }
        if(r.path==='/consents')return success(consents);
        if(r.path===`/documents/${ids.doc}/chunks/${ids.chunk}`)return success({document_id:ids.doc,chunk_id:ids.chunk,document_title:citation.document_title,location_label:'Mục 2',content:unsafeText,source_url:'https://portal.uet.vnu.edu.vn/courses/7040/files/10?download=1'});
        return failure(404,'FIXTURE_ROUTE_MISSING','Fixture missing route: '+verb+' '+r.path);
      }
      default:return failure(400,'FIXTURE_MESSAGE_MISSING','Fixture missing message: '+message.type);
    }
  }}};
  const results=[];
  const expect=(name,condition)=>{results.push({name,passed:!!condition});if(!condition)throw new Error(name);};
  const iframe=document.getElementById('sidebar');
  let doc;
  const $=selector=>doc.querySelector(selector);
  const click=selector=>{const el=$(selector);if(!el)throw new Error('Missing selector: '+selector);el.click();};
  const wait=async(predicate,label)=>{const deadline=performance.now()+5000;while(!predicate()){if(performance.now()>deadline)throw new Error('Timed out: '+label);await new Promise(resolve=>setTimeout(resolve,20));}};
  const fill=(selector,value)=>{const el=$(selector);el.value=value;el.dispatchEvent(new iframe.contentWindow.Event('input',{bubbles:true}));};
  const change=(selector,value)=>{const el=$(selector);el.value=value;el.dispatchEvent(new iframe.contentWindow.Event('change',{bubbles:true}));};
  const submit=selector=>$(selector).dispatchEvent(new iframe.contentWindow.Event('submit',{bubbles:true,cancelable:true}));
  const selectHistory=async id=>{click('[data-action="history"]');await wait(()=>$('#modal').open&&$('#modal-title').textContent==='Lịch sử hội thoại'&&$(`[data-session="${id}"]`),'visible history list');click(`[data-session="${id}"]`);await wait(()=>!$('#modal').open&&!$('.loading')&&!!$('.message-content'),'history selected');};
  try{
    const base=new URL('../../src/sidebar/',location.href).href;
    const html=await (await fetch(new URL('index.html',base))).text();
    iframe.srcdoc=html.replace('<head>','<head><base href="'+base+'"><script>window.chrome=parent.__sidebarChrome;window.confirm=()=>true;<\/script>');
    await new Promise(resolve=>iframe.addEventListener('load',resolve,{once:true}));
    doc=iframe.contentDocument;
    await wait(()=>!!$('.message-content')&&!$('.loading'),'initial backend restore');
    expect('restore saved course conversation',config.selectedSessionId===ids.course&&$('.message-content').textContent===unsafeText);
    expect('initial history loaded from backend',backend.historyGets>0);
    expect('assistant content rendered as plain text',!$('.message-content img')&&!window.__injected);
    click('.citation summary');
    expect('citation snapshot is preserved',$('.citation blockquote').textContent===unsafeText&&!$('.citation img'));
    click('[data-chunk]');await wait(()=>!!$('.chunk-text'),'source chunk');
    expect('citation chunk fetched by document and chunk ID',backend.calls.some(c=>c.request?.path===`/documents/${ids.doc}/chunks/${ids.chunk}`));
    expect('chunk content remains text',$('.chunk-text').textContent===unsafeText&&!$('.chunk-text img')&&!window.__injected);
    expect('source link drops query credentials',$('#modal-body a').href==='https://portal.uet.vnu.edu.vn/courses/7040/files/10');
    click('[data-action="close"]');
    change('#feature','documents');
    const source=$('[data-select-document]');source.checked=true;source.dispatchEvent(new iframe.contentWindow.Event('change',{bubbles:true}));
    click('[data-action="ask-documents"]');await wait(()=>!$('#modal').open&&$('#feature').value==='chat'&&!$('.loading'),'new course chat');
    fill('#question','Câu hỏi mới từ UI');const beforeGet=backend.historyGets;submit('#chat-form');
    await wait(()=>backend.postCount===1&&$('.message-content')?.textContent.includes('Câu hỏi mới từ UI')&&!$('#question').disabled,'chat send');
    expect('send uses selected backend document IDs',backend.calls.some(c=>c.request?.method==='POST'&&c.request?.path.endsWith('/messages')&&c.request.body.document_ids?.[0]===ids.doc));
    expect('successful send reloads persisted USER and ASSISTANT',backend.historyGets>beforeGet&&doc.querySelectorAll('.bubble').length===1&&doc.querySelectorAll('.answer').length===1&&$('#question').value==='');
    const current=config.selectedSessionId;
    backend.nextSendError=failure(0,'API_NETWORK_ERROR','network interrupted',true);
    fill('#question','Có thể đã lưu ở backend');submit('#chat-form');
    await wait(()=>$('#error').textContent.includes('Chưa xác định')&&!$('#question').disabled,'uncertain send');
    const posts=backend.postCount;click('#send');
    expect('uncertain mutation does not silently retry',backend.postCount===posts&&$('#send').disabled&&$('#question').value==='Có thể đã lưu ở backend');
    click('[data-action="reload"]');await wait(()=>!$('.loading')&&doc.querySelectorAll('.answer').length===2,'reload after uncertainty');
    expect('reload recovers possibly committed question exactly once',histories.get(current).filter(m=>m.role==='USER'&&m.content==='Có thể đã lưu ở backend').length===1&&!$('#send').disabled);
    await selectHistory(ids.general);
    expect('history reopening preserves GENERAL mode',$('[data-mode="GENERAL"]').getAttribute('aria-pressed')==='true');
    fill('#question','Câu chung không kèm tài liệu');submit('#chat-form');await wait(()=>$('#question').value===''&&!$('#question').disabled,'general send');
    const generalPost=backend.calls.filter(c=>c.request?.path===`/chat/sessions/${ids.general}/messages`&&c.request.method==='POST').at(-1);
    expect('GENERAL request omits document_ids',!Object.hasOwn(generalPost.request.body,'document_ids'));
    await selectHistory(ids.course);
    backend.nextHistoryError=failure(403,'CHAT_ACCESS_DENIED','revoked');click('[data-action="reload"]');
    await wait(()=>$('#error').textContent.includes('không còn quyền'),'revoked source');
    expect('403 hides restricted messages and citations',!$('.message-content')&&!$('.citation'));
    await selectHistory(ids.course);
    const connects=backend.calls.filter(c=>c.type==='CONNECT').length;
    backend.nextHistoryError=failure(401,'INVALID_SESSION','expired');click('[data-action="reload"]');
    await wait(()=>$('#error').textContent.includes('hết hạn'),'expired session');
    expect('401 hides content without replacing identity',!$('.message-content')&&backend.calls.filter(c=>c.type==='CONNECT').length===connects&&config.selectedSessionId===ids.course);
    change('#feature','settings');fill('#session-token','existing-application-token-fixture-123456');submit('#settings-form');
    await wait(()=>$('#feature').value==='chat'&&$('#notice').textContent.includes('Kết nối thành công'),'import new identity');
    expect('identity change clears old visible history',!$('.message-content')&&!$('.citation')&&backend.calls.some(c=>c.type==='PORTAL_FORGET'));
    change('#feature','settings');click('[data-action="reset-identity"]');
    await wait(()=>$('#feature').value==='chat'&&config.ownerId!==null&&config.ownerId!==ids.owner,'new identity');
    expect('new identity requires explicit reset action',backend.calls.some(c=>c.type==='CONFIGURE'&&c.token==='')&&!$('.message-content'));
    iframe.style.width='320px';
    await new Promise(resolve=>setTimeout(resolve,30));
    expect('chat fits 320px sidebar',doc.documentElement.scrollWidth<=doc.documentElement.clientWidth+1);
    change('#feature','settings');expect('settings fits 320px sidebar',doc.documentElement.scrollWidth<=doc.documentElement.clientWidth+1);
    backend.portalResponse={courseId:'7040',courseName:'SOA',pageTitle:'Course Modules',url:'https://portal.uet.vnu.edu.vn/courses/7040',sections:[],documents:[{externalDocId:'256123',title:'Bài giảng từ Modules.pdf',url:'https://portal.uet.vnu.edu.vn/courses/7040/files/256123'}],warnings:[unsafeText]};
    backend.nextDocumentsError=failure(503,'SERVICE_UNAVAILABLE','Backend chưa xác minh quyền môn học.');
    click('[data-action="read"]');
    await wait(()=>$('#feature').value==='documents'&&!!$('[data-sync]')&&$('#error').textContent.includes('Backend chưa xác minh')&&!$('[data-action="read"]').disabled,'local Portal read despite backend error');
    expect('local Portal documents remain visible when backend refresh fails',$('[data-sync]')?.closest('.doc-row').textContent.includes('Bài giảng từ Modules.pdf'));
    expect('Portal resolver warnings are visible and escaped',[...doc.querySelectorAll('.scope')].some(el=>el.textContent===unsafeText)&&!$('#view img')&&!window.__injected);
    expect('manual read ends its loading indicator after backend failure',$('[data-action="read"]').textContent==='Đọc trang');
  }catch(error){results.push({passed:false,error:error.stack||String(error),diagnostics:doc?{modalOpen:$('#modal')?.open,modalTitle:$('#modal-title')?.textContent,loading:[...doc.querySelectorAll('.loading')].map(el=>el.textContent),messageCount:doc.querySelectorAll('.message-content').length,error:$('#error')?.textContent,notice:$('#notice')?.textContent,selectedSessionId:config.selectedSessionId,lastRequests:backend.calls.slice(-10).map(c=>({type:c.type,path:c.request?.path,method:c.request?.method,sessionId:c.sessionId}))}:null});}
  window.sidebarTestResults=results;
  document.getElementById('sidebar-test-results').textContent=JSON.stringify(results,null,2);
})();
