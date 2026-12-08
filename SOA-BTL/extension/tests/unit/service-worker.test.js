import test from 'node:test';
import assert from 'node:assert/strict';
import {createMessageHandler, isTrustedSidebar} from '../../src/background/service-worker.js';

const runtimeId = 'a'.repeat(32);
const sender = {id: runtimeId, url: `chrome-extension://${runtimeId}/src/sidebar/index.html`};
const id = '5b26983c-529c-4d80-8d1a-40e6de045966';
const token = 'app-session-token-abcdefghijklmnopqrstuvwxyz';
const json = (body, status = 200) => new Response(JSON.stringify(body), {status, headers: {'content-type':'application/json'}});
function fixture(fetchImpl, portalHandler) {
  const data = {};
  const levels = [];
  const area = {get: async key => ({[key]: structuredClone(data[key])}), set: async values => Object.assign(data, structuredClone(values)), setAccessLevel: async value => levels.push(value)};
  const chromeApi = {runtime: {id: runtimeId}, storage: {local: area, session: {setAccessLevel: area.setAccessLevel}}};
  return {handler:createMessageHandler({chromeApi, fetchImpl, portalHandler}), chromeApi, data, levels};
}

test('only exact own sidebar URL is trusted, never Portal content or other extension', async () => {
  assert.equal(isTrustedSidebar(sender,runtimeId),true);
  for(const bad of [{id:runtimeId,url:'https://portal.uet.vnu.edu.vn/courses/7040'}, {id:'b'.repeat(32),url:sender.url},{id:runtimeId,url:`chrome-extension://${runtimeId}/src/other.html`}]) assert.equal(isTrustedSidebar(bad,runtimeId),false);
  let calls=0; const {handler}=fixture(async()=>{calls++;return json({});});
  const result=await handler({type:'CONNECT'},{id:runtimeId,url:'https://portal.uet.vnu.edu.vn/'});
  assert.equal(result.error.status,403);assert.equal(calls,0);
});

test('CONNECT creates identity once, persists private token and exposes redacted state', async () => {
  let calls=0;
  const {handler,levels}=fixture(async (_url,options)=>{calls++;assert.equal(options.headers['X-Session-Token'],undefined);return json({client_session_id:id,session_token:token,expires_at:'2026-12-31T00:00:00+00:00'},201);});
  const [first,second]=await Promise.all([handler({type:'CONNECT'},sender),handler({type:'CONNECT'},sender)]);
  assert.deepEqual(first,second);assert.equal(calls,1);assert.equal(first.data.hasToken,true);assert.equal(first.data.ownerId,id);
  assert.equal(JSON.stringify(first).includes(token),false);
  await handler({type:'CONNECT'},sender);assert.equal(calls,1);
  assert.equal(levels.length,2);assert.ok(levels.every(level=>level.accessLevel==='TRUSTED_CONTEXTS'));
});

test('imported token has unknown owner, survives restarts and is attached only inside worker', async () => {
  const fetchImpl=async (_url,options)=>{assert.equal(options.headers['X-Session-Token'],token);return json([]);};
  const {handler,chromeApi}=fixture(fetchImpl);
  const settings=await handler({type:'CONFIGURE',baseUrl:'http://localhost:8001/api/v1',token},sender);
  assert.equal(settings.data.ownerId,null);assert.equal(settings.data.hasToken,true);assert.equal(JSON.stringify(settings).includes(token),false);
  const response=await handler({type:'API_REQUEST',request:{path:'/chat/sessions'}},sender);
  assert.deepEqual(response,{ok:true,data:[]});
  await handler({type:'SELECT_SESSION',sessionId:id},sender);
  const restarted=createMessageHandler({chromeApi,fetchImpl});
  const restored=(await restarted({type:'GET_STATE'},sender)).data;
  assert.equal(restored.hasToken,true);assert.equal(restored.selectedSessionId,id);
  assert.deepEqual(await restarted({type:'API_REQUEST',request:{path:'/chat/sessions'}},sender),{ok:true,data:[]});
});

test('a delayed identity response cannot overwrite newly configured credentials', async () => {
  let release,started;
  const start=new Promise(resolve=>{started=resolve;});
  const pending=new Promise(resolve=>{release=resolve;});
  const {handler}=fixture(async()=>{started();await pending;return json({client_session_id:id,session_token:token,expires_at:'2026-12-31T00:00:00Z'},201);});
  const connection=handler({type:'CONNECT'},sender);
  await start;
  const replacement='replacement-app-token-abcdefghijklmnopqrstuvwxyz';
  await handler({type:'CONFIGURE',baseUrl:'http://localhost:8001/api/v1',token:replacement},sender);
  release();
  assert.equal((await connection).error.error_code,'SETTINGS_CHANGED');
  const state=(await handler({type:'GET_STATE'},sender)).data;
  assert.equal(state.baseUrl,'http://localhost:8001/api/v1');assert.equal(state.ownerId,null);assert.equal(state.hasToken,true);
});

