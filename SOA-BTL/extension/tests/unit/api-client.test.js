import test from 'node:test';
import assert from 'node:assert/strict';
import {buildApiRequest, normalizeBaseUrl, requestApi, ApiClientError, publicError} from '../../src/background/api-client.js';

const token = 'application-secret-token-1234567890';
const id = '5b26983c-529c-4d80-8d1a-40e6de045966';
const json = (body, status = 200) => new Response(JSON.stringify(body), {status, headers: {'content-type': 'application/json'}});

test('base URL restricts protocol, host, port, path and credentials', () => {
  assert.equal(normalizeBaseUrl('http://localhost:8001/api/v1/'), 'http://localhost:8001/api/v1');
  for (const url of ['https://example.com/api/v1', 'http://localhost:8080/api/v1', 'http://127.0.0.1.evil.test:8000/api/v1', 'http://user:pass@localhost:8000/api/v1', 'http://localhost:8000/api/v1?x=1', 'http://localhost:8000/docs/']) assert.throws(() => normalizeBaseUrl(url), ApiClientError);
});

test('API route allowlist rejects arbitrary paths, query injection and unsupported methods', () => {
  for (const request of [
    {path: 'https://example.com'}, {path: '/chat/sessions?token=bad'},
    {path: '/chat/sessions/../client-sessions'}, {path: '/client-sessions', method: 'POST'},
    {path: '/chat/sessions', method: 'DELETE'}, {path: '/documents', query: {token}},
    {path: '/chat/sessions', query: {mode: ['GENERAL', 'GENERAL']}},
  ]) assert.throws(() => buildApiRequest(undefined, request), ApiClientError);
  assert.equal(buildApiRequest(undefined, {path: `/chat/sessions/${id}/messages`, query: {limit: 50, offset: 0}}).method, 'GET');
});

test('document_ids are encoded as repeated query values, not comma joined', () => {
  const request = buildApiRequest(undefined, {path: '/documents/search', query: {query: 'REST & HTTP', document_ids: [id, id], course_id: '7040'}});
  const url = new URL(request.url);
  assert.deepEqual(url.searchParams.getAll('document_ids'), [id, id]);
  assert.equal(url.searchParams.get('query'), 'REST & HTTP');
});

test('authenticated API transport attaches only app token and avoids cookies, cache and redirects', async () => {
  let captured;
  const data = await requestApi({path: `/chat/sessions/${id}/messages`, method: 'POST', body: {content: 'Câu hỏi'}}, {
    token, fetchImpl: async (url, options) => { captured = {url, options}; return json({role: 'ASSISTANT', content: 'Trả lời'}); },
  });
  assert.equal(data.content, 'Trả lời');
  assert.equal(captured.options.headers['X-Session-Token'], token);
  assert.equal(captured.options.headers['Content-Type'], 'application/json');
  assert.equal(captured.options.credentials, 'omit');
  assert.equal(captured.options.redirect, 'error');
  assert.equal(captured.options.cache, 'no-store');
  assert.equal(captured.url.includes(token), false);
  assert.equal(captured.options.body.includes(token), false);
});

test('missing app identity is rejected before network access', async () => {
  let called = false;
  await assert.rejects(requestApi({path: '/chat/sessions'}, {fetchImpl: async () => { called = true; }}), error => error.error_code === 'APP_SESSION_REQUIRED');
  assert.equal(called, false);
});

test('HTTP 401 is returned without retry and token is redacted from error message', async () => {
  let count = 0;
  await assert.rejects(requestApi({path: '/chat/sessions'}, {token, fetchImpl: async () => { count++; return json({error_code: 'INVALID_SESSION', message: 'Sai token '+token}, 401); }}), error => {
    assert.equal(error.status, 401);
    assert.equal(error.error_code, 'INVALID_SESSION');
    assert.equal(error.message.includes(token), false);
    return true;
  });
  assert.equal(count, 1);
});

test('mutation network errors are uncertain and never automatically retried', async () => {
  let count = 0;
  await assert.rejects(requestApi({path: '/chat/sessions', method: 'POST', body: {mode: 'GENERAL'}}, {token, fetchImpl: async () => {count++; throw new Error('socket '+token);}}), error => error.error_code === 'API_NETWORK_ERROR' && error.uncertain && !error.message.includes(token));
  assert.equal(count, 1);
  await assert.rejects(requestApi({path: '/chat/sessions'}, {token, fetchImpl: async () => { throw new Error('offline'); }}), error => !error.uncertain);
});

