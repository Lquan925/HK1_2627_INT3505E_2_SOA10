import test from 'node:test';
import assert from 'node:assert/strict';
import { buildCalculateBody } from '../../src/sidebar/features/grade-planning/model.js';
import { buildQuizReviewBody } from '../../src/sidebar/features/quiz-review/model.js';
import { buildAnalysisBody } from '../../src/sidebar/features/recommendations/model.js';

test('grade planning request builder handles completed and remaining components', () => {
  const payload = buildCalculateBody([
    { name: 'Quiz 1', weight_percent: '40', max_score: '10', is_completed: true, earned_score: '8.5', data_source: 'PORTAL' },
    { name: 'Final', weight_percent: 60, max_score: 10, is_completed: false, earned_score: '9', data_source: 'MANUAL' },
  ]);
  assert.deepEqual(payload.components, [
    { name: 'Quiz 1', weight_percent: 40, max_score: 10, is_completed: true, earned_score: 8.5, data_source: 'PORTAL' },
    { name: 'Final', weight_percent: 60, max_score: 10, is_completed: false, earned_score: null, data_source: 'MANUAL' },
  ]);
});

test('quiz review and learning analysis builders preserve source and optional fields', () => {
  const qr = buildQuizReviewBody({
    external_quiz_id: 'q-1',
    quiz_title: 'Midterm',
    data_source: 'MANUAL',
    is_complete_attempt: true,
    portal_official_score: '',
    portal_max_score: null,
    items: [{
      question_number: '1',
      question_type: 'ESSAY',
      question_text: 'REST là gì?',
      student_answer: 'Kiến trúc tài nguyên.',
      correct_answer_or_rubric: '  ',
      official_points: '0.5',
      max_points: '1',
    }],
  }, 'INT3306');
  assert.equal(qr.course_id, 'INT3306');
  assert.equal(qr.items[0].correct_answer_or_rubric, null);

  const analysis = buildAnalysisBody({
    focus_topic: 'OpenAPI',
    useStoredOnly: false,
    evidence: [{
      external_quiz_id: 'q-1',
      question_number: 1,
      topic_name: 'REST',
      question_text: 'Mã 422?',
      student_answer: 'Lỗi syntax',
      official_points: 0,
      max_points: 1,
      data_source: 'MANUAL',
    }],
  }, 'INT3306', ['doc-1']);
  assert.equal(analysis.focus_topic, 'OpenAPI');
  assert.deepEqual(analysis.document_ids, ['doc-1']);
  assert.equal(analysis.evidence.length, 1);
});
