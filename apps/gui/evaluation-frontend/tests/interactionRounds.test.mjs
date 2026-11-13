import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {interactionRounds} from '../src/components/interactionRounds.ts';
const n=(id,kind)=>({id,kind,type:'behavior',label:id});
const d=id=>({id,type:'data',kind:'message',label:id});
const e=(source,target,kind,derivation)=>({source,target,kind,derivation});
test('captured native workflow has 12 reply groups and 11 explicitly linked tools',()=>{
 const graph=JSON.parse(readFileSync(new URL('./fixtures/terminal-openclaw-round-graph.json',import.meta.url),'utf8'));
 const before=JSON.stringify(graph);const view=interactionRounds(graph.nodes,graph.edges);
 assert.equal(view.rounds.length,12);assert.equal(view.rounds.reduce((s,r)=>s+r.tools.length,0),11);
 assert.equal(view.ungrouped.length,0);assert.ok(view.rounds.slice(1).every(r=>r.previous==='unavailable'));
 assert.ok(view.rounds.slice(0,11).every(r=>r.tools[0].link==='recorded'));
 assert.ok(view.other.some(n=>n.kind==='verification'));assert.equal(JSON.stringify(graph),before);
});
test('adjacent tools without ownership stay ungrouped',()=>{
 const view=interactionRounds([n('m','model_response'),n('t','tool_call')],[]);
 assert.equal(view.rounds[0].tools.length,0);assert.equal(view.ungrouped[0].id,'t');
});
test('explicit ownership is not an argument dependency',()=>{
 const view=interactionRounds([n('m','model_response'),n('t','tool_call')],[e('m','t','contains'),e('m','t','control')]);
 assert.equal(view.rounds[0].tools[0].link,'ownership');
});
test('inter-round dependencies need explicit context edges; derived paths remain derived',()=>{
 const nodes=[n('m1','model_response'),n('t','tool_call'),d('args'),d('return'),n('m2','model_response')];
 const edges=[e('m1','args','produces'),e('args','t','consumes'),e('t','return','produces')];
 assert.equal(interactionRounds(nodes,edges).rounds[1].previous,'unavailable');
 assert.equal(interactionRounds(nodes,[...edges,e('return','m2','consumes')]).rounds[1].previous,'recorded');
 assert.equal(interactionRounds(nodes,[...edges,e('return','m2','consumes','protocol_derived')]).rounds[1].previous,'protocol-derived');
});
test('ambiguous producers do not silently assign a tool to one reply',()=>{
 const nodes=[n('a','model_response'),n('b','model_response'),d('args'),n('t','tool_call')];
 const view=interactionRounds(nodes,[e('a','args','produces'),e('b','args','produces'),e('args','t','consumes')]);
 assert.equal(view.ungrouped.length,1);
});
test('partial feedback from parallel tools is not a complete between-round dependency',()=>{
 const nodes=[n('m1','model_response'),n('m2','model_response'),d('args'),n('a','tool_call'),n('b','tool_call')];
 const view=interactionRounds(nodes,[e('m1','args','produces'),e('args','a','consumes'),e('args','b','consumes'),e('a','m2','control')]);
 assert.equal(view.rounds[0].tools.length,2);assert.equal(view.rounds[1].previous,'unavailable');
});

test('recorded control does not erase derived argument provenance',()=>{
 const nodes=[n('m','model_response'),d('args'),n('t','tool_call')];
 const view=interactionRounds(nodes,[e('m','args','produces','protocol_derived'),e('args','t','consumes'),e('m','t','control')]);
 assert.equal(view.rounds[0].tools[0].link,'protocol-derived');
});
