import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {canvasLayout,canvasLinks,NODE_WIDTH,NODE_HEIGHT} from '../src/components/workflowCanvas.ts';
const n=(id,kind='model_response',type='behavior')=>({id,kind,type,label:id});
const e=(source,target,kind='produces',derivation)=>({source,target,kind,derivation});
test('real workflow stays a compact action canvas, with missing cross-round links absent',()=>{
 const g=JSON.parse(readFileSync(new URL('./fixtures/terminal-openclaw-round-graph.json',import.meta.url),'utf8'));
 const before=JSON.stringify(g);const view=canvasLayout(g.nodes,g.edges,3);
 assert.equal(view.rounds,12);assert.equal(view.tools,11);assert.equal(view.missing,11);
 assert.equal(view.nodes.filter(n=>n.kind==='model_response').length,12);
 assert.ok(view.nodes.every(n=>n.type==='behavior'||n.id==='output'));
 assert.equal(view.links.filter(e=>e.source.includes(':call:')&&view.nodes.find(n=>n.id===e.target)?.kind==='model_response').length,0);
 assert.equal(view.links.filter(e=>view.nodes.find(n=>n.id===e.source)?.kind==='model_response'&&e.target.includes(':call:')).length,11);
 for(const group of view.groups.filter(g=>g.id!=='other-actions')){
  const pos=view.positions.get(group.id);assert.ok(pos.x>=group.x&&pos.x+NODE_WIDTH<=group.x+group.width);
  assert.ok(pos.y>=group.y&&pos.y+NODE_HEIGHT<=group.y+group.height);
 }
 assert.equal(JSON.stringify(g),before);
});
test('payload projection retains recorded and derived paths separately',()=>{
 const nodes=[n('a'),n('b','tool_call'),n('data','argument','data'),n('derived','argument','data')];
 const links=canvasLinks(nodes,[e('a','data'),e('data','b','consumes'),e('a','derived','produces','protocol_derived'),e('derived','b','consumes')],new Set(['a','b']));
 assert.equal(links.length,2);assert.deepEqual(links.map(l=>l.derived).sort(),[false,true]);assert.ok(links.every(l=>l.collapsed));
});
test('projection stops at visible actions and never creates a sequential shortcut',()=>{
 const nodes=[n('a'),n('b'),n('c')];const links=canvasLinks(nodes,[e('a','b','control'),e('b','c','control')],new Set(['a','b','c']));
 assert.deepEqual(links.map(l=>[l.source,l.target]),[['a','b'],['b','c']]);
});
test('ownership and hidden workflow roots cannot invent data flow',()=>{
 const nodes=[n('a'),n('b'),n('workflow')];
 const links=canvasLinks(nodes,[e('a','b','contains'),e('a','workflow','control'),e('workflow','b','control')],new Set(['a','b']));assert.equal(links.length,0);
});
test('explicit receiving context gives a tool-to-model link; cycles terminate',()=>{
 const nodes=[n('tool','tool_call'),n('result','message','data'),n('request','model_request'),n('reply')];
 const links=canvasLinks(nodes,[e('tool','result'),e('result','request','consumes'),e('request','result','control'),e('request','reply','produces','protocol_derived')],new Set(['tool','reply']));
 assert.deepEqual(links,[{source:'tool',target:'reply',derived:true,collapsed:true}]);
});
test('unowned tools and verification remain accessible, including without model replies',()=>{
 const view=canvasLayout([n('t','tool_call'),n('v','verification'),n('output','answer','data')],[],1);
 assert.equal(view.rounds,0);assert.ok(view.ungrouped.has('t'));assert.deepEqual(view.nodes.map(n=>n.id),['t','v','output']);assert.equal(view.links.length,0);
});

