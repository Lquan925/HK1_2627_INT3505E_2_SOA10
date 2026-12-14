import exec from 'k6/execution';
import http from 'k6/http';
import { sleep } from 'k6';
import { Counter, Rate, Trend } from 'k6/metrics';

const BASE_URL = (__ENV.BASE_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const API = `${BASE_URL}/api/v1`;
const PROFILE = __ENV.PROFILE || 'mixed';
const AUTH_MODE = __ENV.AUTH_MODE || 'bearer';
const VUS = Number(__ENV.VUS || (PROFILE === 'onboarding' ? 1 : 4));
const WARMUP_SECONDS = Number(__ENV.WARMUP_SECONDS || 10);
const MEASURE_SECONDS = Number(__ENV.MEASURE_SECONDS || 60);
const THINK_SECONDS = Number(__ENV.THINK_SECONDS || (PROFILE === 'onboarding' ? 4 : 0.8));
const COURSE = 'SOA-PERF';

if (!['mixed', 'onboarding'].includes(PROFILE)) throw new Error('PROFILE must be mixed or onboarding');
if (!['bearer', 'opaque'].includes(AUTH_MODE)) throw new Error('AUTH_MODE must be bearer or opaque');
if (!Number.isInteger(VUS) || VUS < 1) throw new Error('VUS must be a positive integer');
if (!Number.isInteger(WARMUP_SECONDS) || WARMUP_SECONDS < 0) throw new Error('WARMUP_SECONDS must be a non-negative integer');
if (!Number.isInteger(MEASURE_SECONDS) || MEASURE_SECONDS < 1) throw new Error('MEASURE_SECONDS must be a positive integer');
if (!Number.isFinite(THINK_SECONDS) || THINK_SECONDS < 0) throw new Error('THINK_SECONDS must be non-negative');

const consent = {
  data_category: 'COURSE_DOCUMENTS',
  purpose: 'KNOWLEDGE_SEARCH',
  is_granted: true,
  scope: { type: 'SELECTED_COURSES', course_ids: [COURSE] },
};
const goal = {
  course_id: COURSE,
  scope_type: 'COURSE_FINAL',
  target_score: 8.5,
  max_scale: 10,
  grading_rule: 'WEIGHTED_AVERAGE',
  data_source: 'MANUAL',
};
const calculation = {
  components: [
    { name: 'Giữa kỳ', weight_percent: 40, earned_score: 8.5, max_score: 10, is_completed: true, data_source: 'MANUAL' },
    { name: 'Cuối kỳ', weight_percent: 60, earned_score: null, max_score: 10, is_completed: false, data_source: 'MANUAL' },
  ],
};

const operationNames = ['create_session', 'get_consents', 'put_consent', 'calculate_grade', 'list_documents'];
const metrics = {};
for (const operation of ['all', ...operationNames]) {
  metrics[operation] = {
    latency: new Trend(`load_${operation}_latency`, true),
    successLatency: new Trend(`load_${operation}_success_latency`, true),
    requests: new Counter(`load_${operation}_requests`),
    errors: new Counter(`load_${operation}_errors`),
    limited: new Counter(`load_${operation}_429`),
    failures: new Rate(`load_${operation}_failed`),
  };
}

export const options = {
  scenarios: {
    workload: {
      executor: 'constant-vus',
      vus: VUS,
      duration: `${WARMUP_SECONDS + MEASURE_SECONDS}s`,
      gracefulStop: '10s',
    },
  },
  setupTimeout: '120s',
  summaryTrendStats: ['p(50)', 'p(95)', 'max'],
  thresholds: { load_all_failed: ['rate<0.01'] },
};

function request(method, path, operation, { token, payload, phase = 'workload' } = {}) {
  const headers = { Accept: 'application/json' };
  if (token) {
    if (AUTH_MODE === 'bearer') headers.Authorization = `Bearer ${token}`;
    else headers['X-Session-Token'] = token;
  }
  if (payload) headers['Content-Type'] = 'application/json';
  if (phase === 'measure') {
    headers['X-Request-ID'] = `perf-measure-${exec.vu.idInTest}-${exec.vu.iterationInScenario}`;
  }
  return http.request(method, `${API}${path}`, payload ? JSON.stringify(payload) : null, {
    headers,
    redirects: 0,
    timeout: '10s',
    tags: { name: operation, phase },
  });
}

function body(response) {
  try {
    return response.json();
  } catch (_) {
    return null;
  }
}

function requireSetup(response, expected, operation) {
  const payload = body(response);
  if (response.status !== expected || !payload) {
    throw new Error(`${operation} setup expected HTTP ${expected}, got ${response.status} (${payload?.error_code || 'no error code'})`);
  }
  return payload;
}

function applicationToken(session) {
  return AUTH_MODE === 'bearer' ? session?.access_token : session?.session_token;
}

export function setup() {
  if (PROFILE === 'onboarding') return [];

  const sessions = [];
  for (let i = 0; i < VUS; i++) {
    const created = requireSetup(request('POST', '/client-sessions', 'setup_session', { phase: 'setup' }), 201, 'create session');
    const token = applicationToken(created);
    if (!token) throw new Error(`setup did not receive a ${AUTH_MODE} token for the application session`);
    requireSetup(request('PUT', '/consents', 'setup_consent', { token, payload: consent, phase: 'setup' }), 200, 'grant consent');
    const createdGoal = requireSetup(request('POST', '/grade-goals', 'setup_goal', { token, payload: goal, phase: 'setup' }), 201, 'create grade goal');
    if (!createdGoal.id) throw new Error('setup grade goal ID is missing');
    requireSetup(request('POST', `/grade-goals/${createdGoal.id}/calculate`, 'setup_calculate', {
      token, payload: calculation, phase: 'setup',
    }), 200, 'calculate grade');
    sessions.push({ token, goalId: createdGoal.id });
  }
  return sessions;
}

const operations = [
  {
    name: 'get_consents', method: 'GET', path: () => '/consents',
    valid: (data) => Array.isArray(data) && data.some((item) => item?.purpose === consent.purpose && item.is_granted === true),
  },
  {
    name: 'put_consent', method: 'PUT', path: () => '/consents', payload: consent,
    valid: (data) => data?.purpose === consent.purpose && data.is_granted === true,
  },
  {
    name: 'calculate_grade', method: 'POST', path: (session) => `/grade-goals/${session.goalId}/calculate`, payload: calculation,
    valid: (data) => data?.is_feasible === true && data.required_avg_remaining_score === 8.5,
  },
  {
    name: 'list_documents', method: 'GET', path: () => `/documents?course_id=${COURSE}&limit=20`,
    valid: (data) => Array.isArray(data),
  },
];

function record(operation, response, passed) {
  for (const key of ['all', operation]) {
    const metric = metrics[key];
    metric.latency.add(response.timings.duration);
    metric.requests.add(1);
    metric.failures.add(!passed);
    if (passed) metric.successLatency.add(response.timings.duration);
    metric.errors.add(passed ? 0 : 1);
    metric.limited.add(response.status === 429 ? 1 : 0);
  }
}

export default function (sessions) {
  const elapsed = Date.now() - exec.scenario.startTime;
  const measured = elapsed >= WARMUP_SECONDS * 1000 && elapsed < (WARMUP_SECONDS + MEASURE_SECONDS) * 1000;
  const phase = measured ? 'measure' : 'warmup';

  if (PROFILE === 'onboarding') {
    const response = request('POST', '/client-sessions', 'create_session', { phase });
    if (measured) record('create_session', response, response.status === 201 && !!applicationToken(body(response)));
  } else {
    const session = sessions[exec.vu.idInTest - 1];
    const index = (exec.vu.iterationInScenario + exec.vu.idInTest - 1) % operations.length;
    const operation = operations[index];
    const response = request(operation.method, operation.path(session), operation.name, {
      token: session.token, payload: operation.payload, phase,
    });
    if (measured) record(operation.name, response, response.status === 200 && operation.valid(body(response)));
  }
  if (THINK_SECONDS > 0) sleep(THINK_SECONDS);
}

export function handleSummary(data) {
  const rows = {};
  for (const name of ['all', ...operationNames]) {
    const count = data.metrics[`load_${name}_requests`]?.values?.count;
    if (!count) continue;
    const trend = data.metrics[`load_${name}_latency`].values;
    const successful = data.metrics[`load_${name}_success_latency`]?.values;
    const errors = data.metrics[`load_${name}_errors`].values.count;
    rows[name] = {
      requests: count,
      p50_ms: trend['p(50)'],
      p95_ms: trend['p(95)'],
      max_ms: trend.max,
      requests_per_second: count / MEASURE_SECONDS,
      errors,
      error_rate: data.metrics[`load_${name}_failed`].values.rate,
      http_429: data.metrics[`load_${name}_429`].values.count,
      successful_requests_per_second: (count - errors) / MEASURE_SECONDS,
      successful_p50_ms: successful?.['p(50)'] ?? null,
      successful_p95_ms: successful?.['p(95)'] ?? null,
    };
  }
  const report = {
    profile: PROFILE,
    auth_mode: AUTH_MODE,
    vus: VUS,
    warmup_seconds: WARMUP_SECONDS,
    measurement_seconds: MEASURE_SECONDS,
    think_seconds: THINK_SECONDS,
    operations: rows,
  };
  const result = { stdout: `${JSON.stringify(report, null, 2)}\n` };
  if (__ENV.SUMMARY_PATH) result[__ENV.SUMMARY_PATH] = `${JSON.stringify(report, null, 2)}\n`;
  return result;
}
