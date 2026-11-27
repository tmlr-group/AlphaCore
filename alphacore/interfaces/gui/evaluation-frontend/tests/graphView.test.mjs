import test from 'node:test';
import assert from 'node:assert/strict';
import { foldGraph } from '../src/components/graphView.ts';
const n = id => ({ id, type: 'behavior', label: id });
const edge = (source, target, kind) => ({ source, target, kind });
test('folding retains boundary dependencies and does not mutate evidence', () => {
  const nodes = ['stage', 'a', 'data', 'b', 'outside'].map(n);
  const edges = [edge('stage', 'a', 'contains'), edge('stage', 'b', 'contains'), edge('a', 'data', 'produces'), edge('data', 'b', 'consumes'), edge('data', 'outside', 'consumes')];
  const before = JSON.stringify({ nodes, edges });
  const folded = foldGraph(nodes, edges, ['stage']);
  assert.deepEqual(folded.nodes.map(n => n.id), ['stage', 'outside']);
  assert.ok(folded.edges.some(e => e.source === 'stage' && e.target === 'outside' && e.kind === 'consumes' && e.collapsed));
  assert.equal(folded.anchor('data'), 'stage');
  assert.equal(JSON.stringify({ nodes, edges }), before);
});
test('nested folding resolves the visible outer group regardless of selection order', () => {
  const nodes = ['outer', 'inner', 'child', 'consumer'].map(n);
  const edges = [edge('outer', 'inner', 'contains'), edge('inner', 'child', 'contains'), edge('child', 'consumer', 'control')];
  for (const groups of [['outer', 'inner'], ['inner', 'outer']]) {
    const view = foldGraph(nodes, edges, groups);
    assert.equal(view.anchor('child'), 'outer');
    assert.ok(view.edges.some(e => e.source === 'outer' && e.target === 'consumer'));
  }
});
test('expanding keeps original identities and dependency kinds', () => {
  const nodes = ['a', 'b'].map(n), edges = [edge('a', 'b', 'control')];
  const view = foldGraph(nodes, edges, []);
  assert.deepEqual(view.nodes, nodes);
  assert.equal(view.edges[0].kind, 'control');
  assert.equal(view.anchor('a'), 'a');
});


test('folding preserves recorded versus protocol-derived boundary evidence', () => {
  const nodes = [{ id: 'g', type: 'behavior', label: 'group' }, { id: 'a', type: 'behavior', label: 'child' }, { id: 'z', type: 'behavior', label: 'consumer' }];
  const edges = [{ source: 'g', target: 'a', kind: 'contains' }, { source: 'a', target: 'z', kind: 'consumes' }, { source: 'a', target: 'z', kind: 'consumes', derivation: 'protocol_derived' }];
  const folded = foldGraph(nodes, edges, ['g']);
  assert.equal(folded.edges.length, 2);
  assert.equal(folded.edges.filter(e => e.derivation === 'protocol_derived').length, 1);
  assert.ok(folded.edges.every(e => e.count === 1));
});