test('deadline aborts request and marks a possibly committed POST as uncertain', async () => {
  const fetchImpl = async (_url, {signal}) => new Promise((_, reject) => signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))));
  await assert.rejects(requestApi({path: '/chat/sessions', method: 'POST', body: {mode: 'GENERAL'}}, {token, timeoutMs: 5, fetchImpl}), error => error.error_code === 'API_TIMEOUT' && error.uncertain);
});

test('multipart upload preserves browser boundary instead of sending JSON headers', async () => {
  const body = new FormData(); body.set('file', new Blob(['%PDF'], {type: 'application/pdf'}), 'lecture.pdf');
  await requestApi({path: '/documents/sync', method: 'POST', body}, {token, fetchImpl: async (_url, options) => {
    assert.equal(options.body, body);
    assert.equal(options.headers['Content-Type'], undefined);
    assert.equal(options.headers['X-Session-Token'], token);
    return json({id});
  }});
});

test('unexpected HTML response is actionable and mutation uncertainty is preserved', async () => {
  await assert.rejects(requestApi({path: '/chat/sessions', method: 'POST', body: {mode: 'GENERAL'}}, {token, fetchImpl: async () => new Response('<html>Not found</html>', {headers: {'content-type': 'text/html'}})}), error => error.error_code === 'API_RESPONSE_INVALID' && error.uncertain);
  assert.equal(publicError(new Error('secret '+token)).message.includes(token), false);
});

test('an externally revoked operation is cancelled before any network access', async () => {
  const controller=new AbortController();controller.abort();let calls=0;
  await assert.rejects(requestApi({path:'/documents/sync',method:'POST',body:{}},{token,signal:controller.signal,fetchImpl:async()=>{calls++;return json({});}}),error=>error.error_code==='API_CANCELLED'&&!error.uncertain);
  assert.equal(calls,0);
});

test('grade planning, quiz review, comment suggestion and learning analysis routes are allowlisted', () => {
  assert.equal(buildApiRequest(undefined, {path: '/grade-goals', query: {course_id: '7040', limit: 20, offset: 0}}).method, 'GET');
  assert.equal(buildApiRequest(undefined, {path: `/grade-goals/${id}`, method: 'PATCH', body: {target_score: 8.5}}).method, 'PATCH');
  assert.equal(buildApiRequest(undefined, {path: `/grade-goals/${id}/calculate`, method: 'POST', body: {components: []}}).method, 'POST');
  assert.equal(buildApiRequest(undefined, {path: '/quiz-reviews', method: 'POST', body: {}}).method, 'POST');
  assert.equal(buildApiRequest(undefined, {path: `/quiz-reviews/${id}/comment-suggestions`, method: 'POST', body: {}}).method, 'POST');
  assert.equal(buildApiRequest(undefined, {path: '/learning-analyses', method: 'POST', body: {}}).method, 'POST');
  assert.equal(buildApiRequest(undefined, {path: `/learning-analyses/${id}`}).method, 'GET');
});

test('Bearer JWT transport uses Authorization header, blocks unprivileged refresh route and redacts JWT', async () => {
  const jwt = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI1YjI2OTgzYy01MjljLTRkODAtOGQxYS00MGU2ZGUwNDU5NjYiLCJleHAiOjE5OTk5OTk5OTl9.signature_part_123';
  assert.throws(() => buildApiRequest(undefined, {path: '/client-sessions/current/token', method: 'POST'}), ApiClientError);
  assert.equal(buildApiRequest(undefined, {path: '/client-sessions/current/token', method: 'POST'}, {allowTokenRefresh: true}).tokenRefresh, true);

  let captured;
  await requestApi({path: '/consents'}, {
    token, accessToken: jwt,
    fetchImpl: async (_url, options) => { captured = options; return json([]); },
  });
  assert.equal(captured.headers['Authorization'], `Bearer ${jwt}`);
  assert.equal(captured.headers['X-Session-Token'], undefined);

  await assert.rejects(
    requestApi({path: '/consents'}, {
      token, accessToken: jwt,
      fetchImpl: async () => json({error_code: 'UNAUTHORIZED', message: `Leaked ${jwt}`}, 401),
    }),
    error => error.status === 401 && !error.message.includes(jwt),
  );
});