// Constructed contract examples, not evidence of a real multi-agent acceptance run.
test('agent lanes use explicit identities and preserve child tool ownership',()=>{
 const a={...n('m1'),agent_id:'session-a/solver',agent_label:'solver'};
 const b={...n('m2'),agent_id:'session-b/reviewer',agent_label:'reviewer'};
 const view=canvasLayout([a,n('tool','tool_call'),b,n('output','answer','data')],[e('m1','tool','contains')],3);
 assert.equal(view.mode,'agents');assert.equal(view.knownAgents.length,2);
 assert.equal(view.owners.get('tool'),'session-a/solver');assert.equal(view.owners.has('output'),false);
 assert.equal(view.positions.get('m1').x,view.positions.get('tool').x);
 assert.notEqual(view.positions.get('m1').y,view.positions.get('tool').y);
 assert.notEqual(view.positions.get('m1').y,view.positions.get('m2').y);
 assert.equal(view.links.length,0);
});
test('repeated role names in distinct sessions remain separate lanes',()=>{
 const view=canvasLayout([{...n('a'),agent_id:'one/solver',agent_label:'solver'},{...n('b'),agent_id:'two/solver',agent_label:'solver'}],[],3);
 assert.equal(view.knownAgents.length,2);assert.equal(view.groups.length,2);
});
test('conflicting owners and message order cannot assign an agent',()=>{
 const view=canvasLayout([{...n('a'),agent_id:'one'},{...n('b'),agent_id:'two'},n('t','tool_call')],[e('a','t','contains'),e('b','t','contains')],2);
 assert.equal(view.owners.has('t'),false);assert.ok(view.groups.some(g=>g.id==='agent:unknown'));
});
test('agent identity does not fabricate information-transfer links',()=>{
 const view=canvasLayout([{...n('a'),agent_id:'one'},{...n('b'),agent_id:'two'}],[],2);
 assert.equal(view.mode,'agents');assert.equal(view.links.length,0);
 assert.equal(canvasLayout(view.nodes,[],2,'rounds').mode,'rounds');
});


test('real delegation uses send-process-return-aggregate dependency columns',()=>{
 const g=JSON.parse(readFileSync(new URL('./fixtures/real-native-multiagent.json',import.meta.url)));
 const before=JSON.stringify(g);
 for(const nodes of [g.nodes,[...g.nodes].reverse()]){
  const v=canvasLayout(nodes,g.edges,3);
  const aggregate=v.nodes.find(n=>v.aggregates.has(n.id));
  assert.ok(aggregate);assert.equal(v.aggregates.get(aggregate.id),2);
  const children=[];
  for(const agent of ['solver-a','solver-b']){
   const send=v.nodes.find(n=>n.label==='Send to '+agent);
   const process=v.nodes.find(n=>n.kind==='model_response'&&n.agent_label===agent);
   const receive=v.nodes.find(n=>n.label==='Return from '+agent);
   children.push(process);
   assert.ok(v.positions.get(send.id).x<v.positions.get(process.id).x);
   assert.ok(v.positions.get(process.id).x<v.positions.get(receive.id).x);
   assert.ok(v.positions.get(receive.id).x<v.positions.get(aggregate.id).x);
  }
  assert.equal(v.positions.get(children[0].id).x,v.positions.get(children[1].id).x);
  assert.ok(v.unknownInputs.has('output'));
  assert.ok(!v.links.some(l=>l.target==='output'));
  assert.deepEqual(v.links,canvasLinks(nodes,g.edges,new Set(v.nodes.map(n=>n.id))));
  for(const a of v.nodes)for(const b of v.nodes){
   if(a.id===b.id||v.owners.get(a.id)!==v.owners.get(b.id))continue;
   const p=v.positions.get(a.id),q=v.positions.get(b.id);
   assert.ok(Math.abs(p.x-q.x)>=NODE_WIDTH||Math.abs(p.y-q.y)>=NODE_HEIGHT);
  }
 }
 assert.equal(JSON.stringify(g),before);
});

test('cyclic evidence is marked Unknown without invented ordering or edges',()=>{
 const nodes=[{...n('a'),agent_id:'one'},{...n('b'),agent_id:'two'}];
 const edges=[e('a','b','control'),e('b','a','control')];
 const v=canvasLayout(nodes,edges,2);
 assert.equal(v.missing,2);assert.ok(v.unknownInputs.has('a')&&v.unknownInputs.has('b'));
 assert.equal(v.links.length,2);
});