test('switching backend clears identity and selection; explicit blank token clears identity', async () => {
  const {handler}=fixture(async()=>json({}));
  await handler({type:'CONFIGURE',baseUrl:'http://localhost:8000/api/v1',token},sender);
  await handler({type:'SELECT_SESSION',sessionId:id},sender);
  let state=(await handler({type:'CONFIGURE',baseUrl:'http://localhost:8001/api/v1'},sender)).data;
  assert.equal(state.hasToken,false);assert.equal(state.selectedSessionId,null);
  await handler({type:'CONFIGURE',baseUrl:'http://localhost:8001/api/v1',token},sender);
  state=(await handler({type:'CONFIGURE',baseUrl:'http://localhost:8001/api/v1',token:''},sender)).data;
  assert.equal(state.hasToken,false);
});

test('HTTP 401 never creates replacement identity or loses selected history', async () => {
  let count=0;const {handler}=fixture(async()=>{count++;return json({error_code:'INVALID_SESSION',message:'Phiên hết hạn'},401);});
  await handler({type:'CONFIGURE',baseUrl:'http://localhost:8000/api/v1',token},sender);
  await handler({type:'SELECT_SESSION',sessionId:id},sender);
  const result=await handler({type:'API_REQUEST',request:{path:'/chat/sessions'}},sender);
  assert.equal(result.error.status,401);assert.equal(count,1);
  const state=(await handler({type:'GET_STATE'},sender)).data;
  assert.equal(state.hasToken,true);assert.equal(state.selectedSessionId,id);
});

test('Portal bridge receives authenticated API helper, never token', async () => {
  let passed;
  const {handler}=fixture(async (_url,options)=>{assert.equal(options.headers['X-Session-Token'],token);return json([]);},async(message,context)=>{passed={message,context};return context.apiRequest({path:'/documents'});});
  await handler({type:'CONFIGURE',baseUrl:'http://localhost:8000/api/v1',token},sender);
  const result=await handler({type:'PORTAL_READ',consent:true},sender);
  assert.equal(result.ok,true);assert.equal(passed.context.token,undefined);assert.equal(passed.message.consent,true);
});

test('invalid session selection and unknown messages are structured errors', async () => {
  const {handler}=fixture(async()=>json({}));
  assert.equal((await handler({type:'SELECT_SESSION',sessionId:'bad'},sender)).error.error_code,'SESSION_ID_INVALID');
  assert.equal((await handler({type:'UNKNOWN'},sender)).error.error_code,'MESSAGE_UNSUPPORTED');
});

test('forgetting Portal aborts in-flight backend upload and reports uncertain mutation', async () => {
  let started;const start=new Promise(resolve=>{started=resolve;});
  const fetchImpl=async(_url,{signal})=>new Promise((_,reject)=>{started();signal.addEventListener('abort',()=>reject(new DOMException('aborted','AbortError')));});
  const portalHandler=async(message,{apiRequest})=>message.type==='PORTAL_SYNC'?apiRequest({path:'/documents/sync',method:'POST',body:{raw_text:'chosen data'}}):{forgotten:true};
  const {handler}=fixture(fetchImpl,portalHandler);
  await handler({type:'CONFIGURE',baseUrl:'http://localhost:8000/api/v1',token},sender);
  const syncing=handler({type:'PORTAL_SYNC',consent:true},sender);await start;
  assert.equal((await handler({type:'PORTAL_FORGET'},sender)).ok,true);
  const result=await syncing;assert.equal(result.error.error_code,'API_CANCELLED');assert.equal(result.error.uncertain,true);
});

function makeJwt(expSeconds) {
  const b64 = obj => btoa(JSON.stringify(obj)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  return `${b64({alg: 'HS256', typ: 'JWT'})}.${b64({sub: id, iss: 'ai-student-assistant', exp: expSeconds})}.test_signature_123456`;
}

test('CONNECT uses Bearer JWT and proactively refreshes expired access_token once with session_token', async () => {
  const expiredJwt = makeJwt(Math.floor(Date.now() / 1000) - 10);
  const freshJwt = makeJwt(Math.floor(Date.now() / 1000) + 900);
  let refreshCalls = 0;
  const seenAuth = [];
  const {handler} = fixture(async (url, options) => {
    if (url.endsWith('/client-sessions') && options.method === 'POST') {
      return json({client_session_id: id, session_token: token, access_token: expiredJwt, token_type: 'Bearer', expires_at: '2026-12-31T00:00:00Z'}, 201);
    }
    if (url.endsWith('/client-sessions/current/token')) {
      refreshCalls += 1;
      assert.equal(options.headers['X-Session-Token'], token);
      assert.equal(options.headers['Authorization'], undefined);
      return json({client_session_id: id, access_token: freshJwt, token_type: 'Bearer', expires_at: '2026-12-31T00:15:00Z'}, 200);
    }
    seenAuth.push(options.headers['Authorization']);
    assert.equal(options.headers['X-Session-Token'], undefined);
    return json([]);
  });

  const connected = await handler({type: 'CONNECT'}, sender);
  assert.equal(connected.ok, true);
  assert.equal(JSON.stringify(connected).includes(expiredJwt), false);

  const [r1, r2] = await Promise.all([
    handler({type: 'API_REQUEST', request: {path: '/consents'}}, sender),
    handler({type: 'API_REQUEST', request: {path: '/documents'}}, sender),
  ]);
  assert.equal(r1.ok, true);
  assert.equal(r2.ok, true);
  assert.equal(refreshCalls, 1);
  assert.deepEqual(seenAuth, [`Bearer ${freshJwt}`, `Bearer ${freshJwt}`]);
});
