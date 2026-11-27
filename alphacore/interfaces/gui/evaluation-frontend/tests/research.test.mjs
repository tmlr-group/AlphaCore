import assert from 'node:assert/strict';
import test from 'node:test';
import { emptyReview, defaultRubric, sequenceGraph, textAnchor } from '../src/research/model.ts';
import { measureNode, truncateLabel, MAX_LABEL_LENGTH } from '../src/research/measureNode.ts';

test('typed empty values preserve absence', () => {
  const review = emptyReview(defaultRubric);
  assert.equal(review.values.effect.state, 'missing');
  assert.equal(review.correction, null);
});

test('anchors convert browser UTF-16 offsets to Unicode code points', () => {
  assert.deepEqual(textAnchor('😀 invalid result', 3, 10), { field: 'raw_output', start: 2, end: 9, quote: 'invalid' });
  assert.equal(textAnchor('abc', 0, 0), null);
});

test('sequence retains identical text calls and separates explicit correlation', () => {
  const step = { role: 'assistant', content: 'same' };
  const graph = sequenceGraph([step, step, { role: 'assistant', tool_calls: [{ id: 'call' }] }, { role: 'tool', tool_results: [{ id: 'call' }] }]);
  assert.equal(graph.nodes.length, 4);
  assert.equal(graph.edges.filter(e => e.kind === 'sequence').length, 3);
  assert.deepEqual(graph.edges.filter(e => e.kind === 'call_return'), [{ source: '2', target: '3', kind: 'call_return' }]);
});

test('ambiguous repeated call IDs never invent a correlation', () => {
  const graph = sequenceGraph([{ tool_calls: [{ id: 'same' }] }, { tool_calls: [{ id: 'same' }] }, { tool_results: [{ id: 'same' }] }]);
  assert.equal(graph.edges.filter(e => e.kind === 'call_return').length, 0);
});

test('extracted Langfuse node sizing retains compact readable bounds', () => {
  assert.equal(measureNode({ label: '' }).width, 96);
  const label = 'Very long tool call name '.repeat(10);
  assert.equal(truncateLabel(label).length <= MAX_LABEL_LENGTH, true);
  assert.equal(truncateLabel(label).endsWith('…'), true);
  assert.equal(measureNode({ label }).height, 34);
  assert.equal(measureNode({ label }, 6).width > measureNode({ label }).width, true);
});

test('anchors preserve exact CRLF source text despite textarea normalization', () => {
  assert.deepEqual(textAnchor('a\r\ninvalid comparison', 2, 9), { field: 'raw_output', start: 3, end: 10, quote: 'invalid' });
});
