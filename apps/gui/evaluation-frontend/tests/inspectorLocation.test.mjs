import test from 'node:test';
import assert from 'node:assert/strict';
import { attemptParams, locateAttempt, searchNodes } from '../src/components/inspectorLocation.ts';

const a = { task_id: 'P53 / gene?', sample_index: 0, attempt_id: 'attempt:2', execution_id: 'exec:a' };
test('attempt links survive reserved characters and reordered rows', () => {
  const p = new URLSearchParams(attemptParams(a).toString());
  assert.equal(locateAttempt([{...a,execution_id:'other'},a],p),1);
  assert.equal(locateAttempt([a,{...a,execution_id:'other'}],p),0);
  assert.equal(locateAttempt([a,a],p),-1);
  assert.equal(locateAttempt([{...a,execution_id:'other'}],p),-1);
  p.delete('wf_execution');
  assert.equal(locateAttempt([a],p),-1);
});
test('search inspects exact content, identities and kinds without merging equal text', () => {
  const nodes = [
    {id:'call:a',type:'behavior',kind:'tool_call',label:'database',content:{error:'invalid_train_comparison'}},
    {id:'call:b',type:'behavior',kind:'tool_call',label:'database',content:{error:'invalid_train_comparison'}},
    {id:'page',type:'data',kind:'supplied_observation',label:'page',content:'USP10'}];
  assert.equal(searchNodes(nodes,'INVALID_TRAIN_COMPARISON','').length,2);
  assert.equal(searchNodes(nodes,'USP10','supplied_observation')[0].id,'page');
  assert.equal(searchNodes(nodes,'USP10','tool_call').length,0);
  assert.equal(searchNodes(nodes,'call:a','')[0].id,'call:a');
  assert.equal(searchNodes(nodes,'  ','').length,3);
});
