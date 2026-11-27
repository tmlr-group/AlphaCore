import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { evidenceGaps, nodeTitles, toolEvidence } from '../src/components/graphPresentation.ts';
const fixture = JSON.parse(readFileSync(new URL('./fixtures/terminal-openclaw-tool-graph.json', import.meta.url), 'utf8'));
test('repeated gap occurrences merge without hiding distinct diagnostics', () => {
  const gaps = evidenceGaps([...Array(12).fill('native_zero_usage_unavailable'), 'verifier_duration_unavailable', 'new_format: detail']);
  assert.equal(gaps.length, 3);
  assert.equal(gaps[0].count, 12);
  assert.equal(gaps[0].label, 'Per-call token usage unavailable');
  assert.equal(gaps[2].label, 'new_format: detail');
});
test('captured OpenClaw tool shows its exact arguments and returned text', () => {
  const before = JSON.stringify(fixture);
  const tool = fixture.nodes.find(n => n.kind === 'tool_call');
  const evidence = toolEvidence(tool, fixture.nodes, fixture.edges);
  assert.equal(evidence.inputs[0].content.command, 'ls -la /app/');
  assert.ok(evidence.outputs[0].content[0].text.includes('main.db-wal'));
  const titles = nodeTitles(fixture.nodes, fixture.edges);
  assert.equal(titles.get(tool.id), 'Tool: exec #1');
  assert.equal(titles.get(evidence.inputs[0].id), 'exec arguments #1');
  assert.equal(titles.get(evidence.outputs[0].id), 'exec return #1');
  assert.equal(JSON.stringify(fixture), before);
});
test('ownership or message proximity never supplies missing tool evidence', () => {
  const tool = fixture.nodes.find(n => n.kind === 'tool_call');
  const evidence = toolEvidence(tool, fixture.nodes, [{ source: tool.id, target: fixture.nodes[2].id, kind: 'contains' }]);
  assert.deepEqual(evidence.inputs, []); assert.deepEqual(evidence.outputs, []);
});
test('repeated tools have distinct display names without changing IDs', () => {
  const nodes = [1,2].map(i => ({ id: `call:${i}`, type:'behavior', kind:'tool_call', label:'exec' }));
  assert.deepEqual([...nodeTitles(nodes,[])], [['call:1','Tool: exec #1'],['call:2','Tool: exec #2']]);
});
test('shared or ambiguous input is not labeled as one tools arguments', () => {
  const nodes = [{id:'a',type:'behavior',kind:'tool_call',label:'first'},{id:'b',type:'behavior',kind:'tool_call',label:'second'},{id:'data',type:'data',label:'Shared input'}];
  const edges = ['a','b'].map(target=>({source:'data',target,kind:'consumes'}));
  assert.equal(nodeTitles(nodes,edges).get('data'), 'Shared input');
  assert.equal(toolEvidence(nodes[0],nodes,[{...edges[0],derivation:'protocol_derived'}]).derived, true);
});

test('data records do not shift behavior numbering', () => {
  const nodes = [{id:'data',type:'data',kind:'tool_result',label:'Output'}, {id:'behavior',type:'behavior',kind:'tool_result',label:'tool: tool_result'}];
  assert.equal(nodeTitles(nodes,[]).get('behavior'),'Tool feedback #1');
});
