import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {callTree} from '../src/components/callTree.ts';
import {aggregateCanvas} from '../src/components/aggregateCanvas.ts';
import {canvasLayout} from '../src/components/workflowCanvas.ts';
const real=JSON.parse(readFileSync(new URL('./fixtures/real-native-multiagent.json',import.meta.url),'utf8'));
const n=(id,kind='model_response',agent)=>({id,kind,type:'behavior',label:'same step',...(agent?{agent_id:agent}:{})});
const edge=(source,target,kind='contains',derivation)=>({source,target,kind,derivation});
test('real call tree retains tool-to-child nesting and keeps outcome ownership Unknown',()=>{
 const before=JSON.stringify(real);const tree=callTree(real.nodes,real.edges);
 for(const child of real.nodes.filter(n=>n.kind==='model_response'&&['solver-a','solver-b'].includes(n.agent_label))){
  const parent=tree.parents.get(child.id);
  assert.equal(real.nodes.find(n=>n.id===parent).kind,'tool_call');
  assert.ok(real.edges.some(e=>e.kind==='contains'&&e.source===parent&&e.target===child.id));
 }
 assert.equal(tree.parents.has('output'),false);assert.ok(tree.unknown.has('output'));
 assert.equal(JSON.stringify(real),before);
});
test('ownership tree ignores temporal, data and derived containment guesses',()=>{
 const nodes=[{...n('workflow'),kind:'workflow'},n('a'),n('b'),n('c')];
 const tree=callTree(nodes,[edge('workflow','a','produces'),edge('a','b','control'),edge('workflow','c','contains','protocol_derived')]);
 for(const id of ['a','b','c']){assert.equal(tree.parents.has(id),false);assert.ok(tree.unknown.has(id));}
});
test('ambiguous ownership stays Unknown; duplicate identical ownership is not ambiguous',()=>{
 const tree=callTree([n('a'),n('b'),n('c'),n('d')],[edge('a','c'),edge('b','c'),edge('a','d'),edge('a','d')]);
 assert.ok(tree.unknown.has('c'));assert.equal(tree.parents.get('d'),'a');
});
test('cyclic ownership cannot hide nodes in a recursive tree',()=>{
 const tree=callTree([n('a'),n('b'),n('c')],[edge('a','b'),edge('b','a'),edge('b','c')]);
 assert.equal(tree.parents.has('a'),false);assert.equal(tree.parents.has('b'),false);
 assert.ok(tree.unknown.has('a'));assert.ok(tree.unknown.has('b'));assert.equal(tree.parents.get('c'),'b');
});
test('real aggregation preserves every original operation and agent identity',()=>{
 const base=canvasLayout(real.nodes,real.edges,3),before=JSON.stringify(real);
 const compact=aggregateCanvas(base);
 assert.equal(base.nodes.length,11);assert.equal(compact.nodes.length,9);
 assert.deepEqual([...compact.members.values()].flat().sort(),base.nodes.map(n=>n.id).sort());
 for(const ids of compact.members.values()){
  if(ids.length>1)assert.equal(new Set(ids.map(id=>base.owners.get(id))).size,1);
 }
 const children=base.nodes.filter(n=>['solver-a','solver-b'].includes(n.agent_label));
 assert.notEqual(compact.anchors.get(children[0].id),compact.anchors.get(children[1].id));
 assert.equal(JSON.stringify(real),before);
});
test('aggregation conserves projected evidence counts and recorded/derived distinctions',()=>{
 const base=canvasLayout(real.nodes,real.edges,3),compact=aggregateCanvas(base);
 assert.equal(compact.links.reduce((total,e)=>total+e.count,0),base.links.length);
 for(const link of compact.links){
  assert.equal(link.count,base.links.filter(e=>compact.anchors.get(e.source)===link.source&&compact.anchors.get(e.target)===link.target&&e.derived===link.derived).length);
 }
 assert.ok(compact.links.some(a=>compact.links.some(b=>a.source===b.source&&a.target===b.target&&a.derived!==b.derived)));
 assert.ok(compact.unknownInputs.has('output'));assert.equal(compact.links.some(e=>e.target==='output'),false);
});
test('aggregate nodes are display groups, with no invented usage or duration',()=>{
 const compact=aggregateCanvas(canvasLayout(real.nodes,real.edges,3));
 for(const node of compact.nodes.filter(n=>compact.members.get(n.id).length>1)){
  assert.equal(node.token_usage,undefined);assert.equal(node.duration_sec,undefined);
  assert.equal(node.content,undefined);
 }
});
test('unknown actors are not merged by matching operation labels',()=>{
 const nodes=[n('a','model_response','agent-a'),n('b','model_response','agent-b'),n('u1'),n('u2')];
 const compact=aggregateCanvas(canvasLayout(nodes,[],3));
 assert.equal(compact.anchors.get('u1'),'u1');assert.equal(compact.anchors.get('u2'),'u2');
});
test('internal aggregate relationships remain visible instead of disappearing',()=>{
 const nodes=[n('a','model_response','agent-a'),n('b','model_response','agent-a')];
 const compact=aggregateCanvas(canvasLayout(nodes,[edge('a','b','control')],3,'agents'));
 assert.equal(compact.nodes.length,1);assert.equal(compact.links.length,1);
 assert.equal(compact.links[0].source,compact.links[0].target);assert.equal(compact.links[0].count,1);
});

test('aggregate link does not hide a direct dependency behind a collapsed path',()=>{
 const a=n('a','model_response','one'),b=n('b','model_response','one'),tool={...n('t','tool_call','one'),label:'tool'};
 const payload={id:'payload',kind:'message',type:'data',label:'payload'};
 const base=canvasLayout([a,b,tool,payload],[edge('a','t','control'),edge('b','payload','produces'),edge('payload','t','consumes')],3,'agents');
 const compact=aggregateCanvas(base);
 const link=compact.links.find(e=>e.target==='t');
 assert.equal(link.count,2);assert.equal(link.collapsed,false);
});
test('call tree does not substitute a provider request for a native response',()=>{
 const request=n('provider','model_request','one'),response=n('reply','model_response','one');
 const tree=callTree([request,response],[edge('provider','reply','produces')]);
 assert.equal(tree.nodes.some(n=>n.id==='provider'),false);
 assert.equal(tree.nodes.some(n=>n.id==='reply'),true);
});
